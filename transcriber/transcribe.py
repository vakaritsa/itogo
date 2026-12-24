"""Транскрипция через faster-whisper (CTranslate2), CPU int8."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .cancellation import check
from .config import Config
from .privacy import enabled, offline_models


@dataclass
class Word:
    start: float
    end: float
    text: str


@dataclass
class Segment:
    start: float
    end: float
    text: str
    # пословные таймкоды: по ним реплику делят между говорящими
    words: list[Word] = field(default_factory=list)
    # оценки самой модели: по ним отсеиваются выдумки на тишине
    no_speech_prob: float = 0.0
    avg_logprob: float = 0.0
    compression_ratio: float = 0.0


_MODEL_CACHE: dict[tuple[str, str], object] = {}


def _get_model(cfg: Config):
    from faster_whisper import WhisperModel

    key = (cfg.model_size, cfg.compute_type)
    if key not in _MODEL_CACHE:
        model = cfg.model_size
        private = enabled(cfg)
        if private:
            from faster_whisper.utils import download_model

            try:
                if not Path(model).is_dir():
                    with offline_models():
                        model = download_model(model, local_files_only=True)
                if not (Path(model) / "tokenizer.json").is_file():
                    raise FileNotFoundError("tokenizer.json")
            except FileNotFoundError as e:
                raise RuntimeError(f"Модель Whisper {cfg.model_size} отсутствует в локальном кэше") from e
        # device=cpu; на CPU int8 — оптимальный баланс скорость/память
        _MODEL_CACHE[key] = WhisperModel(
            str(model), device="cpu", compute_type=cfg.compute_type, local_files_only=private
        )
    return _MODEL_CACHE[key]


def transcribe(
    wav: Path,
    cfg: Config,
    progress: Callable[[float, str], None] | None = None,
) -> list[Segment]:
    """Возвращает список сегментов с таймкодами. progress(frac, msg) — опц. колбэк."""
    model = _get_model(cfg)
    segments_iter, info = model.transcribe(
        str(wav),
        language=None if cfg.language == "multi" else cfg.language,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
        beam_size=5,
        word_timestamps=True,
        initial_prompt=getattr(cfg, "stt_prompt", "") or None,
    )
    total = float(getattr(info, "duration", 0.0)) or 0.0
    out: list[Segment] = []
    for seg in segments_iter:
        check()                    # на CPU это часы: отмена не должна ждать конца файла
        words = [Word(start=w.start, end=w.end, text=w.word.strip())
                 for w in (seg.words or []) if w.word.strip()]
        out.append(Segment(start=seg.start, end=seg.end, text=seg.text.strip(),
                           words=words,
                           no_speech_prob=float(seg.no_speech_prob or 0.0),
                           avg_logprob=float(seg.avg_logprob or 0.0),
                           compression_ratio=float(seg.compression_ratio or 0.0)))
        if progress and total:
            progress(min(seg.end / total, 1.0), f"Транскрипция: {seg.end:.0f}/{total:.0f}с")
    return out

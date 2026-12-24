"""Транскрипция через faster-whisper (CTranslate2), CPU int8."""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from importlib.util import find_spec
from pathlib import Path
from typing import Callable

from .cancellation import check
from .config import Config
from .privacy import offline_models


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


IDLE_SEC = 300                   # модель занимает гигабайты: без дела держим недолго

_MODEL_CACHE: dict[tuple[str, str], object] = {}
_busy = 0
_idle: threading.Timer | None = None
_use = threading.Lock()


class ModelMissing(RuntimeError):
    """Движок есть, а модель владелец не скачал. Сами в сеть за ней не идём."""


def release() -> bool:
    """Освободить память. False — модель сейчас работает."""
    with _use:
        if _busy:
            return False
        _MODEL_CACHE.clear()
        return True


def _begin() -> None:
    global _busy, _idle
    with _use:
        _busy += 1
        if _idle:
            _idle.cancel()
            _idle = None


def _end() -> None:
    global _busy, _idle
    with _use:
        _busy -= 1
        if not _busy and _MODEL_CACHE:
            _idle = threading.Timer(IDLE_SEC, release)
            _idle.daemon = True
            _idle.start()


def _get_model(cfg: Config):
    from faster_whisper import WhisperModel

    from .local_tools import whisper

    key = (cfg.model_size, cfg.compute_type)
    if key not in _MODEL_CACHE:
        model = whisper(cfg.model_size)
        # общий кэш Hugging Face — только при запуске из кода; в установленной программе
        # модель включает владелец
        if model is None and find_spec("pyannote"):
            from faster_whisper.utils import download_model

            try:
                model = cfg.model_size
                if not Path(model).is_dir():
                    with offline_models():
                        model = download_model(model, local_files_only=True)
                if not (Path(model) / "tokenizer.json").is_file():
                    raise FileNotFoundError("tokenizer.json")
            except FileNotFoundError as e:
                raise ModelMissing(f"Модель Whisper {cfg.model_size} не скачана") from e
        if model is None:
            raise ModelMissing("Модель распознавания не скачана")
        _MODEL_CACHE.clear()         # две модели разом памяти не хватит
        # device=cpu; на CPU int8 — оптимальный баланс скорость/память
        _MODEL_CACHE[key] = WhisperModel(
            str(model), device="cpu", compute_type=cfg.compute_type, local_files_only=True
        )
    return _MODEL_CACHE[key]


def transcribe(
    wav: Path,
    cfg: Config,
    progress: Callable[[float, str], None] | None = None,
) -> list[Segment]:
    """Возвращает список сегментов с таймкодами. progress(frac, msg) — опц. колбэк."""
    _begin()
    try:
        return _transcribe(wav, cfg, progress)
    finally:
        _end()


def _transcribe(wav: Path, cfg: Config, progress) -> list[Segment]:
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

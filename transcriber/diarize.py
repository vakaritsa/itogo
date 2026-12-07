"""Диаризация (кто когда говорит) через pyannote.audio 3.1."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import Config


@dataclass
class SpeakerTurn:
    start: float
    end: float
    speaker: str


_PIPELINE_CACHE: dict[str, object] = {}


class DiarizationUnavailable(RuntimeError):
    """Диаризация невозможна (нет токена/модели). Транскрипцию это не блокирует."""


def _get_pipeline(cfg: Config):
    token = cfg.resolved_hf_token()
    if not token:
        raise DiarizationUnavailable(
            "Не задан hf_token. Получите бесплатный токен на huggingface.co, "
            "примите условия модели pyannote/speaker-diarization-3.1 и впишите токен в config.json."
        )
    if token not in _PIPELINE_CACHE:
        import torch
        from pyannote.audio import Pipeline

        # В новых версиях pyannote параметр называется `token` (раньше — `use_auth_token`).
        try:
            pipe = Pipeline.from_pretrained("pyannote/speaker-diarization-3.1", token=token)
        except TypeError:
            pipe = Pipeline.from_pretrained(
                "pyannote/speaker-diarization-3.1", use_auth_token=token
            )
        pipe.to(torch.device("cpu"))
        _PIPELINE_CACHE[token] = pipe
    return _PIPELINE_CACHE[token]


def _load_waveform(wav: Path):
    """Читает wav (PCM16 mono 16k от нашего ffmpeg) в тензор без torchaudio/torchcodec.

    torchaudio в новых версиях грузит аудио через torchcodec, которому нужны
    shared-библиотеки FFmpeg (DLL). Чтобы не зависеть от них, читаем сами через
    stdlib `wave` и отдаём pyannote готовый waveform.
    """
    import wave
    import numpy as np
    import torch

    with wave.open(str(wav), "rb") as wf:
        sr = wf.getframerate()
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        frames = wf.readframes(wf.getnframes())

    if sampwidth != 2:
        raise RuntimeError(f"Ожидался PCM16, получено sampwidth={sampwidth}")
    data = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if n_channels > 1:
        data = data.reshape(-1, n_channels).mean(axis=1)
    waveform = torch.from_numpy(data).unsqueeze(0)  # (channel=1, time)
    return {"waveform": waveform, "sample_rate": sr}


def diarize(wav: Path, cfg: Config) -> list[SpeakerTurn]:
    """Возвращает интервалы говорящих. Кидает DiarizationUnavailable, если нельзя."""
    pipeline = _get_pipeline(cfg)
    kwargs = {}
    if cfg.speakers is not None:
        kwargs["num_speakers"] = cfg.speakers
    result = pipeline(_load_waveform(wav), **kwargs)
    # Новый pyannote (4.x) возвращает DiarizeOutput; старый — сразу Annotation.
    # Для сопоставления с текстом берём «эксклюзивную» разметку без перекрытий.
    annotation = (
        getattr(result, "exclusive_speaker_diarization", None)
        or getattr(result, "speaker_diarization", None)
        or result
    )
    turns: list[SpeakerTurn] = []
    for segment, _, speaker in annotation.itertracks(yield_label=True):
        turns.append(SpeakerTurn(start=segment.start, end=segment.end, speaker=speaker))
    turns.sort(key=lambda t: t.start)
    return turns

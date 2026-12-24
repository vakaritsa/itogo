"""Диаризация (кто когда говорит) через pyannote.audio 3.1."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import partial
from inspect import signature
from pathlib import Path
from tempfile import TemporaryDirectory

from .config import Config
from .privacy import enabled, offline_models


@dataclass
class SpeakerTurn:
    start: float
    end: float
    speaker: str


_PIPELINE_CACHE: dict[str, object] = {}
_MODEL = "pyannote/speaker-diarization-3.1"


class DiarizationUnavailable(RuntimeError):
    """Диаризация невозможна (нет токена/модели). Транскрипцию это не блокирует."""


def disable_telemetry() -> None:
    # pyannote.audio 4 отправляет длительность аудио и число спикеров.
    os.environ["PYANNOTE_METRICS_ENABLED"] = "0"


def _cached_pipeline(dst: Path, default_plda: dict | None = None) -> Path:
    with offline_models():
        return _find_pipeline(dst, default_plda)


def _find_pipeline(dst: Path, default_plda: dict | None) -> Path:
    import yaml
    from huggingface_hub import hf_hub_download

    cached = partial(hf_hub_download, local_files_only=True, token=False)
    try:
        source = cached(_MODEL, "config.yaml")
        config = yaml.safe_load(Path(source).read_text(encoding="utf-8"))
        params = config["pipeline"]["params"]
        for key in ("segmentation", "embedding"):
            params[key] = cached(params[key], "pytorch_model.bin")
        # pyannote 4 загружает PLDA при создании pipeline с любым кластеризатором.
        plda = params.get("plda", default_plda)
        if plda:
            location = {"subfolder": plda.get("subfolder"), "revision": plda.get("revision")}
            cached(plda["checkpoint"], "xvec_transform.npz", **location)
            matrix = cached(plda["checkpoint"], "plda.npz", **location)
            params["plda"] = str(Path(matrix).parent)
    except FileNotFoundError as e:
        raise DiarizationUnavailable("Модель pyannote отсутствует в локальном кэше") from e
    dst.write_text(yaml.safe_dump(config), encoding="utf-8")
    return dst


def _get_pipeline(cfg: Config):
    disable_telemetry()
    token = cfg.resolved_hf_token()
    if not token and not enabled(cfg):
        raise DiarizationUnavailable(
            "Не задан hf_token. Получите бесплатный токен на huggingface.co, "
            "примите условия модели pyannote/speaker-diarization-3.1 и впишите токен в config.json."
        )
    if token not in _PIPELINE_CACHE:
        import torch
        from pyannote.audio import Pipeline

        token_arg = ("token" if "token" in signature(Pipeline.from_pretrained).parameters
                     else "use_auth_token")
        if enabled(cfg):
            from pyannote.audio.pipelines import SpeakerDiarization

            plda = signature(SpeakerDiarization).parameters.get("plda")
            with TemporaryDirectory() as tmp, offline_models():
                checkpoint = _cached_pipeline(Path(tmp) / "config.yaml", plda.default if plda else None)
                pipe = Pipeline.from_pretrained(str(checkpoint), **{token_arg: False})
        else:
            pipe = Pipeline.from_pretrained(_MODEL, **{token_arg: token})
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

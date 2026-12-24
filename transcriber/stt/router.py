"""Выбор движка по порядку: Deepgram → Groq → локальная модель.

Сервис без ключа пропускается. В приватном режиме — только локальная.
"""
from __future__ import annotations

import logging
from functools import partial
from pathlib import Path

from .. import vocab
from ..diarize import SpeakerTurn
from ..privacy import CloudBlocked, enabled, require_cloud
from ..transcribe import ModelMissing, Segment
from .groq_client import GroqRateLimited, GroqUnavailable, transcribe_file
from ..relay import route


log = logging.getLogger("stt")


def _deepgram_first(cfg) -> bool:
    return (not enabled(cfg)
            and getattr(cfg, "diarization_engine", "pyannote") == "deepgram"
            and bool(getattr(cfg, "deepgram_api_key", "")))


def _local(path: Path, model: str, *, cfg) -> list[Segment]:
    from ..config import Config
    from ..transcribe import transcribe

    return transcribe(path, Config(model_size=model, always_on=cfg.always_on,
                                   language=getattr(cfg, "language", "ru")))


def transcribe_segments(path: Path, cfg, groq_fn=None, local_fn=None,
                        dg_fn=None) -> tuple[list[Segment], str]:
    """Возвращает (сегменты, какой движок отработал)."""
    check_cloud = partial(require_cloud, cfg)
    groq_fn = groq_fn or partial(
        transcribe_file, before_send=check_cloud, cloud_proxy=route(cfg))
    local_fn = local_fn or partial(_local, cfg=cfg)

    got = transcribe_diarized(path, cfg, dg_fn=dg_fn)
    if got is not None:
        return got[0], "deepgram"

    net_error = None
    if not enabled(cfg) and cfg.groq_api_key:
        try:
            # русская подсказка заставляет Whisper переводить английскую речь на русский
            prompt = "" if cfg.language == "multi" else vocab.stt_prompt(cfg)
            check_cloud()
            segs = groq_fn(path, api_key=cfg.groq_api_key, model=cfg.groq_model,
                           language=cfg.language, prompt=prompt)
            return segs, "groq"
        except CloudBlocked:
            pass
        except GroqUnavailable as e:
            if not enabled(cfg) and (isinstance(e, GroqRateLimited) or not cfg.offline_fallback):
                raise
            net_error = e

    from ..cancellation import check
    check()
    try:
        return local_fn(path, cfg.offline_model), "local"
    except (ImportError, ModelMissing) as e:
        if enabled(cfg):
            raise RuntimeError("Для режима без интернета скачайте распознавание речи: "
                               "Настройки, «Доступы»") from e
        if net_error is not None:
            raise net_error from e
        raise RuntimeError("Нечем распознать: добавьте ключ Deepgram или Groq "
                           "в настройках или скачайте там же локальное распознавание") from e


def transcribe_diarized(path: Path, cfg, dg_fn=None
                        ) -> tuple[list[Segment], list[SpeakerTurn], str] | None:
    """Текст сразу со спикерами через Deepgram.

    None — Deepgram не настроен, запрещён приватным режимом или не ответил;
    тогда вызывающий идёт старым путём (Groq + pyannote). Если другого движка
    нет, ошибка Deepgram уходит наружу.
    """
    if not _deepgram_first(cfg):
        return None
    from .deepgram_client import DeepgramError, DeepgramUnavailable
    check_cloud = partial(require_cloud, cfg)
    if dg_fn is None:
        from .deepgram_client import transcribe_file as deepgram_file

        dg_fn = partial(
            deepgram_file, before_send=check_cloud, cloud_proxy=route(cfg))
    try:
        keyterms = vocab.keyterms(cfg)
        check_cloud()
        segs, turns = dg_fn(path, api_key=cfg.deepgram_api_key,
                            model=cfg.deepgram_model, language=cfg.language,
                            keyterms=keyterms)
    except CloudBlocked:
        return None
    except (DeepgramUnavailable, DeepgramError) as e:
        from ..local_tools import can_transcribe

        if not cfg.groq_api_key and not can_transcribe():
            raise                      # заменить нечем: пусть видна настоящая причина
        log.warning("Deepgram не сработал, перехожу к следующему: %s", e)
        return None
    return segs, turns, "deepgram"

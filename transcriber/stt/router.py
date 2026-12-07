"""Выбор движка по порядку: Deepgram → Groq → локальная модель.

Сервис без ключа пропускается. В приватном режиме — только локальная.
"""
from __future__ import annotations

import logging
from pathlib import Path

from ..diarize import SpeakerTurn
from ..transcribe import Segment
from .groq_client import GroqRateLimited, GroqUnavailable, transcribe_file


log = logging.getLogger("stt")


def _deepgram_first(cfg) -> bool:
    return (not cfg.always_on.privacy_mode
            and getattr(cfg, "diarization_engine", "pyannote") == "deepgram"
            and bool(getattr(cfg, "deepgram_api_key", "")))


def _local(path: Path, model: str) -> list[Segment]:
    from ..config import Config
    from ..transcribe import transcribe

    cfg = Config(model_size=model)
    return transcribe(path, cfg)


def transcribe_segments(path: Path, cfg, groq_fn=None, local_fn=None,
                        dg_fn=None) -> tuple[list[Segment], str]:
    """Возвращает (сегменты, какой движок отработал)."""
    groq_fn = groq_fn or (lambda p, **kw: transcribe_file(p, **kw))
    local_fn = local_fn or _local

    got = transcribe_diarized(path, cfg, dg_fn=dg_fn)
    if got is not None:
        return got[0], "deepgram"

    if cfg.always_on.privacy_mode or not cfg.groq_api_key:
        try:
            return local_fn(path, cfg.offline_model), "local"
        except ImportError as e:
            raise RuntimeError("Нечем распознать: добавьте ключ Deepgram или Groq "
                               "в настройках") from e

    try:
        segs = groq_fn(path, api_key=cfg.groq_api_key, model=cfg.groq_model,
                       language=cfg.language,
                       prompt=getattr(cfg, "stt_prompt", ""))
        return segs, "groq"
    except GroqRateLimited:
        raise                      # лимит — отложить, а не считать слабой моделью
    except GroqUnavailable as net_err:
        if not cfg.offline_fallback:
            raise
        try:
            return local_fn(path, cfg.offline_model), "local"
        except ImportError:
            # локальная модель не установлена (uv sync без --extra local):
            # честнее отложить сессию до появления связи
            raise net_err


def transcribe_diarized(path: Path, cfg, dg_fn=None
                        ) -> tuple[list[Segment], list[SpeakerTurn], str] | None:
    """Текст сразу со спикерами через Deepgram.

    None — Deepgram не настроен, запрещён приватным режимом или не ответил;
    тогда вызывающий идёт старым путём (Groq + pyannote).
    """
    if not _deepgram_first(cfg):
        return None
    from .deepgram_client import DeepgramError, DeepgramUnavailable
    if dg_fn is None:
        from .deepgram_client import transcribe_file as dg_fn
    try:
        segs, turns = dg_fn(path, api_key=cfg.deepgram_api_key,
                            model=cfg.deepgram_model, language=cfg.language,
                            keyterms=list(getattr(cfg, "keyterms", []) or []))
    except (DeepgramUnavailable, DeepgramError) as e:
        log.warning("Deepgram не сработал, перехожу к следующему: %s", e)
        return None
    return segs, turns, "deepgram"

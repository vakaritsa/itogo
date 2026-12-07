"""Готовый аудиофайл → запись в очереди, как будто её сделал рекордер.

Голосовое из мессенджера, запись диктофона, выгрузка созвона: файл
переводится в WAV и ставится в очередь как запись «только микрофон», дальше
его обрабатывает тот же worker — распознавание, спикеры, ИИ-обработка.
"""
from __future__ import annotations

import wave
from datetime import datetime, timedelta
from pathlib import Path

from .capture.session import Session
from .capture.writer import to_wav16k


def import_file(src: Path, pending_dir: Path, title: str | None = None,
                now: datetime | None = None, convert=None) -> Session:
    """Ставит файл в очередь. Кидает RuntimeError, если звук не прочитался."""
    src, pending_dir = Path(src), Path(pending_dir)
    convert = convert or to_wav16k
    started = (now or datetime.now()).replace(microsecond=0)
    # папка сессии называется по секундам — два файла подряд не должны слиться
    while (pending_dir / started.strftime("%Y-%m-%d_%H-%M-%S")).exists():
        started += timedelta(seconds=1)
    session = Session.create(pending_dir, started,
                             source_app=title or src.stem, kind="mic")
    try:
        convert(src, session.mic_wav)
        with wave.open(str(session.mic_wav), "rb") as f:
            seconds = f.getnframes() / float(f.getframerate())
    except Exception as e:
        session.discard()
        raise RuntimeError(f"Не удалось прочитать звук из «{src.name}»: {e}") from e
    session.finish(duration_sec=seconds)
    return session

"""Публикация текстовых файлов одной заменой в том же каталоге."""
from __future__ import annotations

import os
import tempfile
import threading
import time
from pathlib import Path

# Ограниченное число блокировок, чтобы не удерживать в памяти имена встреч.
_LOCKS = tuple(threading.RLock() for _ in range(127))


def lock_for(path: Path):
    path = Path(path).absolute()
    if path.parent.name == "_raw":
        path = path.parent.parent / path.name
    return _LOCKS[hash(path) % len(_LOCKS)]


def write_text(path: Path, text: str, *, encoding: str = "utf-8") -> None:
    path = Path(path)
    stream = tempfile.NamedTemporaryFile(mode="w", encoding=encoding, dir=path.parent,
                                         prefix=".itogo-", suffix=".tmp", delete=False)
    tmp = Path(stream.name)
    try:
        with stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(.025 * (attempt + 1))
    finally:
        tmp.unlink(missing_ok=True)

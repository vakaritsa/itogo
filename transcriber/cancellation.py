"""Отмена одной расшифровки. Маркер переживает сбой и виден другому процессу."""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

MARKER = ".no-transcription"
_current: ContextVar[Path | None] = ContextVar("transcription", default=None)


class Cancelled(Exception):
    pass


def cancelled(directory: Path) -> bool:
    return (directory / MARKER).exists()


def check() -> None:
    directory = _current.get()
    if directory is not None and (cancelled(directory) or not directory.is_dir()):
        raise Cancelled


@contextmanager
def processing(directory: Path):
    token = _current.set(directory)
    try:
        check()
        yield
    finally:
        _current.reset(token)


def guarded(fn):
    def run(*args, **kwargs):
        check()
        result = fn(*args, **kwargs)
        check()
        return result
    return run

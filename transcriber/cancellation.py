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


def guarded(fn, *, after: bool = True):
    """after=False — облачный ответ уже оплачен: вызывающий сначала сохранит его,
    а потом сам проверит отмену."""
    def run(*args, **kwargs):
        check()
        result = fn(*args, **kwargs)
        if after:
            check()
        return result
    return run

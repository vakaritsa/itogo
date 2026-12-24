"""Проверка приватности перед обращением к внешнему сервису."""
from __future__ import annotations

from contextlib import contextmanager
from threading import RLock

_hub = RLock()


class CloudBlocked(RuntimeError):
    """Запрос отменён из-за приватного режима."""


def enabled(cfg) -> bool:
    return bool(getattr(getattr(cfg, "always_on", None), "privacy_mode", False))


def local_only(cfg):
    """Те же настройки, но с запретом сети, который не снять переключателем."""
    import copy

    run = copy.copy(cfg)
    run.always_on = copy.copy(cfg.always_on)
    run.always_on.privacy_mode = True
    return run


def is_private(md: str) -> bool:
    """Встреча записана в приватном режиме и владелец не разрешал её отправлять."""
    from .journal import parse_frontmatter

    mark = parse_frontmatter(md.lstrip("\ufeff")).get("private", "")        # BOM ставит Блокнот
    return str(mark).strip("\"' ").casefold() not in ("", "false", "no")     # правили руками — считаем приватной


def allow_cloud(md: str) -> str:
    """Снять пометку. Только по прямой команде владельца для этой встречи."""
    import re

    head, sep, rest = md.partition("\n---")
    return re.sub(r"\nprivate:[^\n]*", "", head) + sep + rest


@contextmanager
def offline_models():
    """Поиск модели только на диске.

    huggingface_hub даже с local_files_only раз в сутки запрашивает у своего
    сервера служебный список, поэтому сеть выключаем ему явно.
    """
    try:
        from huggingface_hub import constants
    except ImportError:
        yield
        return
    with _hub:
        before, constants.HF_HUB_OFFLINE = constants.HF_HUB_OFFLINE, True
        try:
            yield
        finally:
            constants.HF_HUB_OFFLINE = before


def require_cloud(cfg) -> None:
    from .cancellation import check
    check()
    if enabled(cfg):
        raise CloudBlocked("Запрос отменён: включён приватный режим")

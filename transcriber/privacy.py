"""Проверка приватности перед обращением к внешнему сервису."""
from __future__ import annotations


class CloudBlocked(RuntimeError):
    """Запрос отменён из-за приватного режима."""


def enabled(cfg) -> bool:
    return bool(getattr(getattr(cfg, "always_on", None), "privacy_mode", False))


def require_cloud(cfg) -> None:
    from .cancellation import check
    check()
    if enabled(cfg):
        raise CloudBlocked("Запрос отменён: включён приватный режим")

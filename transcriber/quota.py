"""Последние заголовки квот, полученные от облачных сервисов."""
from __future__ import annotations

import hashlib
import re
import threading
import time

_RATE_HEADER = re.compile(
    r"(?:x-|dg-)?ratelimit-(?:limit|remaining|reset)(?:-[a-z0-9-]+)?"
)
_KEY_FIELDS = {"deepgram": "deepgram_api_key", "groq": "groq_api_key"}
_lock = threading.Lock()
_observations: dict[tuple[str, bytes, str, str], dict] = {}


def _key_id(api_key: str) -> bytes:
    return hashlib.sha256(api_key.encode()).digest()


def observe(provider: str, operation: str, model: str, api_key: str, headers) -> None:
    """Запомнить только заголовки ограничений из фактического ответа."""
    if not headers:
        return
    rate_headers = {}
    for name, value in headers.items():
        name, value = name.lower().strip(), str(value).strip()
        if 0 < len(value) <= 120 and (name == "retry-after" or _RATE_HEADER.fullmatch(name)):
            rate_headers[name] = value
    if not rate_headers:
        return
    key = (provider, _key_id(api_key), operation, model)
    with _lock:
        _observations[key] = {"provider": provider, "operation": operation, "model": model,
                              "observed_at": time.time(), "headers": rate_headers}


def snapshot(cfg) -> list[dict]:
    """Вернуть наблюдения для текущих ключей без обращения к сети."""
    key_ids = {provider: _key_id(getattr(cfg, field, "") or "")
               for provider, field in _KEY_FIELDS.items()}
    with _lock:
        return [dict(row, headers=row["headers"].copy())
                for (provider, key, _, _), row in sorted(_observations.items())
                if key_ids.get(provider) == key]

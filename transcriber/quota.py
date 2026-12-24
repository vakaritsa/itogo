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
RESERVE = 25                     # примерно пять-шесть встреч: на каждую уходит несколько запросов
_lock = threading.Lock()
_observations: dict[tuple[str, bytes, str, str], dict] = {}
_requests: dict[tuple[str, bytes, str, str], tuple[float, dict]] = {}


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
        if {"x-ratelimit-remaining-requests", "x-ratelimit-limit-requests"} <= rate_headers.keys():
            _requests[key] = (time.time(), rate_headers)     # ответ с одним retry-after остаток не сотрёт
        _observations[key] = {"provider": provider, "operation": operation, "model": model,
                              "observed_at": time.time(), "headers": rate_headers}


def left(provider: str, operation: str, model: str, api_key: str, now: float | None = None) -> float | None:
    """Сколько запросов в сутки осталось, по последнему ответу. None — неизвестно.

    Groq возвращает запросы понемногу в течение суток, поэтому к последнему
    известному остатку прибавляем то, что должно было вернуться с тех пор.
    """
    with _lock:
        row = _requests.get((provider, _key_id(api_key), operation, model))
    if row is None:
        return None
    try:
        rest = float(row[1]["x-ratelimit-remaining-requests"])
        limit = float(row[1]["x-ratelimit-limit-requests"])
    except (KeyError, ValueError):
        return None
    passed = max(0.0, (time.time() if now is None else now) - row[0])
    return min(limit, rest + limit * passed / 86400)


def reserved(cfg, model: str) -> bool:
    """Остаток модели уже отложен для итогов встреч: попутным делам его не тратить."""
    if model not in (getattr(cfg, "ai_models", None) or []) or not getattr(cfg, "ai_enabled", True):
        return False
    rest = left("groq", "llm", model, getattr(cfg, "groq_api_key", "") or "")
    return rest is not None and rest < RESERVE + 1


def snapshot(cfg) -> list[dict]:
    """Вернуть наблюдения для текущих ключей без обращения к сети."""
    key_ids = {provider: _key_id(getattr(cfg, field, "") or "")
               for provider, field in _KEY_FIELDS.items()}
    with _lock:
        return [dict(row, headers=row["headers"].copy())
                for (provider, key, _, _), row in sorted(_observations.items())
                if key_ids.get(provider) == key]

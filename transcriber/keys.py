"""Ключи облачных сервисов: ввод из настроек, проверка, хранение в config.json.

Наружу ключ не отдаётся никогда — журнал видит только «задан» и последние
четыре знака, чтобы отличить один ключ от другого.
"""
from __future__ import annotations

import urllib.error
import urllib.request

USER_AGENT = "AgentTranscribator/0.3"

# имя поля в config.json → адрес, который проверяет ключ, и вид заголовка
SERVICES = {
    "deepgram_api_key": ("https://api.deepgram.com/v1/auth/token", "Token"),
    "groq_api_key": ("https://api.groq.com/openai/v1/models", "Bearer"),
    "hf_token": ("https://huggingface.co/api/whoami-v2", "Bearer"),
}


class KeyRejected(ValueError):
    """Ключ не подходит — сохранять нельзя."""


def public(cfg) -> dict:
    out = {}
    for name in SERVICES:
        value = getattr(cfg, name, "") or ""
        out[name] = {"set": bool(value), "tail": value[-4:] if len(value) >= 12 else ""}
    return out


def check(name: str, value: str, opener=urllib.request.urlopen) -> bool:
    """True — сервис принял ключ, False — проверить не удалось (нет связи)."""
    url, scheme = SERVICES[name]
    req = urllib.request.Request(url, headers={
        "Authorization": f"{scheme} {value}", "User-Agent": USER_AGENT,
        "Accept": "application/json"})
    try:
        with opener(req, timeout=15):
            return True
    except urllib.error.HTTPError as e:
        if e.code in (400, 401, 403):
            raise KeyRejected("Сервис не принял этот ключ. Проверьте, что он "
                              "скопирован целиком.") from e
        return False
    except OSError:
        return False


def store(cfg, name: str, value: str, check_fn=check, save_fn=None) -> dict:
    """Проверить и сохранить. Пустое значение удаляет ключ."""
    from .config import save_config

    if name not in SERVICES:
        raise KeyRejected("Неизвестный сервис")
    value = value.strip()
    # ключ уходит в HTTP-заголовок: только печатный ASCII без пробелов
    if value and not (value.isascii() and value.isprintable() and " " not in value):
        raise KeyRejected("В ключе не должно быть пробелов и русских букв")
    checked = check_fn(name, value) if value else True
    setattr(cfg, name, value)
    (save_fn or save_config)(cfg)
    return {"checked": checked, "keys": public(cfg)}

"""Ключи облачных сервисов: ввод из настроек, проверка, хранение в config.json.

Наружу ключ не отдаётся никогда — журнал видит только «задан» и последние
четыре знака, чтобы отличить один ключ от другого.
"""
from __future__ import annotations

import urllib.error
import urllib.request

from .cloud import open_cloud
from .privacy import enabled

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


def check(name: str, value: str, opener=None, *, cfg=None) -> bool:
    """True — сервис принял ключ, False — проверить не удалось (нет связи)."""
    url, scheme = SERVICES[name]
    req = urllib.request.Request(url, headers={
        "Authorization": f"{scheme} {value}", "User-Agent": USER_AGENT,
        "Accept": "application/json"})
    try:
        if enabled(cfg):
            return False
        response = (open_cloud(req, timeout=15, cloud_proxy=getattr(cfg, "cloud_proxy", ""))
                    if opener is None else opener(req, timeout=15))
        with response:
            return True
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise KeyRejected("Доступ запрещён (403). Проверьте права ключа, доступность "
                              "сервиса в вашей сети и регионе, настройки прокси.") from e
        if e.code == 401:
            raise KeyRejected("Сервис отклонил ключ (401). Проверьте, что он действителен "
                              "и скопирован целиком.") from e
        if e.code == 400:
            raise KeyRejected("Сервис отклонил запрос (400). Проверьте формат ключа.") from e
        return False
    except OSError:
        return False


def store(cfg, name: str, value: str, check_fn=None, save_fn=None) -> dict:
    """Проверить и сохранить. Пустое значение удаляет ключ."""
    from .config import save_config

    if name not in SERVICES:
        raise KeyRejected("Неизвестный сервис")
    value = value.strip()
    # ключ уходит в HTTP-заголовок: только печатный ASCII без пробелов
    if value and not (value.isascii() and value.isprintable() and " " not in value):
        raise KeyRejected("В ключе не должно быть пробелов и русских букв")
    checked = not value
    if value and not enabled(cfg):
        checked = check_fn(name, value) if check_fn else check(name, value, cfg=cfg)
    setattr(cfg, name, value)
    (save_fn or save_config)(cfg)
    return {"checked": checked, "keys": public(cfg)}

"""Ключи облачных сервисов: ввод из настроек, проверка, хранение в config.json.

Наружу ключ не отдаётся никогда — журнал видит только «задан» и последние
четыре знака, чтобы отличить один ключ от другого.
"""
from __future__ import annotations

import urllib.error
import urllib.request

from .cloud import open_cloud
from .privacy import enabled
from .relay import route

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
        # посредник пускает только к Groq и Deepgram
        path = getattr(cfg, "cloud_proxy", "") if name == "hf_token" else route(cfg)
        response = (open_cloud(req, timeout=15, cloud_proxy=path)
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


def reach(cfg, opener=None) -> list[dict]:
    """Пускает ли сеть к сервисам. Запрос без ключа: отказ «кто вы?» (401) значит, что дорога открыта."""
    out = []
    for name, title in (("groq_api_key", "Groq"), ("deepgram_api_key", "Deepgram")):
        req = urllib.request.Request(SERVICES[name][0], headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            with (opener or open_cloud)(req, timeout=10, cloud_proxy=route(cfg)):
                state = "ok"
        except urllib.error.HTTPError as e:
            state = "ok" if e.code in (400, 401) else "denied" if e.code in (403, 451) else "trouble"
        except OSError as e:             # посредник отвечает на CONNECT: 407 — не узнал код
            state = "code" if "407" in str(e) else "busy" if "429" in str(e) else "closed"
        out.append({"name": title, "state": state})
    return out

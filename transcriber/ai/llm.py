"""Чат-модели Groq (бесплатный тариф) с переходом на запасную модель.

При исчерпании квоты работа продолжается на следующей модели из списка.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from functools import partial

from ..cloud import open_cloud
from ..quota import observe

URL = "https://api.groq.com/openai/v1/chat/completions"
USER_AGENT = "AgentTranscribator/0.3"
MAX_WAIT_SEC = 70          # минутный лимит сбрасывается за минуту


class LLMError(RuntimeError):
    """Модель не справилась или ответ непригоден."""


class LLMQuotaExhausted(LLMError):
    """Дневной лимит модели исчерпан — пробовать другую модель или завтра."""


class LLMUnavailable(LLMError):
    """Нет связи или сервис лежит."""


def _wait_hint(headers, detail: str) -> float:
    ra = headers.get("retry-after") if headers else None
    if ra:
        try:
            return float(ra)
        except ValueError:
            pass
    m = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", detail)
    if m:
        return int(m.group(1) or 0) * 60 + float(m.group(2))
    return 10.0


def chat_json(messages: list[dict], api_key: str, model: str, retries: int = 6,
              sleep=time.sleep, opener=None, *,
              before_send=None, cloud_proxy: str = "", timeout: float = 180) -> dict:
    """Один запрос с ответом-JSON. Ждёт минутный лимит, бросает дневной."""
    body = {"model": model, "messages": messages, "temperature": 0.2,
            "response_format": {"type": "json_object"}}
    if "gpt-oss" in model:
        body["reasoning_effort"] = "low"      # рассуждения тоже тратят лимит
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    last: Exception | None = None
    for _ in range(retries):
        req = urllib.request.Request(URL, data=data, method="POST", headers={
            "Authorization": f"Bearer {api_key}", "Content-Type": "application/json",
            "User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            if before_send is not None:
                before_send()
            response = (open_cloud(req, timeout=timeout, cloud_proxy=cloud_proxy)
                        if opener is None else opener(req, timeout=timeout))
            with response as r:
                observe("groq", "llm", model, api_key, getattr(r, "headers", None))
                raw = json.loads(r.read().decode("utf-8"))
            content = raw["choices"][0]["message"]["content"]
            return json.loads(content)
        except urllib.error.HTTPError as e:
            observe("groq", "llm", model, api_key, e.headers)
            detail = e.read().decode("utf-8", "replace")[:500]
            if e.code == 429:
                if "per day" in detail or "TPD" in detail or "RPD" in detail:
                    raise LLMQuotaExhausted(f"{model}: дневной лимит исчерпан") from e
                wait = _wait_hint(e.headers, detail)
                if wait > MAX_WAIT_SEC:
                    raise LLMQuotaExhausted(f"{model}: лимит, ждать {wait:.0f} с") from e
                sleep(wait + 0.5)
                last = LLMUnavailable(f"{model}: HTTP 429")
                continue
            if e.code >= 500:
                last = LLMUnavailable(f"{model}: HTTP {e.code}")
                sleep(5)
                continue
            raise LLMError(f"{model}: HTTP {e.code}: {detail[:200]}") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = LLMUnavailable(f"нет связи: {getattr(e, 'reason', e)}")
            sleep(5)
        except (KeyError, IndexError, json.JSONDecodeError) as e:
            last = LLMError(f"{model}: ответ не JSON")
    raise last or LLMUnavailable("модель не ответила")


class Chat:
    """Модели по порядку: при исчерпании лимита — следующая."""

    def __init__(self, api_key: str, models: list[str], call=None, *, before_send=None,
                 cloud_proxy: str = ""):
        if not api_key:
            raise LLMError("не задан groq_api_key")
        self.api_key = api_key
        self.models = list(models)
        self.call = call if call is not None else partial(
            chat_json, before_send=before_send, cloud_proxy=cloud_proxy)
        self.before_send = before_send
        self.used: list[str] = []

    def __call__(self, messages: list[dict]) -> dict:
        errors = []
        for model in list(self.models):
            try:
                if self.before_send is not None:
                    self.before_send()
                out = self.call(messages, api_key=self.api_key, model=model)
                if model not in self.used:
                    self.used.append(model)
                return out
            except LLMQuotaExhausted as e:
                errors.append(str(e))
                self.models.remove(model)         # до конца файла не трогаем
        raise LLMQuotaExhausted("; ".join(errors) or "нет доступных моделей")

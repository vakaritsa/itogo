"""Отправка аудио в Groq и разбор ответа."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from ..cloud import open_cloud
from ..quota import observe
from ..transcribe import Segment, Word

URL = "https://api.groq.com/openai/v1/audio/transcriptions"
MAX_BYTES = 25 * 1024 * 1024
USER_AGENT = "AgentTranscribator/0.2"


class GroqError(RuntimeError):
    """Ответ Groq непригоден."""


class GroqUnavailable(RuntimeError):
    """Сеть или сервис недоступны — имеет смысл повторить позже."""

    sent = True          # False: до сервиса не достучались, запрос ничего не стоил


class GroqRateLimited(GroqUnavailable):
    """Исчерпан лимит бесплатного тарифа (аудио-секунды в час/день).

    Это не обрыв связи: считать локально слабой моделью незачем — запись
    надо отложить до сброса лимита.
    """

    def __init__(self, msg: str, retry_after: float):
        super().__init__(msg)
        self.retry_after = retry_after


SHORT_WAIT_SEC = 30          # такие паузы выжидаем на месте


def _retry_after(headers, detail: str) -> float:
    import re

    ra = headers.get("retry-after") if headers else None
    if ra:
        try:
            return float(ra)
        except ValueError:
            pass
    m = re.search(r"try again in (?:(\d+)h)?(?:(\d+)m)?([\d.]+)s", detail)
    if m:
        return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + float(m.group(3))
    return 60.0


def needs_split(size_bytes: int) -> bool:
    return size_bytes > MAX_BYTES


def build_multipart(audio: bytes, filename: str, fields: dict,
                    api_key: str) -> tuple[bytes, dict]:
    boundary = uuid.uuid4().hex
    body = bytearray()
    for k, v in fields.items():
        # список = повторяющееся поле, как timestamp_granularities[]
        for item in (v if isinstance(v, (list, tuple)) else [v]):
            body += (f"--{boundary}\r\n"
                     f'Content-Disposition: form-data; name="{k}"\r\n\r\n{item}\r\n'
                     ).encode()
    body += (f"--{boundary}\r\n"
             f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
             f"Content-Type: application/octet-stream\r\n\r\n").encode()
    body += audio
    body += f"\r\n--{boundary}--\r\n".encode()
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        # Cloudflare блокирует запросы без внятного User-Agent (403, error 1010)
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }
    return bytes(body), headers


def _words(raw: dict) -> list[Word]:
    out = []
    for w in raw.get("words") or []:
        text = str(w.get("word", "")).strip()
        if text:
            out.append(Word(start=float(w["start"]), end=float(w["end"]), text=text))
    return out


def parse_response(raw: dict) -> list[Segment]:
    if "segments" in raw and raw["segments"]:
        segs = [Segment(start=float(s["start"]), end=float(s["end"]),
                        text=str(s["text"]).strip(),
                        no_speech_prob=float(s.get("no_speech_prob") or 0.0),
                        avg_logprob=float(s.get("avg_logprob") or 0.0),
                        compression_ratio=float(s.get("compression_ratio") or 0.0))
                for s in raw["segments"] if str(s.get("text", "")).strip()]
        # Groq отдаёт слова общим списком — раскладываем по сегментам по времени
        for w in _words(raw):
            mid = (w.start + w.end) / 2
            home = next((s for s in segs if s.start <= mid < s.end), None)
            if home is None and segs:
                home = min(segs, key=lambda s: min(abs(s.start - mid),
                                                   abs(s.end - mid)))
            if home is not None:
                home.words.append(w)
        # Groq иногда обрезает текст сегмента до одного числа или латинского
        # слова («25», «ERC»), хотя в списке слов фраза целая
        for s in segs:
            if len(s.words) >= 8 and len(s.text.split()) * 3 < len(s.words):
                s.text = " ".join(w.text for w in s.words)
        return segs
    if "text" in raw:
        text = str(raw["text"]).strip()
        return [Segment(start=0.0, end=0.0, text=text)] if text else []
    raise GroqError(f"Groq вернул неожиданный ответ: {list(raw)[:5]}")


def transcribe_file(path: Path, api_key: str, model: str, language: str,
                    prompt: str = "", retries: int = 3,
                    opener=None, sleep=time.sleep, *,
                    before_send=None, cloud_proxy: str = "",
                    timeout: float = 600, max_wait: float = SHORT_WAIT_SEC) -> list[Segment]:
    """Отправляет готовый (уже сжатый) файл. Кидает GroqUnavailable при сети."""
    path = Path(path)
    audio = path.read_bytes()
    if needs_split(len(audio)):
        raise GroqError(
            f"{path.name}: {len(audio)/1024/1024:.1f} МБ больше лимита 25 МБ — "
            "нужно резать на части")
    fields: dict = {"model": model, **({} if language == "multi" else {"language": language}),
                    "response_format": "verbose_json",
                    "timestamp_granularities[]": ["word", "segment"],
                    "temperature": "0"}
    if prompt:
        # подсказка задаёт стиль (пунктуация, регистр) и словарь терминов
        fields["prompt"] = prompt
    body, headers = build_multipart(audio, path.name, fields, api_key)

    last: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(URL, data=body, method="POST")
        for k, v in headers.items():
            req.add_header(k, v)
        try:
            if before_send is not None:
                before_send()
            response = (open_cloud(req, timeout=timeout, cloud_proxy=cloud_proxy)
                        if opener is None else opener(req, timeout=timeout))
            with response as r:
                observe("groq", "stt", model, api_key, getattr(r, "headers", None))
                return parse_response(json.loads(r.read().decode("utf-8")))
        except urllib.error.HTTPError as e:
            observe("groq", "stt", model, api_key, e.headers)
            detail = e.read().decode("utf-8", "replace")[:300]
            if e.code == 429:
                wait = _retry_after(e.headers, detail)
                if wait > max_wait:
                    raise GroqRateLimited(f"лимит Groq: {detail[:160]}", wait) from e
                sleep(wait + 0.5)
                last = GroqRateLimited(f"лимит Groq: {detail[:160]}", wait)
                continue
            if e.code in (500, 502, 503, 504):
                last = GroqUnavailable(f"HTTP {e.code}: {detail}")
                sleep(2 ** attempt)
                continue
            raise GroqError(f"HTTP {e.code}: {detail}") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = GroqUnavailable(f"нет связи: {getattr(e, 'reason', e)}")
            # URLError — сбой до отправки запроса целиком, остальное — уже при ответе
            last.sent = not isinstance(e, urllib.error.URLError)
            sleep(2 ** attempt)
    raise last or GroqUnavailable("Groq недоступен")

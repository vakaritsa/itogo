"""Deepgram: распознавание вместе с разделением по спикерам одним запросом.

Используется для системной дорожки, где говорят собеседники: в ответе у
каждого слова уже есть номер говорящего, поэтому локальный pyannote не нужен.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from ..cloud import open_cloud
from ..diarize import SpeakerTurn
from ..quota import observe
from ..transcribe import Segment, Word

BASE_URL = "https://api.deepgram.com/v1/listen"
USER_AGENT = "AgentTranscribator/0.3"


class DeepgramError(RuntimeError):
    """Ответ непригоден или запрос отклонён (ключ, параметры)."""


class DeepgramUnavailable(RuntimeError):
    """Сеть или сервис недоступны — имеет смысл повторить позже."""

    sent = True          # False: до сервиса не достучались, запрос ничего не стоил


def build_url(model: str, language: str, keyterms: list[str] | None = None) -> str:
    params = [("model", model), ("language", language), ("diarize_model", "latest"),
              ("punctuate", "true"), ("smart_format", "true"),
              ("utterances", "true")]
    # keyterm подсказывает термины, которые иначе распознаются неверно
    params += [("keyterm", t) for t in (keyterms or []) if t.strip()]
    return f"{BASE_URL}?{urllib.parse.urlencode(params)}"


def _speaker(raw) -> str:
    return f"SPEAKER_{int(raw or 0):02d}"


def _to_words(raw_words: list[dict]) -> list[Word]:
    out = []
    for w in raw_words:
        text = str(w.get("punctuated_word") or w.get("word") or "").strip()
        if text:
            out.append(Word(start=float(w["start"]), end=float(w["end"]), text=text))
    return out


def _turns_from_words(raw_words: list[dict]) -> list[SpeakerTurn]:
    turns: list[SpeakerTurn] = []
    for w in raw_words:
        spk = _speaker(w.get("speaker"))
        start, end = float(w["start"]), float(w["end"])
        if turns and turns[-1].speaker == spk:
            turns[-1].end = end
        else:
            turns.append(SpeakerTurn(start=start, end=end, speaker=spk))
    return turns


def _segments_from_words(raw_words: list[dict]) -> list[Segment]:
    """Без utterances: подряд идущие слова одного говорящего — один сегмент."""
    groups: list[list[dict]] = []
    for w in raw_words:
        if groups and groups[-1][-1].get("speaker") == w.get("speaker"):
            groups[-1].append(w)
        else:
            groups.append([w])
    segs = []
    for g in groups:
        words = _to_words(g)
        if words:
            segs.append(Segment(start=words[0].start, end=words[-1].end,
                                text=" ".join(w.text for w in words), words=words))
    return segs


def parse_response(raw: dict) -> tuple[list[Segment], list[SpeakerTurn]]:
    try:
        alt = raw["results"]["channels"][0]["alternatives"][0]
    except (KeyError, IndexError, TypeError) as e:
        raise DeepgramError(
            f"Deepgram вернул неожиданный ответ: {list(raw)[:5]}") from e
    raw_words = alt.get("words") or []
    turns = _turns_from_words(raw_words)

    utterances = raw["results"].get("utterances")
    if utterances:
        segs = []
        for u in utterances:
            text = str(u.get("transcript", "")).strip()
            if text:
                segs.append(Segment(start=float(u["start"]), end=float(u["end"]),
                                    text=text, words=_to_words(u.get("words") or [])))
        return segs, turns
    return _segments_from_words(raw_words), turns


def transcribe_file(path: Path, api_key: str, model: str, language: str,
                    keyterms: list[str] | None = None, retries: int = 3, *,
                    before_send=None, cloud_proxy: str = "", timeout: float = 600
                    ) -> tuple[list[Segment], list[SpeakerTurn]]:
    """Отправляет готовый файл. Кидает DeepgramUnavailable при сбое сети."""
    path = Path(path)
    audio = path.read_bytes()
    url = build_url(model, language, keyterms)
    headers = {
        "Authorization": f"Token {api_key}",
        "Content-Type": "audio/ogg" if path.suffix == ".ogg" else "audio/*",
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }
    last: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=audio, method="POST", headers=headers)
        try:
            if before_send is not None:
                before_send()
            with open_cloud(req, timeout=timeout, cloud_proxy=cloud_proxy) as r:
                observe("deepgram", "stt", model, api_key, getattr(r, "headers", None))
                return parse_response(json.loads(r.read().decode("utf-8")))
        except urllib.error.HTTPError as e:
            observe("deepgram", "stt", model, api_key, e.headers)
            detail = e.read().decode("utf-8", "replace")[:300]
            if e.code in (429, 500, 502, 503, 504):
                last = DeepgramUnavailable(f"HTTP {e.code}: {detail}")
                time.sleep(2 ** attempt)
                continue
            raise DeepgramError(f"HTTP {e.code}: {detail}") from e
        except urllib.error.URLError as e:
            last = DeepgramUnavailable(f"нет связи: {e.reason}")
            last.sent = False
            time.sleep(2 ** attempt)
        except (TimeoutError, ConnectionError) as e:      # обрыв посреди ответа
            last = DeepgramUnavailable(f"нет связи: {e}")
            time.sleep(2 ** attempt)
    raise last or DeepgramUnavailable("Deepgram недоступен")

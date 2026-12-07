import io
import json
import urllib.error
from datetime import datetime, timedelta

import pytest

from transcriber.capture.session import Session
from transcriber.stt.groq_client import GroqRateLimited, transcribe_file
from transcriber.stt.router import transcribe_segments
from transcriber.worker import _defer, sessions_to_work


def _429(retry_after, msg="Rate limit reached for model whisper-large-v3 on audio seconds per hour (ASH)"):
    body = json.dumps({"error": {"message": msg}}).encode()
    return urllib.error.HTTPError("u", 429, "Too Many Requests",
                                  {"retry-after": str(retry_after)}, io.BytesIO(body))


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_long_rate_limit_raises_without_waiting(tmp_path):
    f = tmp_path / "a.ogg"
    f.write_bytes(b"x")
    slept = []

    def opener(req, timeout):
        raise _429(1800)

    with pytest.raises(GroqRateLimited) as e:
        transcribe_file(f, "k", "whisper-large-v3", "ru", opener=opener, sleep=slept.append)
    assert e.value.retry_after == 1800
    assert slept == []


def test_short_rate_limit_waited_out(tmp_path):
    f = tmp_path / "a.ogg"
    f.write_bytes(b"x")
    calls, slept = [], []

    def opener(req, timeout):
        calls.append(1)
        if len(calls) == 1:
            raise _429(5)
        return Resp(json.dumps({"segments": [{"start": 0, "end": 1, "text": "ок"}]}).encode())

    segs = transcribe_file(f, "k", "m", "ru", opener=opener, sleep=slept.append)
    assert segs[0].text == "ок" and slept == [5.5]


def test_router_does_not_fall_back_to_weak_model_on_rate_limit(tmp_path):
    class AO:
        privacy_mode = False

    class Cfg:
        groq_api_key, groq_model, language = "k", "m", "ru"
        offline_fallback, offline_model = True, "small"
        always_on = AO()

    def groq(path, **kw):
        raise GroqRateLimited("лимит", 600)

    def local(path, model):
        raise AssertionError("слабая локальная модель не должна включаться из-за лимита")

    with pytest.raises(GroqRateLimited):
        transcribe_segments(tmp_path / "a.ogg", Cfg(), groq_fn=groq, local_fn=local)


def _session(tmp_path):
    s = Session.create(tmp_path / "pending", datetime(2026, 12, 4, 10, 0), None)
    s.finish(duration_sec=60)
    return s


def test_rate_limited_session_waits_without_spending_attempts(tmp_path):
    s = _session(tmp_path)
    now = datetime(2026, 12, 4, 11, 0)
    _defer(s, s.read_meta(), GroqRateLimited("лимит", 1800), now=now)
    meta = s.read_meta()
    assert meta["attempts"] == 0
    assert "Лимит бесплатного Groq" in meta["error"] and "11:30" in meta["error"]
    assert sessions_to_work(tmp_path / "pending", now=now) == []
    assert len(sessions_to_work(tmp_path / "pending", now=now + timedelta(minutes=31))) == 1


def test_other_failures_back_off_exponentially(tmp_path):
    s = _session(tmp_path)
    now = datetime(2026, 12, 4, 11, 0)
    for expected_min in (1, 2, 4):
        _defer(s, s.read_meta(), RuntimeError("нет сети"), now=now)
        at = datetime.fromisoformat(s.read_meta()["retry_at"])
        assert at - now == timedelta(minutes=expected_min)
    assert s.read_meta()["attempts"] == 3

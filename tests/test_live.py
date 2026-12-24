import json
import queue
import threading
import time

import pytest

from transcriber import live
from transcriber.ai.llm import LLMQuotaExhausted
from transcriber.config import Config

LOUD, QUIET = b"\x00\x20" * 480, bytes(960)


class Vad:
    def is_speech(self, frame, rate):
        return frame == LOUD


class Socket:
    """Сервис: запоминает отправленное и отвечает тем, что положит тест."""
    def __init__(self):
        self.sent, self.answers = [], queue.Queue()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.answers.put(None)

    def __iter__(self):
        return iter(self.answers.get, None)

    def send(self, data):
        self.sent.append(data)

    def say(self, text, final=True, end=True, confidence=0.9):
        self.answers.put(json.dumps({"type": "Results", "is_final": final, "speech_final": end, "channel": {
            "alternatives": [{"transcript": text, "confidence": confidence}]}}))


def until(check):
    end = time.monotonic() + 3
    while not check():
        assert time.monotonic() < end, "не дождались"
        time.sleep(0.005)


@pytest.fixture
def cfg():
    return Config(groq_api_key="g", deepgram_api_key="d")


@pytest.fixture
def run(cfg, monkeypatch):
    monkeypatch.setattr(live, "BATCH_SEC", 0)
    monkeypatch.setattr(live.LiveTranslation, "_url", lambda self: "wss://test")
    made = []

    def make(translate=lambda lines, context: {x.id: "ru:" + x.text for x in lines}, connect=None, local=False):
        ws = Socket()
        t = live.LiveTranslation(cfg, connect=connect or (lambda *a: ws), translate=translate, vad=Vad(),
                                 local=local)
        made.append(t)
        t.start()
        return t, ws
    yield make
    for t in made:
        t.stop()


def test_only_speech_is_paid_for_and_phrase_start_is_kept(run):
    t, ws = run()
    for frame in [QUIET] * 100 + [LOUD] * 5 + [QUIET] * 100:
        t.feed(frame)
    until(lambda: '{"type":"Finalize"}' in ws.sent and t.frames.empty())
    time.sleep(0.05)
    audio = b"".join(x for x in ws.sent if isinstance(x, bytes))
    assert audio.startswith(QUIET * live.PREROLL + LOUD * 5)
    assert len(audio) // 960 == live.PREROLL + 5 + round(live.TAIL_SEC / live.FRAME_SEC) - 1
    assert t.snapshot()["minutes"] < 0.05


def test_interim_then_final_then_translation(run):
    t, ws = run()
    ws.say("We need", final=False, end=False)
    until(lambda: t.snapshot()["interim"] == "We need")
    ws.say("We need the quote", end=False)
    ws.say("by Friday.")
    until(lambda: t.snapshot()["lines"] and t.snapshot()["lines"][0]["state"] == "done")
    got = t.snapshot()
    assert [x["text"] for x in got["lines"]] == ["We need the quote by Friday."]
    assert got["lines"][0]["ru"] == "ru:We need the quote by Friday." and not got["interim"]
    assert not t.snapshot(after=1)["lines"]


def test_phrases_pile_into_one_request_and_keep_their_places(run):
    gate, calls = threading.Event(), []

    def slow(lines, context):
        calls.append([x.id for x in lines])
        gate.wait(3)
        return {x.id: str(x.id) for x in reversed(lines) if x.id != 3}     # одну модель потеряла
    t, ws = run(slow)
    ws.say("One.")
    until(lambda: calls)
    for text in ("Two.", "Three.", "Four."):
        ws.say(text)
    until(lambda: len(t.snapshot()["lines"]) == 4)
    gate.set()
    until(lambda: all(x["state"] != "wait" for x in t.snapshot()["lines"]))
    assert calls == [[1], [2, 3, 4]]
    assert [(x["text"], x["ru"], x["state"]) for x in t.snapshot()["lines"]] == [
        ("One.", "1", "done"), ("Two.", "2", "done"), ("Three.", "", "none"), ("Four.", "4", "done")]


def test_english_continues_after_the_daily_limit(run):
    def spent(lines, context):
        raise LLMQuotaExhausted("сутки")
    t, ws = run(spent)
    ws.say("First.")
    until(lambda: "лимит" in t.snapshot()["notice"])
    ws.say("Second.")
    until(lambda: [x["state"] for x in t.snapshot()["lines"]] == ["none", "none"])
    assert not t.snapshot()["error"]


def test_privacy_stops_sound_and_translation(run, cfg):
    calls = []
    t, ws = run(lambda lines, context: calls.append(1) or {})
    until(lambda: t.frames.empty())
    cfg.always_on.privacy_mode = True
    t.feed(LOUD)
    until(t.stopped.is_set)
    assert not [x for x in ws.sent if isinstance(x, bytes)] and not calls
    assert "приватный" in t.snapshot()["error"]
    with pytest.raises(live.LiveError):
        live.LiveTranslation(cfg, vad=Vad()).start()


def test_lost_connection_is_restored(run):
    sockets = [Socket(), Socket()]
    left = iter(sockets)

    def connect(*a):
        return next(left)
    t, _ = run(connect=connect)
    sockets[0].say("Half a phrase", end=False)
    until(lambda: t.snapshot()["interim"])
    sockets[0].answers.put(None)
    sockets[1].say("Back again.")
    until(lambda: len(t.snapshot()["lines"]) == 2)
    assert [x["text"] for x in t.snapshot()["lines"]] == ["Half a phrase", "Back again."]
    until(lambda: not t.snapshot()["error"])


def test_bad_key_does_not_retry_forever(run):
    class Refused(Exception):
        response = type("R", (), {"status_code": 401})
    tries = []

    def connect(*a):
        tries.append(1)
        raise Refused
    t, _ = run(connect=connect)
    until(t.stopped.is_set)
    assert len(tries) == 1 and "ключ" in t.snapshot()["error"]


def test_stalled_network_never_blocks_recording_or_memory(cfg):
    t = live.LiveTranslation(cfg, vad=Vad())
    began = time.monotonic()
    for _ in range(live.QUEUE_FRAMES * 5):
        t.feed(LOUD)
    assert time.monotonic() - began < 1 and t.frames.qsize() == live.QUEUE_FRAMES
    assert "пропущена" in t.snapshot()["notice"]


def test_unsure_sound_is_not_invented_speech(run):
    t, ws = run()
    ws.say("Thank you.", confidence=0.2)
    ws.say("Real words.")
    until(lambda: t.snapshot()["lines"])
    assert [x["text"] for x in t.snapshot()["lines"]] == ["Real words."]


def test_log_has_no_speech(run, caplog):
    def broken(lines, context):
        raise ValueError(lines[0].text)
    t, ws = run(broken)
    ws.say("Secret price.")
    until(lambda: t.snapshot()["lines"] and t.snapshot()["lines"][0]["state"] == "none")
    assert "Secret" not in caplog.text


def test_minute_limit_asks_the_other_model(cfg, monkeypatch):
    from transcriber.ai import llm
    asked = []

    def chat(messages, key, model, **kw):
        asked.append(model)
        if len(asked) == 1:
            raise llm.LLMUnavailable("429")
        return {"lines": [{"id": 1, "ru": " Да. "}, {"id": "2", "ru": "x"}, "мусор"]}
    monkeypatch.setattr(llm, "chat_json", chat)
    monkeypatch.setattr("transcriber.vocab.keyterms", lambda cfg: [])
    blocked = set()
    assert live.groq_translate(cfg, blocked, lambda: None)([live.Line(1, 0, "Yes.")], []) == {1: "Да."}
    assert asked == list(live.MODELS) and not blocked


def test_api_and_recorder_wiring(cfg, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from tests.test_recorder_manual import FakeVad, NoSource
    from transcriber.capture.recorder import Recorder
    from transcriber.state import AppState
    from transcriber.webapi import build_app

    cfg.always_on.output_dir = str(tmp_path)
    rec = Recorder(NoSource(), cfg.always_on.pending_dir, vad=FakeVad(), noise_floor=0)
    state = AppState(cfg, recorder=rec)
    heard = []
    monkeypatch.setattr(live.LiveTranslation, "start", lambda self: None)
    monkeypatch.setattr(live.LiveTranslation, "feed", lambda self, frame: heard.append(frame))
    client = TestClient(build_app(state))
    assert client.get("/api/live").json()["on"] is False
    assert client.post("/api/live/start", json={}).status_code == 200
    rec._handle(LOUD, QUIET)                     # свой голос в перевод не уходит
    assert heard == [QUIET] and client.get("/api/live").json()["on"]
    assert "textContent" in client.get("/live").text
    client.post("/api/live/stop", json={})
    rec._handle(LOUD, QUIET)
    assert len(heard) == 1 and not client.get("/api/live").json()["on"]


def test_nobody_watches_so_nobody_pays(run):
    t, ws = run()
    until(lambda: t.frames.empty())
    now = time.monotonic()
    t.clock = lambda: now + live.UNWATCHED_SEC + 1
    until(t.stopped.is_set)


def test_translation_backlog_is_bounded(cfg):
    t = live.LiveTranslation(cfg, vad=Vad(), translate=lambda *a: {})
    for n in range(live.MAX_PENDING + 25):
        t._hear({"type": "Results", "is_final": True, "speech_final": True,
                 "channel": {"alternatives": [{"transcript": f"Line {n}.", "confidence": 1}]}})
    lines = t.snapshot()["lines"]
    assert len(t._pending) == live.MAX_PENDING
    assert [x["state"] for x in lines[:25]] == ["none"] * 25 and lines[25]["state"] == "wait"


@pytest.fixture
def app(cfg, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from transcriber.state import AppState
    from transcriber.webapi import build_app
    cfg.always_on.output_dir = str(tmp_path)
    state = AppState(cfg, recorder=SimpleNamespace(listener=None))
    monkeypatch.setattr(live.LiveTranslation, "start", lambda self: None)
    return state, TestClient(build_app(state))


def test_closed_window_leaves_no_text(app):
    state, client = app
    state.live_start()
    state.live._parts = ["Secret."]
    state.live._close_phrase()
    state.live_stop()
    assert client.get("/api/live").json()["lines"]          # остановили, но ещё читаем
    state.live_close()
    assert not client.get("/api/live").json()["lines"] and state.recorder.listener is None


def test_open_reports_what_is_missing(app):
    state, client = app

    def open_live():
        raise live.LiveError("Нужен ключ")
    state.on_open_live = open_live
    answer = client.post("/api/live/open", json={})
    assert answer.status_code == 400 and answer.json()["detail"] == "Нужен ключ"


def test_local_model_translates_speech_as_it_goes(run):
    asked = []

    def translate(lines, context):
        asked.append(lines[0].text)
        return {x.id: "ru:" + x.text for x in lines}
    t, ws = run(translate, local=True)
    ws.say("We need", final=False, end=False)                       # два слова переводить рано
    ws.say("We need the quote", final=False, end=False)
    until(lambda: t.snapshot()["interim_ru"] == "ru:We need the quote")
    ws.say("We need the quote today.")
    until(lambda: t.snapshot()["lines"] and t.snapshot()["lines"][0]["state"] == "done")
    got = t.snapshot()
    assert got["lines"][0]["ru"] == "ru:We need the quote today." and not got["interim_ru"]
    assert asked[0] == "Hello." and "We need" not in asked          # прогрев и ничего лишнего


def test_late_draft_does_not_cover_a_finished_phrase(run):
    gate, entered = threading.Event(), threading.Event()

    def translate(lines, context):
        if lines[0].text == "One two three":
            entered.set()
            gate.wait(3)
        return {x.id: "ru" for x in lines}
    t, ws = run(translate, local=True)
    ws.say("One two three", final=False, end=False)
    assert entered.wait(2)
    ws.say("One two three four.")
    until(lambda: t.snapshot()["lines"])
    gate.set()
    until(lambda: t.snapshot()["lines"][0]["state"] == "done")
    assert t.snapshot()["interim_ru"] == ""


def test_broken_local_model_keeps_english(run):
    def broken(lines, context):
        raise RuntimeError
    t, ws = run(broken, local=True)
    ws.say("Still readable.")
    until(lambda: t.snapshot()["lines"] and t.snapshot()["lines"][0]["state"] == "none")
    assert "не сработала" in t.snapshot()["notice"]

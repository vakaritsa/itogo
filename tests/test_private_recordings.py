"""Записанное в приватном режиме не уходит в облако и после его выключения."""
from datetime import datetime

import pytest

from tests.test_recorder_manual import FakeVad, NoSource, SILENCE, SPEECH
from transcriber import privacy, worker
from transcriber.capture.recorder import Recorder
from transcriber.capture.session import Session
from transcriber.config import Config
from transcriber.settings import apply
from transcriber.state import AppState
from transcriber.transcribe import Segment


@pytest.fixture
def cfg(tmp_path):
    c = Config(groq_api_key="g", deepgram_api_key="")
    c.always_on.output_dir = str(tmp_path)
    return c


def recorded(cfg, **kw):
    import wave
    s = Session.create(cfg.always_on.pending_dir, datetime(2026, 12, 23, 10), "Zoom", kind="mic", **kw)
    with wave.open(str(s.mic_wav), "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        w.writeframes(bytes(32000 * 5))
    s.update_meta(state="ready", duration_sec=5.0)
    return s


def process(s, cfg, seen):
    def stt(path, run):
        seen.append(privacy.enabled(run))
        return [Segment(0, 1, "Секретная цена двести.")], "local"
    return worker.process_session(s, cfg, stt_fn=stt, diarize_fn=lambda *a: [], voiced_fn=lambda *a: 5.0,
                                  to_opus_fn=lambda src, dst: src)


def test_private_after_the_switch_is_off(cfg):
    seen = []
    out = process(recorded(cfg, private=True), cfg, seen)
    assert seen == [True] and privacy.is_private(out.read_text(encoding="utf-8"))
    assert not cfg.always_on.privacy_mode
    state = AppState(cfg)
    assert not state.enhance(out, enhance_fn=lambda *a, **k: pytest.fail("текст ушёл в облако"))
    calls = []
    out.write_text(privacy.allow_cloud(out.read_text(encoding="utf-8")), encoding="utf-8")
    assert state.enhance(out, enhance_fn=lambda *a, **k: calls.append(1) or {}, chat_fn=object()) and calls


def test_ordinary_recording_is_unchanged(cfg):
    seen = []
    out = process(recorded(cfg), cfg, seen)
    assert seen == [False] and "private" not in out.read_text(encoding="utf-8")


def test_mode_is_remembered_from_start_and_from_the_middle(cfg):
    rec = Recorder(NoSource(), cfg.always_on.pending_dir, vad=FakeVad(), noise_floor=0)
    rec.private_fn = lambda: cfg.always_on.privacy_mode
    state = AppState(cfg, recorder=rec)
    rec.start_manual()
    rec._handle(SPEECH, SILENCE)
    session = rec._session
    assert not session.read_meta().get("private")
    apply(state, {"privacy_mode": True}, save_fn=lambda c: None, autostart_fn=lambda: False)
    apply(state, {"privacy_mode": False}, save_fn=lambda c: None, autostart_fn=lambda: False)
    assert session.read_meta()["private"]                    # включали хоть на миг — вся запись личная
    rec.stop()
    cfg.always_on.privacy_mode = True
    rec.start_manual()
    assert rec._session.read_meta()["private"]
    rec.stop()


def test_owner_allows_one_recording(cfg):
    s = recorded(cfg, private=True)
    s.update_meta(state="failed", attempts=6, error="Для приватного режима установите локальную модель")
    state = AppState(cfg)
    assert state.snapshot()["intake"][0]["private"]
    assert state.allow_intake(s.dir.name)
    meta = s.read_meta()
    assert not meta["private"] and meta["state"] == "ready" and meta["attempts"] == 0
    assert not state.allow_intake(s.dir.name) and not state.allow_intake("../чужое")


def test_flag_lives_only_in_the_header():
    md = "---\ndate: x\nprivate: true\n---\n\nprivate: true\n"
    assert privacy.is_private(md)
    assert privacy.allow_cloud(md) == "---\ndate: x\n---\n\nprivate: true\n"


def recorder(cfg):
    rec = Recorder(NoSource(), cfg.always_on.pending_dir, vad=FakeVad(), noise_floor=0)
    rec.private_fn = lambda: cfg.always_on.privacy_mode
    return rec


def test_private_meeting_is_never_streamed_to_live_translation(cfg):
    from transcriber.live import LiveError
    rec, heard = recorder(cfg), []
    state = AppState(cfg, recorder=rec)
    cfg.always_on.privacy_mode = True
    rec.start_manual()
    cfg.always_on.privacy_mode = False               # режим выключили, а запись осталась личной
    rec.listener = heard.append
    rec._handle(SPEECH, SPEECH)
    assert not heard
    cfg.deepgram_api_key = "d"
    with pytest.raises(LiveError):
        state.live_start()
    rec.stop()
    rec.start_manual()
    rec._handle(SPEECH, SPEECH)
    assert heard == [SPEECH]
    rec.stop()


def test_recording_that_ends_while_privacy_turns_on_is_private(cfg):
    rec = recorder(cfg)
    state = AppState(cfg, recorder=rec)
    rec.start_manual()
    session = rec._session
    rec._elapsed = 5

    class Settings(type(cfg.always_on)):
        def __setattr__(self, name, value):
            if name == "privacy_mode" and value:
                rec.stop_manual()                    # «Стоп» попал ровно между двумя шагами
            super().__setattr__(name, value)
    cfg.always_on.__class__ = Settings
    apply(state, {"privacy_mode": True}, save_fn=lambda c: None, autostart_fn=lambda: False)
    assert session.read_meta()["private"] and session.read_meta()["state"] == "ready"


def test_sound_from_before_does_not_leak_into_the_next_recording(cfg):
    rec = recorder(cfg)
    state = AppState(cfg, recorder=rec)
    cfg.always_on.privacy_mode = True
    rec._handle(SILENCE, SILENCE)
    assert rec._pad_pairs
    apply(state, {"privacy_mode": False}, save_fn=lambda c: None, autostart_fn=lambda: False)
    assert not rec._pad_pairs


def test_permission_belongs_to_the_meeting_not_to_the_file_name(cfg, tmp_path):
    from fastapi.testclient import TestClient
    from transcriber.webapi import build_app
    path = tmp_path / "2026-12" / "a.md"
    path.parent.mkdir()
    path.write_text("---\nsession: new\nprivate: true\n---\n", encoding="utf-8")
    client = TestClient(build_app(AppState(cfg)))
    ask = lambda session: client.post("/api/transcript/allow_cloud",                       # noqa: E731
                                      json={"rel": "2026-12/a.md", "session": session}).status_code
    assert ask("old") == 409 and privacy.is_private(path.read_text(encoding="utf-8"))
    assert ask("new") == 200 and not privacy.is_private(path.read_text(encoding="utf-8"))


def test_private_sound_is_not_padded_into_an_ordinary_recording(cfg):
    from transcriber.capture.vad import Event
    rec = recorder(cfg)
    rec.auto, written = True, []
    cfg.always_on.privacy_mode = True
    rec._handle(SILENCE, SILENCE)
    cfg.always_on.privacy_mode = False               # очистить предзапись ещё не успели
    rec.cutter.feed = lambda *a, **k: [Event(kind="open")]
    real = rec._write
    rec._write = lambda mic, sys: written.append(mic) or real(mic, sys)
    rec._handle(SPEECH, SPEECH)
    assert written == [SPEECH]
    rec.stop()

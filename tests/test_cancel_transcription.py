from datetime import datetime, timedelta

from tests.test_recorder import FakeSource, FakeVad, SPEECH, SILENCE
from tests.test_webapi import client
from tests.test_worker import _session
from transcriber import worker
from transcriber.capture.recorder import Recorder
from transcriber.privacy import require_cloud
from transcriber.transcribe import Segment


def test_auto_cancel_waits_for_a_break(tmp_path):
    rec = Recorder(FakeSource([]), tmp_path, vad=FakeVad(), silence_timeout_sec=0.3)
    for _ in range(20):
        rec._handle(SPEECH, SILENCE)
    assert rec.stop_without_transcription(rec.status()["session"])
    for _ in range(100):
        rec._handle(SPEECH, SILENCE)
    assert not rec.status()["session"]
    for _ in range(15):
        rec._handle(SILENCE, SILENCE)
    rec._handle(SPEECH, SILENCE)
    assert rec.status()["session"]
    rec.stop_manual()


def test_cancel_before_sending_survives_restart(tmp_path):
    c, state = client(tmp_path)
    session = _session(tmp_path)
    name = session.dir.name
    assert c.post("/api/intake/cancel", json={"name": "../bad"}).status_code == 409
    assert c.post("/api/intake/cancel", json={"name": name}).json()["ok"]
    _, restarted = client(tmp_path)
    assert restarted._intake()[0]["state"] == "cancelled"
    assert restarted.retry_all() == 0
    assert not worker.sessions_to_work(session.dir.parent)
    assert worker.process_session(session, state.cfg) is None
    assert session.mic_wav.exists()
    assert restarted.retry_intake(name)
    assert worker.sessions_to_work(session.dir.parent) == [session]


def test_cancel_during_request_blocks_retry_and_next_track(tmp_path):
    _, state = client(tmp_path)
    session = _session(tmp_path)
    name = session.dir.name
    calls = []

    def request(path, cfg):
        require_cloud(cfg)
        calls.append("sent")
        assert state.cancel_intake(name)
        assert state._intake()[0]["state"] == "cancelling"
        assert not state.retry_intake(name)
        require_cloud(cfg)
        calls.append("unexpected retry")
        return [Segment(0, 1, "test")], "deepgram"

    state.set_processing(name)
    assert worker.process_session(session, state.cfg, stt_fn=request, voiced_fn=lambda p: 30,
                                  to_opus_fn=lambda src, dst: dst) is None
    state.set_processing(None)
    assert calls == ["sent"]
    assert state._intake()[0]["state"] == "cancelled"
    assert not list(tmp_path.rglob("*.md"))
    assert not worker.sessions_to_work(session.dir.parent)
    require_cloud(state.cfg)


def test_stop_without_transcription_while_paused(tmp_path):
    c, state = client(tmp_path)
    pending = state.cfg.always_on.pending_dir
    rec = state.recorder = Recorder(FakeSource([]), pending, vad=FakeVad(), auto=False)
    assert rec.start_manual()
    for _ in range(110):
        rec._handle(SPEECH, SILENCE)
    name = rec.status()["session"]
    rec.pause()
    assert c.post("/api/record/cancel", json={"name": "stale"}).status_code == 409
    assert rec.status()["session"] == name
    assert c.post("/api/record/cancel", json={"name": name}).json()["ok"]
    assert not rec.status()["session"]
    assert state._intake()[0]["state"] == "cancelled"
    assert not worker.sessions_to_work(pending, datetime.now() + timedelta(days=1))
    assert state.retry_intake(name)
    assert worker.sessions_to_work(pending)[0].mic_wav.exists()


def test_grace_period_after_normal_stop(tmp_path):
    _, state = client(tmp_path)
    pending = state.cfg.always_on.pending_dir
    rec = Recorder(FakeSource([]), pending, vad=FakeVad(), auto=False)
    assert rec.start_manual()
    for _ in range(110):
        rec._handle(SPEECH, SILENCE)
    before = datetime.now()
    rec.stop_manual()
    assert not worker.sessions_to_work(pending, before + timedelta(seconds=14))
    assert worker.sessions_to_work(pending, datetime.now() + timedelta(seconds=16))
    name = state._intake()[0]["name"]
    state.recorder = rec
    assert state.cancel_recording(name)
    assert not worker.sessions_to_work(pending, datetime.now() + timedelta(days=1))


def test_real_deepgram_retry_guard(tmp_path, monkeypatch):
    import urllib.error
    from transcriber.config import Config
    from transcriber.stt import deepgram_client

    _, state = client(tmp_path)
    cfg = Config(deepgram_api_key="test-key", diarization_engine="deepgram", voice_names=False)
    cfg.always_on.output_dir = str(tmp_path)
    session = _session(tmp_path)
    calls = []

    def offline(req, **kwargs):
        calls.append(req.host)
        assert state.cancel_intake(session.dir.name)
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(deepgram_client, "open_cloud", offline)
    monkeypatch.setattr(deepgram_client.time, "sleep", lambda delay: None)
    assert worker.process_session(session, cfg, voiced_fn=lambda p: 30,
                                  to_opus_fn=lambda src, dst: src) is None
    assert calls == ["api.deepgram.com"]
    assert state._intake()[0]["state"] == "cancelled"

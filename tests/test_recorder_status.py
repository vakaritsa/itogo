import json

import numpy as np

from transcriber.capture.recorder import Recorder

SPEECH = (np.ones(480, dtype=np.int16) * 3000).tobytes()
SILENCE = np.zeros(480, dtype=np.int16).tobytes()


class FakeVad:
    def is_speech(self, frame, rate):
        return any(frame)


class FakeSource:
    def __init__(self):
        self.closed = False

    def read(self):
        return None

    def close(self):
        self.closed = True


def make(tmp_path):
    return Recorder(source=FakeSource(), pending_dir=tmp_path, vad=FakeVad(),
                    silence_timeout_sec=99, min_segment_sec=0.1, noise_floor=0)


def test_status_idle(tmp_path):
    r = make(tmp_path)
    st = r.status()
    assert st["state"] == "idle"
    assert st["session"] is None
    assert st["elapsed"] == 0.0


def test_status_recording(tmp_path):
    r = make(tmp_path)
    for _ in range(5):
        r._handle(SPEECH, SILENCE)
    st = r.status()
    assert st["state"] == "recording"
    assert st["session"] is not None
    assert st["elapsed"] > 0
    assert "source_app" in st


def test_end_current_segment_saves_and_keeps_listening(tmp_path):
    r = make(tmp_path)
    for _ in range(5):
        r._handle(SPEECH, SILENCE)
    r.end_current_segment()
    sessions = [p for p in tmp_path.iterdir() if p.is_dir()]
    assert len(sessions) == 1
    meta = json.loads((sessions[0] / "meta.json").read_text(encoding="utf-8"))
    assert meta["state"] == "ready"          # запись сохранена
    assert r.status()["state"] == "idle"     # но не пауза — слушаем дальше
    assert r._paused is False


def test_end_current_segment_when_idle_is_noop(tmp_path):
    r = make(tmp_path)
    r.end_current_segment()
    assert [p for p in tmp_path.iterdir() if p.is_dir()] == []

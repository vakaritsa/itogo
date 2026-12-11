"""Созвон пишется сам, когда звучат обе стороны."""
from pathlib import Path

import numpy as np

from transcriber.capture.meetings import MeetingWatcher
from transcriber.capture.recorder import Recorder
from transcriber.state import AppState

SPEECH = (np.ones(480, dtype=np.int16) * 3000).tobytes()
SILENCE = np.zeros(480, dtype=np.int16).tobytes()


class AO:
    auto_record_calls = True

    def __init__(self, root):
        self.output_dir = str(root)

    @property
    def root(self):
        return Path(self.output_dir)

    @property
    def pending_dir(self):
        return self.root / "pending"


class Cfg:
    def __init__(self, root, auto=True):
        self.always_on = AO(root)
        self.always_on.auto_record_calls = auto


class Rec:
    def __init__(self, heard):
        self.heard, self.started, self.recording = heard, [], False

    def start_manual(self, kind, source_app=None):
        self.started.append((kind, source_app))
        self.recording = True
        return True

    def stop_manual(self):
        self.recording = False

    def status(self):
        return {"state": "recording" if self.recording else "idle", "session": None,
                "paused": False, "heard": self.heard}


def make(tmp_path, heard, auto=True):
    box = {"meeting": "Zoom"}
    st = AppState(Cfg(tmp_path, auto), recorder=Rec(heard),
                  watcher=MeetingWatcher(end_grace_sec=5), detect_fn=lambda: box["meeting"])
    return st, box


def test_call_with_both_sides_talking_starts_by_itself(tmp_path):
    st, _ = make(tmp_path, {"mic": 3.0, "sys": 1.0})
    st.meeting_tick(now=0)
    assert st.recorder.started == [("meeting", "Zoom")]
    assert st.snapshot(full=False)["meeting"]["prompt"] is None


def test_one_side_silent_only_asks(tmp_path):
    st, _ = make(tmp_path, {"mic": None, "sys": 1.0})
    st.meeting_tick(now=0)
    assert st.recorder.started == []
    assert st.snapshot(full=False)["meeting"]["prompt"] == "Zoom"


def test_switched_off_only_asks(tmp_path):
    st, _ = make(tmp_path, {"mic": 1.0, "sys": 1.0}, auto=False)
    st.meeting_tick(now=0)
    assert st.recorder.started == []


def test_stopped_by_hand_mid_call_is_not_restarted(tmp_path):
    st, _ = make(tmp_path, {"mic": 1.0, "sys": 1.0})
    st.meeting_tick(now=0)
    st.stop_recording()
    st.meeting_tick(now=1)
    st.meeting_tick(now=2)
    assert len(st.recorder.started) == 1


def test_call_end_still_stops_auto_recording(tmp_path):
    st, box = make(tmp_path, {"mic": 1.0, "sys": 1.0})
    st.meeting_tick(now=0)
    box["meeting"] = None
    st.meeting_tick(now=1)
    st.meeting_tick(now=10)
    assert st.recorder.recording is False


def test_recorder_remembers_speech_while_idle(tmp_path):
    class Vad:
        def is_speech(self, frame, rate):
            return any(frame)

    class NoSource:
        def read(self):
            return None

        def close(self):
            pass

    r = Recorder(source=NoSource(), pending_dir=tmp_path, vad=Vad(), noise_floor=0,
                 auto=False)
    assert r.heard_ago() == {"mic": None, "sys": None}
    r._handle(SPEECH, SILENCE)
    heard = r.heard_ago()
    assert heard["mic"] is not None and heard["mic"] < 1 and heard["sys"] is None

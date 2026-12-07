from pathlib import Path

from transcriber.capture.meetings import MeetingWatcher
from transcriber.state import AppState


class AO:
    def __init__(self, root):
        self.output_dir = str(root)

    @property
    def root(self):
        return Path(self.output_dir)

    @property
    def pending_dir(self):
        return self.root / "pending"


class Cfg:
    def __init__(self, root):
        self.always_on = AO(root)


class Rec:
    def __init__(self):
        self.started = []
        self.stopped = 0
        self.recording = False

    def start_manual(self, kind, source_app=None):
        if self.recording:
            return False
        self.started.append((kind, source_app))
        self.recording = True
        return True

    def stop_manual(self):
        self.stopped += 1
        self.recording = False

    def status(self):
        return {"state": "recording" if self.recording else "idle",
                "session": None, "elapsed": 0.0, "source_app": None,
                "started": None, "paused": False}


def make(tmp_path, meeting=None):
    box = {"meeting": meeting}
    st = AppState(Cfg(tmp_path), recorder=Rec(), watcher=MeetingWatcher(end_grace_sec=5),
                  detect_fn=lambda: box["meeting"])
    return st, box


def test_start_and_stop_recording(tmp_path):
    st, _ = make(tmp_path)
    assert st.start_recording("mic") is True
    assert st.recorder.started == [("mic", None)]
    st.stop_recording()
    assert st.recorder.stopped == 1


def test_meeting_detected_offers_prompt_in_snapshot(tmp_path):
    st, _ = make(tmp_path, meeting="Zoom")
    st.meeting_tick(now=0)
    snap = st.snapshot()
    assert snap["meeting"] == {"app": "Zoom", "prompt": "Zoom"}


def test_accepting_prompt_records_meeting_with_app_name(tmp_path):
    st, _ = make(tmp_path, meeting="Teams")
    st.meeting_tick(now=0)
    st.accept_prompt()
    assert st.recorder.started == [("meeting", "Teams")]
    st.meeting_tick(now=1)
    assert st.snapshot()["meeting"]["prompt"] is None


def test_recording_from_prompt_stops_when_meeting_ends(tmp_path):
    st, box = make(tmp_path, meeting="Teams")
    st.meeting_tick(now=0)
    st.accept_prompt()
    box["meeting"] = None
    st.meeting_tick(now=1)
    st.meeting_tick(now=7)
    assert st.recorder.stopped == 1


def test_dismiss_hides_prompt(tmp_path):
    st, _ = make(tmp_path, meeting="Zoom")
    st.meeting_tick(now=0)
    st.dismiss_prompt()
    assert st.snapshot()["meeting"]["prompt"] is None


def test_no_detection_without_watcher(tmp_path):
    st = AppState(Cfg(tmp_path), recorder=Rec())
    st.meeting_tick(now=0)
    assert st.snapshot()["meeting"] == {"app": None, "prompt": None}


def test_open_journal_calls_hook(tmp_path):
    st, _ = make(tmp_path)
    calls = []
    st.on_open_journal = lambda: calls.append(1)
    st.open_journal()
    assert calls == [1]

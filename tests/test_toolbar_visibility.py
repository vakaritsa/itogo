from pathlib import Path

from transcriber.capture.meetings import MeetingWatcher
from transcriber.state import AppState


class AO:
    toolbar_mode = "auto"

    def __init__(self, root):
        self.output_dir = str(root)

    @property
    def root(self):
        return Path(self.output_dir)

    @property
    def pending_dir(self):
        return self.root / "pending"


class Cfg:
    def __init__(self, root, mode="auto"):
        self.always_on = AO(root)
        self.always_on.toolbar_mode = mode


class Rec:
    def __init__(self):
        self.session = None

    def status(self):
        return {"state": "recording" if self.session else "idle",
                "session": self.session, "elapsed": 0.0, "source_app": None,
                "started": None, "paused": False}


def make(tmp_path, mode="auto", meeting=None):
    box = {"meeting": meeting}
    st = AppState(Cfg(tmp_path, mode), recorder=Rec(), watcher=MeetingWatcher(),
                  detect_fn=lambda: box["meeting"])
    return st, box


def test_auto_mode_hidden_when_idle(tmp_path):
    st, _ = make(tmp_path)
    assert st.toolbar_visible() is False


def test_auto_mode_shows_while_recording_and_hides_after(tmp_path):
    st, _ = make(tmp_path)
    st.recorder.session = "s1"
    assert st.toolbar_visible() is True
    st.recorder.session = None
    assert st.toolbar_visible() is False


def test_auto_mode_shows_for_meeting_prompt(tmp_path):
    st, _ = make(tmp_path, meeting="Zoom")
    st.meeting_tick(now=0)
    assert st.toolbar_visible() is True


def test_close_hides_until_next_event(tmp_path):
    st, _ = make(tmp_path)
    st.recorder.session = "s1"
    st.toolbar_close()
    assert st.toolbar_visible() is False          # эту запись больше не показываем
    st.recorder.session = None
    st.recorder.session = "s2"                    # новая запись — снова видно
    assert st.toolbar_visible() is True


def test_tray_click_pins_until_closed(tmp_path):
    st, _ = make(tmp_path)
    st.toolbar_open()
    assert st.toolbar_visible() is True
    st.toolbar_close()
    assert st.toolbar_visible() is False


def test_always_mode_visible_until_closed(tmp_path):
    st, _ = make(tmp_path, mode="always")
    assert st.toolbar_visible() is True
    st.toolbar_close()
    assert st.toolbar_visible() is False
    st.toolbar_open()
    assert st.toolbar_visible() is True


def test_detection_can_be_switched_off(tmp_path):
    st, _ = make(tmp_path, meeting="Zoom")
    st.detect_enabled = False
    st.meeting_tick(now=0)
    assert st.snapshot(full=False)["meeting"]["prompt"] is None

def test_close_prompt_only_hides_current_call(tmp_path):
    st, box = make(tmp_path, meeting="Zoom")
    st.meeting_tick(now=0)
    st.toolbar_close()
    assert not st.toolbar_visible()
    box["meeting"] = None
    st.meeting_tick(now=5)
    box["meeting"] = "Zoom"
    st.meeting_tick(now=10)
    assert st.toolbar_visible()


def test_untouched_prompt_slides_into_dot_and_hover_brings_it_back(tmp_path):
    st, _ = make(tmp_path, meeting="Zoom")
    st.meeting_tick(now=0)
    assert st.toolbar_view(False, 0) == "full"
    assert st.toolbar_view(True, 11) == "full"          # мышь на панельке — ждём дальше
    assert st.toolbar_view(False, 22) == "full"
    assert st.toolbar_view(False, 23) == "dot"
    assert st.toolbar_view(True, 30) == "dot"           # пролетела мимо
    assert st.toolbar_view(False, 30.1) == "dot"
    assert st.toolbar_view(True, 31) == "dot"
    assert st.toolbar_view(True, 31.3) == "full"
    st.dismiss_prompt()
    assert st.toolbar_view(False, 32) == "hidden"


def test_new_event_tray_click_and_lost_sound_open_the_dot(tmp_path):
    st, _ = make(tmp_path)
    st.recorder.session = "s1"
    st.toolbar_view(False, 0)
    assert st.toolbar_view(False, 12) == "dot"
    st.recorder.session = "s2"
    assert st.toolbar_view(False, 13) == "full"
    assert st.toolbar_view(False, 25) == "dot"
    st.toolbar_open()
    assert st.toolbar_view(False, 26) == "full"
    assert st.toolbar_view(False, 38) == "dot"
    ok = st.recorder.status
    st.recorder.status = lambda: {**ok(), "device_error": "нет микрофона"}
    assert st.toolbar_view(False, 60) == "full"


def test_toolbar_opened_by_hand_also_folds_and_tray_click_reopens(tmp_path):
    st, _ = make(tmp_path)
    st.toolbar_open()
    assert [st.toolbar_view(False, t) for t in (0, 11, 12, 100)] == ["full", "full", "dot", "dot"]
    st.toolbar_open()
    assert st.toolbar_view(False, 101) == "full"
    st.toolbar_close()
    assert st.toolbar_view(False, 102) == "hidden"


def test_visible_box_of_dot_is_bottom_right_corner():
    from transcriber.toolbar_window import visible_box
    assert visible_box(True, 430, 52, 1) == (0, 0, 430, 52)
    assert visible_box(False, 645, 78, 1.5) == (591, 24, 645, 78)

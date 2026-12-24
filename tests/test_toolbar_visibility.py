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


def test_mouse_shows_arrow_and_only_click_opens(tmp_path):
    st, _ = make(tmp_path, meeting="Zoom")
    st.meeting_tick(now=0)
    assert [st.toolbar_view(False, t) for t in (0, 11, 12)] == ["full", "full", "dot"]   # не заметили — 12 секунд
    assert st.toolbar_view(True, 30) == "dot"           # пролетела мимо
    assert st.toolbar_view(False, 30.1) == "dot"
    assert [st.toolbar_view(True, t) for t in (31, 31.2, 60)] == ["dot", "peek", "peek"]
    st.toolbar_expand()
    assert st.toolbar_view(True, 61) == "full"
    assert [st.toolbar_view(False, t) for t in (63, 64)] == ["full", "dot"]              # мышь ушла — 3 секунды
    st.dismiss_prompt()
    assert st.toolbar_view(False, 65) == "hidden"


def test_arrow_folds_at_once_and_setting_can_keep_it_open(tmp_path):
    st, _ = make(tmp_path, mode="always")
    st.cfg.always_on.toolbar_fold = "never"
    st.toolbar_open()
    assert [st.toolbar_view(False, t) for t in (0, 5000)] == ["full", "full"]
    st.toolbar_fold()
    assert st.toolbar_view(False, 5001) == "dot"
    st.toolbar_open()
    assert st.toolbar_view(False, 5002) == "full"


class Dictating:
    phase = "idle"

    def status(self):
        return {"phase": self.phase}


def test_view_returns_after_dictation_and_finished_event(tmp_path):
    st, _ = make(tmp_path)
    st.dictation = Dictating()
    st.recorder.session = "s1"
    assert [st.toolbar_view(False, t) for t in (0, 12)] == ["full", "dot"]
    st.dictation.phase = "listen"
    assert st.toolbar_view(False, 13) == "full"
    st.dictation.phase = "idle"
    assert st.toolbar_view(False, 14) == "dot"          # раньше раскрывалась заново
    st.toolbar_open()
    st.toolbar_view(False, 15); st.toolbar_fold()
    st.recorder.session = None                          # событие кончилось, нового нет
    assert st.toolbar_view(False, 16) == "dot"
    st.recorder.session = "s2"
    assert st.toolbar_view(False, 17) == "full"


def test_lost_sound_opens_the_dot(tmp_path):
    st, _ = make(tmp_path)
    st.recorder.session = "s1"
    assert [st.toolbar_view(False, t) for t in (0, 12)] == ["full", "dot"]
    ok = st.recorder.status
    st.recorder.status = lambda: {**ok(), "device_error": "нет микрофона"}
    assert [st.toolbar_view(False, t) for t in (60, 90)] == ["full", "full"]
    st.toolbar_fold()                                   # про этот сбой уже знают
    assert st.toolbar_view(False, 91) == "dot"
    st.recorder.status = lambda: {**ok(), "device_error": "нет динамиков"}
    assert st.toolbar_view(False, 92) == "full"


def test_new_recording_after_quiet_question_opens(tmp_path):
    st, _ = make(tmp_path)
    st.recorder.session = "s1"
    st.toolbar_view(False, 0)
    ok = st.recorder.status
    st.recorder.status = lambda: {**ok(), "ask_stop": True}
    st.toolbar_view(False, 1); st.toolbar_fold(); st.toolbar_view(False, 2)
    st.recorder.status = ok
    assert st.toolbar_view(False, 3) == "dot"           # та же запись, вопрос снят
    st.recorder.session = "s2"
    assert st.toolbar_view(False, 4) == "full"


def test_visible_box_of_dot_is_bottom_right_corner():
    from transcriber.toolbar_window import visible_box
    assert visible_box("full", 430, 52, 1) == (0, 0, 430, 52)
    assert visible_box("dot", 645, 78, 1.5) == (591, 24, 645, 78)
    assert visible_box("peek", 430, 52, 1) == (334, 16, 430, 52)


def test_dot_is_on_screen_right_after_start(tmp_path):
    from transcriber.config import AlwaysOn
    assert AlwaysOn().toolbar_mode == "always"
    st, _ = make(tmp_path, mode="always")
    assert [st.toolbar_view(False, t) for t in (0, 100)] == ["dot", "dot"]
    st.toolbar_expand()                                 # созвона нет, но нажатие раскрывает
    assert [st.toolbar_view(False, t) for t in (100, 102, 103)] == ["full", "full", "dot"]
    st.recorder.session = "s1"
    assert st.toolbar_view(False, 101) == "full"


def test_dot_can_live_anywhere_and_panel_still_fits():
    from transcriber.toolbar_window import fit, parse_place
    screen = (0, 0, 1920, 1040)
    assert fit((700, 500), (36, 36), screen) == (700, 500)
    assert fit((40, 40), (36, 36), screen) == (40, 40)
    assert fit((40, 40), (430, 104), screen) == (430, 104)      # раскрытая не уезжает за край
    assert fit((5000, 5000), (36, 36), screen) == (1920, 1040)  # экран отключили
    assert fit((-1900, 10), (36, 36), (-1920, 0, 0, 1040)) == (-1884, 36)
    assert parse_place("700,500") == (700, 500) and parse_place("-5,3") == (-5, 3)
    assert [parse_place(x) for x in ("", "1", "a,b", "1,2,3", "9999999,1")] == [None] * 5


def test_drag_request_is_checked(tmp_path):
    from tests.test_webapi import client
    c, state = client(tmp_path)
    assert c.post("/api/toolbar/drag", json={"dx": 18, "dy": 20.5}).status_code == 200
    assert state.toolbar_drag == (18.0, 20.5)
    for bad in ({}, {"dx": "1", "dy": 1}, {"dx": -1, "dy": 1}, {"dx": True, "dy": 1}):
        assert c.post("/api/toolbar/drag", json=bad).status_code == 400

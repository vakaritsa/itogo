import threading
import time
from types import SimpleNamespace

import pytest

from transcriber.capture.recorder import Recorder
from transcriber.config import Config
from transcriber.dictation import Dictation
from transcriber.state import AppState
from tests.test_recorder_manual import FakeVad, NoSource, SPEECH, SILENCE


@pytest.fixture
def setup(tmp_path):
    cfg = Config()
    cfg.always_on.output_dir = str(tmp_path)
    rec = Recorder(NoSource(), cfg.always_on.pending_dir, vad=FakeVad(), noise_floor=0)
    state = AppState(cfg, recorder=rec)
    actions = []
    desktop = SimpleNamespace(foreground=lambda: (1, 2),
                              insert=lambda text, target: actions.append((text, target)) or True,
                              copy_text=lambda text: actions.append(text) or True)
    def transcribe(pcm, cfg, *, private):
        assert pcm == SPEECH * 10
        return "Тест диктовки"
    d = Dictation(state, threading.Event(), desktop, transcribe, actions.append)
    state.dictation = d
    yield d, rec, actions
    d.cancel()


def speak(d, rec):
    d.toggle()
    for _ in range(10):
        rec._handle(SPEECH, SILENCE)


def wait(d):
    end = time.monotonic() + 3
    while d.running and time.monotonic() < end:
        time.sleep(0.01)
    assert not d.running


def test_dictation_is_not_a_meeting_and_keeps_system_audio_out(setup, tmp_path):
    d, rec, actions = setup
    speak(d, rec)
    assert d.state.snapshot(False)["dictation"]["phase"] == "listen"
    assert d.state.toolbar_visible()
    assert not rec.start_manual()
    d.toggle()
    wait(d)
    assert actions == [("Тест диктовки", (1, 2))]
    assert not list(tmp_path.iterdir())
    assert "Тест диктовки" not in repr(d.state.snapshot(False))
    d.copy_last()
    assert actions[-1] == "Тест диктовки"
    d.clock = lambda: d.expires + 1
    assert not d.status()["available"]
    rec._handle(SPEECH, SILENCE)
    assert rec.state == "recording"
    rec.stop()


def test_cancel_ignores_late_text_and_blocks_remaining_cloud(setup):
    d, rec, actions = setup
    entered, release = threading.Event(), threading.Event()
    calls = []
    def slow(pcm, cfg, *, private):
        entered.set()
        release.wait(3)
        calls.append(cfg.always_on.privacy_mode)
        return "Отменено"
    d.transcribe = slow
    speak(d, rec)
    d.toggle()
    assert entered.wait(2)
    d.cancel()
    release.set()
    wait(d)
    assert calls == [True] and not actions and not d.last


def test_dictation_never_interrupts_meeting_or_pause(setup):
    d, rec, actions = setup
    assert rec.start_manual()
    d.toggle()
    assert d.phase == "idle" and rec.state == "recording"
    rec.pause()
    d.toggle()
    assert d.phase == "idle" and rec.status()["paused"]
    rec.stop()
    assert len(actions) == 2


def test_manual_only_and_timeout_never_type(setup):
    d, rec, actions = setup
    d.state.cfg.dictation_auto_insert = False
    speak(d, rec)
    d.toggle()
    wait(d)
    assert len(actions) == 1 and "5 минут" in actions[0]
    d.state.cfg.dictation_auto_insert = True
    speak(d, rec)
    d._timeout(d.job)
    wait(d)
    assert len(actions) == 2 and "5 минут" in actions[1]


def test_privacy_sticks_if_switched_off_before_stop(setup):
    d, rec, actions = setup
    d.state.cfg.always_on.privacy_mode = True
    private_calls = []
    d.transcribe = lambda pcm, cfg, private: private_calls.append(private) or "Тест"
    speak(d, rec)
    d.state.cfg.always_on.privacy_mode = False
    d.toggle()
    wait(d)
    assert private_calls == [True]

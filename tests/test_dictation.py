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
                              is_terminal=lambda target: False,
                              insert=lambda text, target, allowed: allowed() and (
                                  actions.append((text, target)) or True),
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
    assert [p.name for p in tmp_path.iterdir()] == ["history"]     # ни звука, ни встречи: только текст в истории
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


def test_general_pause_forbids_dictation(setup):
    d, rec, actions = setup
    rec.pause()
    d.toggle()
    assert d.phase == "idle" and rec.status()["paused"]
    assert len(actions) == 1


def test_dictation_during_meeting_stays_out_of_the_recording(setup):
    import wave
    d, rec, actions = setup
    rec.silence_ask_sec = rec.manual_silence_stop_sec = 0.15        # тише пяти кадров — уже «забыли»
    assert rec.start_manual()
    for _ in range(4):
        rec._handle(SPEECH, SPEECH)
    d.press()
    assert d.status()["in_meeting"]
    for _ in range(10):
        rec._handle(SPEECH, SILENCE)
    assert rec.status()["session"] and not rec.status()["quiet"]
    folder = rec._session.dir
    d.toggle()
    wait(d)
    for _ in range(4):
        rec._handle(SPEECH, SPEECH)
    rec._elapsed += 3                             # короче двух секунд запись отбрасывается
    rec.stop_manual()
    assert ("Тест диктовки", (1, 2)) in actions
    tracks = {}
    for name in ("mic", "sys"):
        with wave.open(str(folder / f"{name}.wav")) as w:
            tracks[name] = w.readframes(w.getnframes())
    n = len(SPEECH)
    assert len(tracks["mic"]) == len(tracks["sys"]) == 18 * n
    assert tracks["mic"] == SPEECH * 4 + bytes(10 * n) + SPEECH * 4


def test_meeting_can_stop_or_pause_during_dictation(setup):
    d, rec, actions = setup
    rec.start_manual()
    d.press()
    for _ in range(10):
        rec._handle(SPEECH, SILENCE)
    rec.stop_manual()
    d.toggle()
    wait(d)
    assert ("Тест диктовки", (1, 2)) in actions
    rec.start_manual()
    rec.pause()
    d.press()                                      # пауза встречи — самое время диктовать
    for _ in range(10):
        rec._handle(SPEECH, SILENCE)
    assert rec.status()["elapsed"] == 0
    d.toggle()
    wait(d)
    assert sum(isinstance(a, tuple) for a in actions) == 2 and rec.status()["paused"]


def test_manual_only_and_timeout_never_type(setup):
    d, rec, actions = setup
    d.state.cfg.dictation_auto_insert = False
    speak(d, rec)
    d.toggle()
    wait(d)
    assert len(actions) == 1 and "История" in actions[0]
    d.state.cfg.dictation_auto_insert = True
    speak(d, rec)
    d._timeout(d.job)
    wait(d)
    assert len(actions) == 2 and "История" in actions[1]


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


@pytest.mark.parametrize("held, listening", [(0.1, True), (0.349, True), (0.351, False), (2, False)])
def test_hold_to_talk_or_tap_to_toggle(setup, held, listening):
    d, rec, actions = setup
    now = [100.0]
    d.clock = lambda: now[0]
    d.press()
    for _ in range(10):
        rec._handle(SPEECH, SILENCE)
    now[0] += held
    d.release()
    assert (d.phase == "listen") is listening
    if listening:
        d.press()                       # второе короткое нажатие заканчивает
        d.release()
    wait(d)
    assert actions == [("Тест диктовки", (1, 2))]


def test_release_after_cancel_does_nothing(setup):
    d, rec, actions = setup
    d.press()
    d.cancel()
    d.clock = lambda: time.monotonic() + 10
    d.release()
    assert d.phase == "idle" and not actions


def test_cancel_works_while_insert_waits_for_keys(setup):
    d, rec, actions = setup
    waiting, go = threading.Event(), threading.Event()

    def insert(text, target, allowed):
        waiting.set()
        go.wait(3)
        return allowed() and (actions.append(text) or True)
    d.desktop.insert = insert
    speak(d, rec)
    d.toggle()
    assert waiting.wait(2)
    d.cancel()                          # не должна ждать конца ввода
    go.set()
    wait(d)
    assert not actions and not d.last


def test_deadline_is_checked_right_before_typing(setup):
    d, rec, actions = setup

    def insert(text, target, allowed):
        d.clock = lambda: d.insert_before + 1
        return allowed() and (actions.append((text, target)) or True)
    d.desktop.insert = insert
    speak(d, rec)
    d.toggle()
    wait(d)
    assert len(actions) == 1 and "История" in actions[0]


def test_failed_speech_can_be_recognized_again_without_typing(setup):
    d, rec, actions = setup
    good = d.transcribe

    def broken(*a, **k):
        raise OSError("секретный ответ")
    d.transcribe = broken
    speak(d, rec)
    d.toggle()
    wait(d)
    assert d.status()["retry"] and "секретный" not in actions[-1]
    d.transcribe = good
    d.retry()
    wait(d)
    assert d.last == "Тест диктовки" and not d.status()["retry"]
    assert all(isinstance(a, str) for a in actions)      # в поле ничего не попало
    d.cancel()
    assert not d.last and d.audio is None


def test_terminal_gets_plain_words(setup):
    d, rec, actions = setup
    d.desktop.is_terminal = lambda target: True
    seen = []
    d.transcribe = lambda pcm, cfg, private: seen.append(
        (cfg.dictation_cleanup, cfg.dictation_format)) or "git status"
    speak(d, rec)
    d.toggle()
    wait(d)
    assert seen == [(False, False)] and d.state.cfg.dictation_cleanup


def test_microphone_level_is_live_and_ignores_the_speakers(setup):
    d, rec, _ = setup
    d.toggle()
    rec._handle(SILENCE, SPEECH)
    assert rec.status()["level_mic"] == 0
    rec._handle(b"\x00\x20" * (len(SPEECH) // 2), SILENCE)
    assert rec.status()["level_mic"] > 0 and rec.status()["level_sys"] == 0


def test_private_speech_stays_private_when_repeated(setup):
    d, rec, actions = setup
    d.state.cfg.always_on.privacy_mode = True
    seen = []

    def broken(pcm, cfg, *, private):
        seen.append((private, cfg.always_on.privacy_mode))
        raise RuntimeError
    d.transcribe = broken
    speak(d, rec)
    d.toggle()
    wait(d)
    d.state.cfg.always_on.privacy_mode = False
    for _ in range(2):                     # и второй повтор тоже
        d.retry()
        wait(d)
    assert seen == [(True, True)] * 3


def test_system_shortcut_never_sends_a_running_dictation(setup):
    d, rec, actions = setup
    d.state.cfg.dictation_hotkey = "ctrl+win"
    d._keep("прошлая фраза")
    d.press()
    d.abort()                              # Ctrl+Win+стрелка вместо диктовки
    assert d.phase == "idle" and d.last == "прошлая фраза"
    d.press()
    for _ in range(10):
        rec._handle(SPEECH, SILENCE)
    d.release()                            # короткое нажатие: слушаем
    d.press()
    d.abort()                              # переключили стол посреди диктовки
    assert d.phase == "listen" and not d.running and not actions
    d.press()
    d.release()
    wait(d)
    assert actions == [("Тест диктовки", (1, 2))]


def test_pausing_the_meeting_keeps_the_running_dictation_private(setup):
    d, rec, actions = setup
    rec.start_manual()
    written = []
    rec._mic.write = written.append
    d.press()
    for _ in range(4):
        rec._handle(SPEECH, SILENCE)
    rec.pause()
    for _ in range(2):
        rec._handle(SPEECH, SILENCE)
    rec.resume()
    for _ in range(4):
        rec._handle(SPEECH, SILENCE)
    d.toggle()
    wait(d)
    assert ("Тест диктовки", (1, 2)) in actions          # ничего из десяти кадров не пропало
    assert written == [bytes(len(SPEECH))] * 8
    rec._handle(SPEECH, SILENCE)
    assert written[-1] == SPEECH


# --- правка выделенного, история ---
class Selected:
    def __init__(self, text):
        self.value = text

    def text(self):
        return self.value


@pytest.fixture
def editing(setup):
    d, rec, actions = setup
    d.state.cfg.groq_api_key = "g"
    d.state.cfg.dictation_edit_hotkey = "ctrl+alt+e"
    now = {"text": "Пришлите цену."}
    d.desktop.selected_text = lambda: Selected(now["text"])
    d.desktop.keeps_lines = lambda target: False
    asked = []
    d.edit = lambda old, command, cfg: asked.append((old, command)) or "Пришлите, пожалуйста, цену."

    def say():
        d.press_edit()
        for _ in range(10):
            rec._handle(SPEECH, SILENCE)
        d.press_edit()
        wait(d)
    return d, actions, now, asked, say


def test_selection_is_replaced_by_the_edited_text(editing):
    d, actions, _, asked, say = editing
    say()
    assert asked == [("Пришлите цену.", "Тест диктовки")]
    assert actions == [("Пришлите, пожалуйста, цену.", (1, 2))]
    assert d.selection is None
    d.toggle()                                       # следующая обычная диктовка — снова диктовка
    assert not d.status()["editing"]
    d.cancel()


@pytest.mark.parametrize("case", ["changed", "lines", "empty", "long", "failed", "hidden"])
def test_doubtful_edit_never_touches_the_field(editing, case):
    d, actions, now, asked, say = editing
    if case == "changed":                            # пока думали, выделили другое
        d.edit = lambda *a: now.update(text="Другое") or "Новый текст"
    elif case == "lines":
        now["text"] = "Первая\nВторая"
    elif case == "empty":
        now["text"] = "  "
    elif case == "hidden":
        now["text"] = None
    elif case == "long":
        now["text"] = "а" * 5000
    else:
        def broken(*a):
            raise ValueError("Пришлите цену.")
        d.edit = broken
    say()
    assert len(actions) == 1 and isinstance(actions[0], str)
    assert bool(d.last) == (case in ("changed", "lines"))
    assert case in ("changed", "lines", "failed") or not asked


def test_edit_needs_cloud_and_respects_privacy(editing):
    d, actions, _, asked, say = editing
    d.state.cfg.always_on.privacy_mode = True
    d.press_edit()
    assert d.phase == "idle" and "приватный" in actions[0] and not asked


def test_history_keeps_text_even_if_the_field_refused_it(setup):
    d, rec, actions = setup

    def say():
        speak(d, rec)
        d.toggle()
        wait(d)
    d.state.cfg.dictation_history = False
    say()
    assert not d.history.items()
    d.state.cfg.dictation_history = True
    say()
    assert [(x["text"], x["inserted"]) for x in d.history.items()] == [("Тест диктовки", True)]
    d.desktop.insert = lambda *a: False
    say()
    assert [x["inserted"] for x in d.history.items()] == [False, True] and "История" in actions[-1]
    d.cancel()                                       # отмена и выход из программы историю не стирают
    assert len(d.history.items()) == 2


def test_selection_is_checked_at_the_very_last_moment(editing):
    d, actions, now, _, say = editing

    def insert(text, target, allowed):
        now["text"] = "Выделили другое, пока отпускали клавиши"
        return allowed() and (actions.append((text, target)) or True)
    d.desktop.insert = insert
    say()
    assert len(actions) == 1 and isinstance(actions[0], str)


def test_cut_selection_is_too_long_even_after_line_breaks_shrink():
    from transcriber import selection
    assert len(selection.clean("а\r\n" * 2000)) > selection.MAX_CHARS
    assert selection.clean("а\r\nб\rв") == "а\nб\nв"


def test_private_dictation_is_not_kept_in_history(setup):
    d, rec, _ = setup
    d.state.cfg.dictation_history = True
    d.state.cfg.always_on.privacy_mode = True
    speak(d, rec)
    d.toggle()
    wait(d)
    assert d.last and not d.history.items()


def test_cancel_while_rereading_the_selection(editing):
    d, actions, now, _, say = editing
    first = d.desktop.selected_text
    calls = []

    def reading():
        calls.append(1)
        if len(calls) == 2:
            d.cancel()
        return first()
    d.desktop.selected_text = reading
    d.desktop.insert = lambda text, target, allowed: allowed() and (actions.append((text, target)) or True)
    say()
    assert not [a for a in actions if isinstance(a, tuple)]

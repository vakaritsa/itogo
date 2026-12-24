from threading import Event
from unittest.mock import Mock

import pytest

from transcriber import dictation_windows as win, hotkeys


@pytest.mark.parametrize("value, name, label", [
    ("win+ctrl", "ctrl+win", "Ctrl+Win"), ("Ctrl+Alt+F9", "ctrl+alt+f9", "Ctrl+Alt+F9"),
    ("f8", "f8", "F8"), ("alt+space", "alt+space", "Alt+Пробел"), ("shift+win+d", "shift+win+d", "Shift+Win+D"),
])
def test_any_reasonable_combination(value, name, label):
    assert (hotkeys.parse(value).name, hotkeys.parse(value).label) == (name, label)


@pytest.mark.parametrize("value", ["", "ctrl", "k", "shift+k", "ctrl+ctrl", "a+b", "ctrl+c", "win+l",
                                   "ctrl+alt+f10", "ctrl+мышь", None, 5])
def test_dangerous_or_broken_combination_is_refused(value):
    with pytest.raises(hotkeys.HotkeyError):
        hotkeys.parse(value)
    assert hotkeys.chosen(value).name == hotkeys.DEFAULT


def play(monkeypatch, frames, combo="ctrl+win"):
    """Прогнать цикл клавиш: каждый кадр — множество нажатых кодов."""
    user32, stop, log, now = Mock(), Event(), [], [frozenset()]
    frames = iter(frames)
    user32.RegisterHotKey.return_value = True
    user32.PeekMessageW.return_value = False
    user32.GetAsyncKeyState.side_effect = lambda vk: 0x8000 if vk in now[0] else 0

    def chosen():
        frame = next(frames, None)
        stop.set() if frame is None else now.__setitem__(0, frame)
        return combo
    monkeypatch.setattr(win, "_api", lambda: (user32, Mock()))
    monkeypatch.setattr(win, "_hide_start_menu", lambda: log.append("no-start"))
    monkeypatch.setattr(stop, "wait", lambda t: None)
    win.run_hotkeys(stop, lambda: log.append("press"), lambda: log.append("release"),
                    Mock(), lambda m: log.append(m), chosen, lambda: log.append("abort"))
    assert all(c.args[1] == 2 for c in user32.RegisterHotKey.call_args_list)    # только отмена
    return log


CTRL, WIN, LEFT, SHIFT = 0x11, 0x5B, 0x25, 0x10


def test_modifiers_only_press_and_release(monkeypatch):
    assert play(monkeypatch, [set(), {CTRL}, {CTRL, WIN}, {CTRL, WIN}, {CTRL}, set()]) == ["press", "no-start", "release"]


def test_system_shortcut_drops_the_dictation(monkeypatch):
    log = play(monkeypatch, [set(), {CTRL, WIN}, {CTRL, WIN, LEFT}, {CTRL, WIN}, {CTRL}, set(), {CTRL, WIN}, set()])
    assert log == ["press", "no-start", "abort", "press", "no-start", "release"]


def test_does_not_start_when_another_key_came_first(monkeypatch):
    assert play(monkeypatch, [set(), {CTRL, SHIFT}, {CTRL, SHIFT, WIN}, {CTRL, WIN}, set()]) == []


def test_quick_arrow_between_polls_is_seen(monkeypatch):
    real = play.__globals__["Mock"]
    log, state = [], {}
    user32, stop = real(), Event()
    frames = iter([{}, {CTRL: 0x8000, WIN: 0x8000}, {CTRL: 0x8000, WIN: 0x8000, LEFT: 1}, {}])
    user32.PeekMessageW.return_value = False
    user32.GetAsyncKeyState.side_effect = lambda vk: state.get("now", {}).get(vk, 0)

    def chosen():
        state["now"] = next(frames, None) or {}
        state["n"] = state.get("n", 0) + 1
        if state["n"] > 4:
            stop.set()
        return "ctrl+win"
    monkeypatch.setattr(win, "_api", lambda: (user32, real()))
    monkeypatch.setattr(win, "_hide_start_menu", lambda: None)
    monkeypatch.setattr(stop, "wait", lambda t: None)
    win.run_hotkeys(stop, lambda: log.append("press"), lambda: log.append("release"), real(), log.append,
                    chosen, lambda: log.append("abort"))
    assert log == ["press", "abort"]


def test_arrow_and_release_between_two_polls(monkeypatch):
    log = play(monkeypatch, [set(), {CTRL, WIN}, {CTRL, LEFT}, set()])
    assert log == ["press", "no-start", "abort"]


def test_two_shortcuts_live_side_by_side(monkeypatch):
    CTRL_WIN, WITH_SHIFT = {CTRL, WIN}, {CTRL, WIN, SHIFT}
    user32, stop, log, now = Mock(), Event(), [], [set()]
    frames = iter([set(), CTRL_WIN, set(), WITH_SHIFT, set()])
    user32.PeekMessageW.return_value = False
    user32.GetAsyncKeyState.side_effect = lambda vk: 0x8000 if vk in now[0] else 0

    def chosen():
        frame = next(frames, None)
        stop.set() if frame is None else now.__setitem__(0, frame)
        return "ctrl+win"
    monkeypatch.setattr(win, "_api", lambda: (user32, Mock()))
    monkeypatch.setattr(win, "_hide_start_menu", lambda: None)
    monkeypatch.setattr(stop, "wait", lambda t: None)
    say = lambda x: lambda: log.append(x)                          # noqa: E731
    win.run_hotkeys(stop, say("press"), say("release"), Mock(), log.append, chosen, say("abort"),
                    ((lambda: "ctrl+shift+win", say("edit"), say("edited"), say("edit-abort")),
                     (lambda: "", say("off"), say("off"), say("off"))))
    assert log == ["press", "release", "edit", "edited"]


def test_same_shortcut_for_two_commands_is_refused():
    from types import SimpleNamespace

    from transcriber.config import Config
    from transcriber.settings import SettingsError, apply
    state = SimpleNamespace(cfg=Config(dictation_hotkey="ctrl+win"), recorder=None, dictation=None)
    save = dict(save_fn=lambda c: None, autostart_fn=lambda: False)
    with pytest.raises(SettingsError):
        apply(state, {"dictation_edit_hotkey": "win+ctrl"}, **save)
    apply(state, {"dictation_edit_hotkey": "ctrl+shift+win"}, **save)
    assert state.cfg.dictation_edit_hotkey == "ctrl+shift+win"
    apply(state, {"dictation_edit_hotkey": ""}, **save)
    assert state.cfg.dictation_edit_hotkey == ""

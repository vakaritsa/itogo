import ctypes
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from transcriber import dictation_windows as win


@pytest.fixture
def api(monkeypatch):
    user32 = Mock()
    kernel32 = Mock()
    monkeypatch.setattr(win, "_api", lambda: (user32, kernel32))
    return user32, kernel32


@pytest.fixture
def focused_window(api):
    user32, _ = api
    user32.GetForegroundWindow.return_value = 100
    user32.GetWindowThreadProcessId.return_value = 7

    def gui_info(thread_id, pointer):
        assert thread_id == 7
        info = ctypes.cast(pointer, ctypes.POINTER(win._GUITHREADINFO)).contents
        assert info.cbSize == ctypes.sizeof(win._GUITHREADINFO)
        info.hwndActive = 100
        info.hwndFocus = 101
        return True

    user32.GetGUIThreadInfo.side_effect = gui_info
    user32.GetAsyncKeyState.return_value = 0
    return user32


def test_hotkeys_dispatch_and_unregister(api):
    user32, _ = api
    stop = Event()
    pressed = []
    events = iter((1, 999, 2))
    user32.RegisterHotKey.return_value = True
    user32.GetAsyncKeyState.side_effect = [0x8000, 0]      # держат, потом отпустили

    def peek(pointer, hwnd, first, last, flags):
        assert (hwnd, first, last, flags) == (-1, 0x0312, 0x0312, 1)
        key_id = next(events, None)
        if key_id is None:
            stop.set()
            return False
        message = ctypes.cast(pointer, ctypes.POINTER(win._MSG)).contents
        message.message = 0x0312
        message.wParam = key_id
        return True

    def cancel():
        pressed.append("cancel")
        stop.set()

    user32.PeekMessageW.side_effect = peek
    on_error = Mock()
    win.run_hotkeys(stop, lambda: pressed.append("press"), lambda: pressed.append("release"), cancel, on_error)

    assert pressed == ["press", "release", "cancel"]
    assert user32.RegisterHotKey.call_args_list == [
        call(None, 2, 0x4003, 0x79), call(None, 1, 0x4003, 0x78),
    ]
    assert user32.UnregisterHotKey.call_args_list == [call(None, 2), call(None, 1)]
    on_error.assert_not_called()


def test_busy_key_is_reported_and_another_can_be_chosen(api, monkeypatch):
    user32, _ = api
    user32.RegisterHotKey.side_effect = [True, False, True]
    stop, names = Event(), iter(["ctrl+alt+f9", "f8"])

    def chosen():
        name = next(names, None)
        if name is None:
            stop.set()
        return name or "f8"
    user32.PeekMessageW.return_value = False
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 1409, raising=False)
    on_error = Mock()

    win.run_hotkeys(stop, Mock(), Mock(), Mock(), on_error, chosen)

    on_error.assert_called_once()
    assert "Ctrl+Alt+F9" in on_error.call_args.args[0]
    assert "1409" in on_error.call_args.args[0]
    assert user32.RegisterHotKey.call_args == call(None, 1, 0x4000, 0x77)
    assert user32.UnregisterHotKey.call_args_list == [call(None, 2), call(None, 1)]


def test_foreground_reports_window_and_focused_control(focused_window):
    assert win.foreground() == (100, 101)
    focused_window.GetWindowThreadProcessId.assert_called_once_with(100, None)
    focused_window.GetForegroundWindow.side_effect = [100, 200]
    assert win.foreground() is None


def test_unicode_insert_uses_win32_input_layout_and_avoids_control_codes(focused_window):
    user32 = focused_window
    user32.GetAsyncKeyState.return_value = 1  # Low bit alone does not mean "held".

    def send(count, inputs, size):
        assert size == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
        units = [0x0416, 0x20, 0xD83D, 0xDE80, 0x20, 0x58, 0x20, 0x59]
        assert count == len(units) * 2
        for index, unit in enumerate(units):
            down, up = inputs[2 * index:2 * index + 2]
            assert (down.type, down.ki.wVk, down.ki.wScan, down.ki.dwFlags) == (1, 0, unit, 4)
            assert (up.type, up.ki.wVk, up.ki.wScan, up.ki.dwFlags) == (1, 0, unit, 6)
        return count

    user32.SendInput.side_effect = send
    assert win.insert("Ж 🚀\r\nX\t\x1bY", (100, 101))
    user32.SendInput.assert_called_once()
    user32.OpenClipboard.assert_not_called()


def test_insert_is_skipped_when_a_different_control_is_focused(focused_window):
    assert not win.insert("Текст", (100, 999))
    focused_window.SendInput.assert_not_called()


@pytest.mark.parametrize("focus_changes", [False, True])
def test_insert_waits_for_modifiers_and_rechecks_focus(focused_window, monkeypatch, focus_changes):
    user32 = focused_window
    held = True
    clock = Mock()

    def key_state(key):
        assert key in (0x10, 0x11, 0x12, 0x5B, 0x5C)
        return 0x8000 if key == 0x11 and held else 0

    def release(_duration):
        nonlocal held
        user32.SendInput.assert_not_called()
        held = False
        if focus_changes:
            user32.GetForegroundWindow.return_value = 200

    clock.monotonic.return_value = 0.0
    clock.sleep.side_effect = release
    monkeypatch.setattr(win, "time", clock)
    user32.GetAsyncKeyState.side_effect = key_state
    user32.SendInput.side_effect = lambda count, _inputs, _size: count

    assert win.insert("Текст", (100, 101)) == (not focus_changes)
    clock.sleep.assert_called_once()
    assert user32.SendInput.call_count == (0 if focus_changes else 1)


def test_insert_times_out_if_modifier_is_held(focused_window, monkeypatch):
    monkeypatch.setattr(win, "time", SimpleNamespace(monotonic=Mock(side_effect=[0.0, 1.0])))
    focused_window.GetAsyncKeyState.return_value = 0x8000

    assert not win.insert("Текст", (100, 101))
    focused_window.SendInput.assert_not_called()


def test_partial_insert_is_reported_without_repeating_the_input(focused_window):
    focused_window.SendInput.return_value = 1

    assert not win.insert("Я", (100, 101))
    focused_window.SendInput.assert_called_once()
    focused_window.OpenClipboard.assert_not_called()


@pytest.mark.parametrize("clipboard_accepts", [True, False])
def test_copy_text_transfers_unicode_handle_only_on_success(api, clipboard_accepts):
    user32, kernel32 = api
    text = "ручная копия 🚀\nстрока"
    expected = (text + "\x00").encode("utf-16-le")
    storage = ctypes.create_string_buffer(len(expected))
    kernel32.GlobalAlloc.return_value = 33
    kernel32.GlobalLock.return_value = ctypes.addressof(storage)
    user32.CreateWindowExW.return_value = 44
    user32.OpenClipboard.return_value = True
    user32.EmptyClipboard.return_value = True
    user32.SetClipboardData.return_value = 33 if clipboard_accepts else None

    assert win.copy_text(text) is clipboard_accepts
    assert storage.raw == expected
    kernel32.GlobalAlloc.assert_called_once_with(2, len(expected))
    kernel32.GlobalUnlock.assert_called_once_with(33)
    assert user32.CreateWindowExW.call_args.args[8] == -3
    user32.OpenClipboard.assert_called_once_with(44)
    user32.SetClipboardData.assert_called_once_with(13, 33)
    user32.CloseClipboard.assert_called_once_with()
    user32.DestroyWindow.assert_called_once_with(44)
    if clipboard_accepts:
        kernel32.GlobalFree.assert_not_called()
    else:
        kernel32.GlobalFree.assert_called_once_with(33)


def test_busy_clipboard_releases_resources_without_emptying_it(api):
    user32, kernel32 = api
    storage = ctypes.create_string_buffer(12)
    kernel32.GlobalAlloc.return_value = 33
    kernel32.GlobalLock.return_value = ctypes.addressof(storage)
    user32.CreateWindowExW.return_value = 44
    user32.OpenClipboard.return_value = False

    assert not win.copy_text("Текст")
    user32.EmptyClipboard.assert_not_called()
    user32.CloseClipboard.assert_not_called()
    user32.DestroyWindow.assert_called_once_with(44)
    kernel32.GlobalFree.assert_called_once_with(33)


@pytest.mark.parametrize("app, enters, shifts", [
    ("notepad.exe", 2, 0), ("telegram.exe", 2, 2), ("chrome.exe", 0, 0), ("mail in chrome.exe", 2, 2), ("", 0, 0),
])
def test_line_breaks_only_where_enter_is_harmless(focused_window, monkeypatch, app, enters, shifts):
    monkeypatch.setattr(win, "_app", lambda target: app.removeprefix("mail in "))
    monkeypatch.setattr("transcriber.webfield.multiline", lambda: app.startswith("mail in "))
    keys = []

    def send(count, inputs, _size):
        keys.extend((i.ki.wVk, i.ki.wScan, i.ki.dwFlags) for i in inputs[:count])
        return count
    focused_window.SendInput.side_effect = send
    assert win.insert("А\n\nБ", (100, 101))
    assert sum(k == (0x0D, 0, 0) for k in keys) == enters
    assert sum(k == (0x10, 0, 0) for k in keys) == shifts
    assert sum(k == (0x10, 0, 2) for k in keys) == shifts          # Shift всегда отпущен
    typed = "".join(chr(k[1]) for k in keys if k[2] == 4)
    assert typed == ("АБ" if enters else "А Б")


def test_cancelled_dictation_is_not_typed(focused_window):
    assert not win.insert("Текст", (100, 101), lambda: False)
    focused_window.SendInput.assert_not_called()


def test_terminal_is_recognized_by_program(monkeypatch):
    monkeypatch.setattr(win, "_app", lambda target: "windowsterminal.exe")
    assert win.is_terminal((1, 2))
    monkeypatch.setattr(win, "_app", lambda target: "notepad.exe")
    assert not win.is_terminal((1, 2))


def test_no_enter_in_dialog_windows(focused_window, monkeypatch):
    monkeypatch.setattr(win, "_app", lambda target: "notepad.exe")

    def class_name(hwnd, buffer, size):
        buffer.value = "#32770"
        return 6
    focused_window.GetClassNameW.side_effect = class_name
    focused_window.SendInput.side_effect = lambda count, inputs, size: (
        count if all(i.ki.wVk != 0x0D for i in inputs[:count]) else pytest.fail("Enter"))
    assert win.insert("calc.exe\nДальше", (100, 101))


def test_focus_is_rechecked_after_the_last_question(focused_window):
    def allowed():
        focused_window.GetForegroundWindow.return_value = 200      # пока спрашивали, окно сменилось
        return True
    assert not win.insert("Текст", (100, 101), allowed)
    focused_window.SendInput.assert_not_called()

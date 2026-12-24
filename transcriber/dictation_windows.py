"""Глобальные клавиши диктовки и работа с исходным фокусом Windows."""
from __future__ import annotations

import ctypes
import sys
import time
from collections.abc import Callable
from pathlib import PureWindowsPath
from functools import cache
from threading import Event

from . import hotkeys
from .dictation_text import layout

_BOOL = ctypes.c_int32
_DWORD = ctypes.c_uint32
_LONG = ctypes.c_int32
_WORD = ctypes.c_uint16
_HANDLE = ctypes.c_void_p
_UINT_PTR = ctypes.c_size_t
_LONG_PTR = ctypes.c_ssize_t

_MOD_CONTROL = 0x0002
_MOD_ALT = 0x0001
_MOD_NOREPEAT = 0x4000
_VK_F10 = 0x79
_WM_HOTKEY = 0x0312
_PM_REMOVE = 0x0001
_THREAD_MESSAGES = -1

_VK_SHIFT = 0x10
_VK_CONTROL = 0x11
_VK_ALT = 0x12
_VK_LWIN = 0x5B
_VK_RWIN = 0x5C
_MODIFIERS = (_VK_SHIFT, _VK_CONTROL, _VK_ALT, _VK_LWIN, _VK_RWIN)
_MODIFIERS_TIMEOUT = 0.6

_INPUT_KEYBOARD = 1
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_UNICODE = 0x0004
_CONTROL_CHARS = dict.fromkeys((*range(0x20), *range(0x7F, 0xA0)))
_CONTROL_CHARS.update(str.maketrans(dict.fromkeys("\t\n\v\f\r\x85\u2028\u2029", " ")))

_VK_RETURN = 0x0D
_VK_NONE = 0xE8                  # код, который не занят ни одной клавишей
# всё, кроме мыши, модификаторов, служебных и пустых кодов
_ORDINARY_KEYS = tuple(vk for vk in range(0x08, 0xE0)
                       if vk not in (*range(0x10, 0x13), 0x14, 0x5B, 0x5C, *range(0xA0, 0xA6), 0x90, 0x91))
_PROCESS_QUERY_LIMITED = 0x1000

# Где перенос строки точно не отправит сообщение и не выполнит команду:
# (Shift вместе с Enter, можно ли вводить нумерованный список). Word и Outlook
# нумеруют строки сами, и номера задвоились бы.
_NEWLINE = {
    "notepad.exe": (False, True), "wordpad.exe": (False, True),
    "obsidian.exe": (True, False), "winword.exe": (False, False), "outlook.exe": (False, False),
    "telegram.exe": (True, True), "whatsapp.exe": (True, True), "whatsapp.root.exe": (True, True),
    "slack.exe": (True, False), "ms-teams.exe": (True, False), "discord.exe": (True, True),
}
# Здесь спрашиваем у самого поля, многострочное ли оно, см. webfield.py
_BROWSERS = {"chrome.exe", "msedge.exe", "browser.exe", "brave.exe", "opera.exe", "vivaldi.exe"}
_TERMINALS = {"windowsterminal.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe",
              "openconsole.exe", "putty.exe", "kitty.exe", "mintty.exe", "wezterm-gui.exe",
              "alacritty.exe"}

_CF_UNICODETEXT = 13
_GMEM_MOVEABLE = 0x0002
_HWND_MESSAGE = -3


class _POINT(ctypes.Structure):
    _fields_ = [("x", _LONG), ("y", _LONG)]


class _RECT(ctypes.Structure):
    _fields_ = [("left", _LONG), ("top", _LONG), ("right", _LONG), ("bottom", _LONG)]


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", _HANDLE), ("message", _DWORD), ("wParam", _UINT_PTR),
        ("lParam", _LONG_PTR), ("time", _DWORD), ("pt", _POINT), ("lPrivate", _DWORD),
    ]


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", _DWORD), ("flags", _DWORD), ("hwndActive", _HANDLE),
        ("hwndFocus", _HANDLE), ("hwndCapture", _HANDLE), ("hwndMenuOwner", _HANDLE),
        ("hwndMoveSize", _HANDLE), ("hwndCaret", _HANDLE), ("rcCaret", _RECT),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", _LONG), ("dy", _LONG), ("mouseData", _DWORD), ("dwFlags", _DWORD),
        ("time", _DWORD), ("dwExtraInfo", _UINT_PTR),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", _WORD), ("wScan", _WORD), ("dwFlags", _DWORD),
        ("time", _DWORD), ("dwExtraInfo", _UINT_PTR),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", _DWORD), ("wParamL", _WORD), ("wParamH", _WORD)]


class _INPUT_DATA(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("data",)
    _fields_ = [("type", _DWORD), ("data", _INPUT_DATA)]


def _bind(dll, name, result, *arguments):
    function = getattr(dll, name)
    function.restype = result
    function.argtypes = arguments


@cache
def _api():
    if sys.platform != "win32":
        return None

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _bind(user32, "RegisterHotKey", _BOOL, _HANDLE, ctypes.c_int, _DWORD, _DWORD)
    _bind(user32, "UnregisterHotKey", _BOOL, _HANDLE, ctypes.c_int)
    _bind(user32, "PeekMessageW", _BOOL, ctypes.POINTER(_MSG), _HANDLE, _DWORD, _DWORD, _DWORD)
    _bind(user32, "GetForegroundWindow", _HANDLE)
    _bind(user32, "GetClassNameW", ctypes.c_int, _HANDLE, ctypes.c_wchar_p, ctypes.c_int)
    _bind(user32, "GetWindowThreadProcessId", _DWORD, _HANDLE, ctypes.POINTER(_DWORD))
    _bind(user32, "GetGUIThreadInfo", _BOOL, _DWORD, ctypes.POINTER(_GUITHREADINFO))
    _bind(user32, "GetAsyncKeyState", ctypes.c_int16, ctypes.c_int)
    _bind(user32, "SendInput", _DWORD, _DWORD, ctypes.POINTER(_INPUT), ctypes.c_int)
    _bind(user32, "CreateWindowExW", _HANDLE, _DWORD, ctypes.c_wchar_p, ctypes.c_wchar_p,
          _DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
          _HANDLE, _HANDLE, _HANDLE, ctypes.c_void_p)
    _bind(user32, "DestroyWindow", _BOOL, _HANDLE)
    _bind(user32, "OpenClipboard", _BOOL, _HANDLE)
    _bind(user32, "CloseClipboard", _BOOL)
    _bind(user32, "EmptyClipboard", _BOOL)
    _bind(user32, "SetClipboardData", _HANDLE, _DWORD, _HANDLE)
    _bind(kernel32, "OpenProcess", _HANDLE, _DWORD, _BOOL, _DWORD)
    _bind(kernel32, "CloseHandle", _BOOL, _HANDLE)
    _bind(kernel32, "QueryFullProcessImageNameW", _BOOL, _HANDLE, _DWORD, ctypes.c_wchar_p,
          ctypes.POINTER(_DWORD))
    _bind(kernel32, "GetModuleHandleW", _HANDLE, ctypes.c_wchar_p)
    _bind(kernel32, "GlobalAlloc", _HANDLE, _DWORD, ctypes.c_size_t)
    _bind(kernel32, "GlobalFree", _HANDLE, _HANDLE)
    _bind(kernel32, "GlobalLock", ctypes.c_void_p, _HANDLE)
    _bind(kernel32, "GlobalUnlock", _BOOL, _HANDLE)
    return user32, kernel32


class _Shortcut:
    """Одно сочетание: нажали, держат, отпустили.

    Обычное сочетание приходит от RegisterHotKey. Сочетание из одних
    модификаторов (Ctrl+Win) Windows так не отдаёт, поэтому смотрим состояние
    клавиш. Перехватчика клавиатуры нет, нажатия не запоминаются.
    """

    def __init__(self, user32, key_id, chosen, press, release, abort, on_error):
        self.user32, self.key_id, self.chosen, self.on_error = user32, key_id, chosen, on_error
        self.press, self.release, self.abort = press, release, abort
        self.name, self.combo, self.registered = None, None, False
        self.held = False
        self.armed = False               # после чужого сочетания ждём, пока отпустят всё

    def run(self, action) -> None:
        try:
            action()
        except Exception as error:
            self.on_error(f"Ошибка обработки {self.combo.label}: {type(error).__name__}")

    def down(self, vk) -> bool:
        return bool(self.user32.GetAsyncKeyState(vk) & 0x8000)

    def together(self) -> bool:
        return all(any(map(self.down, codes)) == (name in self.combo.modifiers)
                   for name, (_, codes, _) in hotkeys.MODIFIERS.items())

    def extra_modifier(self) -> bool:
        return any(any(map(self.down, codes)) for name, (_, codes, _) in hotkeys.MODIFIERS.items()
                   if name not in self.combo.modifiers)

    def other_key(self) -> bool:
        # младший бит — «нажимали с прошлого опроса»: так видна и короткая стрелка
        return any([self.user32.GetAsyncKeyState(vk) & 0x8001 for vk in _ORDINARY_KEYS])

    def forget(self) -> None:
        if self.registered:
            self.user32.UnregisterHotKey(None, self.key_id)
            self.registered = False

    def choose(self) -> None:
        name = self.chosen()
        if name == self.name or self.held:
            return
        self.forget()
        self.name, self.armed = name, False
        self.combo = hotkeys.chosen(name) if name else None
        if self.combo is not None and self.combo.key is not None:
            self.registered = _register(self.user32, self.key_id, self.combo.flags, self.combo.key,
                                        self.combo.label, self.on_error, " Выберите другую в настройках Itogo.")

    def hotkey(self) -> None:
        """Пришло WM_HOTKEY."""
        if self.combo is not None and self.combo.key is not None:
            self.held = True
            self.run(self.press)

    def poll(self) -> None:
        self.choose()
        if self.combo is None:
            return
        if self.combo.key is not None:
            if self.held and not self.down(self.combo.key):
                self.held = False
                self.run(self.release)
            return
        together = self.together()
        if self.held:
            if together and self.other_key():
                self.held = self.armed = False
                self.run(self.abort)
            elif not together:
                self.held = self.armed = False
                # добавили ещё клавишу — это уже чужое сочетание
                self.run(self.abort if self.extra_modifier() or self.other_key() else self.release)
        elif not any(self.down(vk) for vk in _MODIFIERS):
            self.armed = True
            self.other_key()             # забыть то, что печатали раньше
        elif self.extra_modifier():
            self.armed = False
        elif self.armed and together and not self.other_key():
            self.held = True
            self.run(self.press)
            if "win" in self.combo.modifiers:
                _hide_start_menu()


def _hide_start_menu() -> None:
    """Пустая клавиша, пока держат Win: иначе после отпускания откроется «Пуск»."""
    user32, _ = _api()
    events = (_INPUT * 2)(_key(_VK_NONE), _key(_VK_NONE, up=True))
    user32.SendInput(2, events, ctypes.sizeof(_INPUT))


def _register(user32, key_id, modifiers, key, label, on_error, advice="") -> bool:
    if user32.RegisterHotKey(None, key_id, modifiers | _MOD_NOREPEAT, key):
        return True
    on_error(f"Клавиша {label} занята другой программой (код Windows {ctypes.get_last_error()}).{advice}")
    return False


def run_hotkeys(
    stop: Event,
    press: Callable[[], None],
    release: Callable[[], None],
    cancel: Callable[[], None],
    on_error: Callable[[str], None],
    chosen: Callable[[], str] = lambda: hotkeys.DEFAULT,
    abort: Callable[[], None] = lambda: None,
    more: tuple = (),
) -> None:
    """Клавиши диктовки в выделенном потоке до остановки.

    more — дополнительные сочетания: (chosen, press, release, abort). Пустое
    имя из chosen выключает сочетание.
    """
    if stop.is_set():
        return
    api = _api()
    if api is None:
        on_error("Горячие клавиши диктовки доступны в Windows.")
        return
    user32, _ = api
    shortcuts = {1: _Shortcut(user32, 1, chosen, press, release, abort, on_error)}
    for key_id, (name, *actions) in enumerate(more, 3):
        shortcuts[key_id] = _Shortcut(user32, key_id, name, *actions, on_error)
    message = _MSG()
    cancelling = _register(user32, 2, _MOD_CONTROL | _MOD_ALT, _VK_F10, "Ctrl+Alt+F10", on_error)
    try:
        while not stop.is_set():
            for shortcut in shortcuts.values():
                shortcut.poll()
            if not user32.PeekMessageW(
                ctypes.byref(message), _THREAD_MESSAGES, _WM_HOTKEY, _WM_HOTKEY, _PM_REMOVE,
            ):
                stop.wait(0.02)
                continue
            if message.message != _WM_HOTKEY or stop.is_set():
                continue
            if message.wParam == 2:
                try:
                    cancel()
                except Exception as error:
                    on_error(f"Ошибка обработки Ctrl+Alt+F10: {type(error).__name__}")
            elif message.wParam in shortcuts:
                shortcuts[message.wParam].hotkey()
    finally:
        if cancelling:
            user32.UnregisterHotKey(None, 2)
        for shortcut in shortcuts.values():
            shortcut.forget()


def foreground() -> tuple[int, int] | None:
    """Возвращает дескрипторы активного окна и элемента с фокусом."""
    api = _api()
    if api is None:
        return None
    user32, _ = api
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    thread_id = user32.GetWindowThreadProcessId(hwnd, None)
    if not thread_id:
        return None
    info = _GUITHREADINFO(cbSize=ctypes.sizeof(_GUITHREADINFO))
    if not user32.GetGUIThreadInfo(thread_id, ctypes.byref(info)):
        return None
    if info.hwndActive != hwnd or not info.hwndFocus or user32.GetForegroundWindow() != hwnd:
        return None
    return hwnd, info.hwndFocus


def _app(target: tuple[int, int] | None) -> str:
    """Имя программы, которой принадлежит окно. Никуда не отправляется."""
    api = _api()
    if api is None or target is None:
        return ""
    user32, kernel32 = api
    pid = _DWORD()
    user32.GetWindowThreadProcessId(target[0], ctypes.byref(pid))
    process = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED, False, pid.value) if pid.value else None
    if not process:
        return ""
    try:
        path = ctypes.create_unicode_buffer(1024)
        if not kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(_DWORD(1024))):
            return ""
        return PureWindowsPath(path.value).name.lower()
    finally:
        kernel32.CloseHandle(process)


def is_terminal(target: tuple[int, int] | None) -> bool:
    return _app(target) in _TERMINALS


def _is_dialog(target: tuple[int, int]) -> bool:
    """В диалоге Enter нажимает кнопку, а не переносит строку."""
    name = ctypes.create_unicode_buffer(64)
    _api()[0].GetClassNameW(target[0], name, 64)
    return name.value == "#32770"


def _key(vk: int, up: bool = False) -> _INPUT:
    return _INPUT(type=_INPUT_KEYBOARD, ki=_KEYBDINPUT(wVk=vk, dwFlags=_KEYEVENTF_KEYUP if up else 0))


def keeps_lines(target: tuple[int, int] | None) -> bool:
    """Можно ли вернуть в это поле текст с переносами строк, ничего не потеряв."""
    return _NEWLINE.get(_app(target), (None, False))[1] and not _is_dialog(target)


def _newline(target: tuple[int, int]) -> tuple[bool | None, bool]:
    """Как переносить строку в этом окне: (Shift с Enter или None — никак, можно ли списки)."""
    if _is_dialog(target):
        return None, False
    app = _app(target)
    if app in _BROWSERS:
        from .webfield import multiline

        return (True, False) if multiline() else (None, False)
    return _NEWLINE.get(app, (None, False))


def field(target: tuple[int, int] | None):
    """Запомнить поле веб-страницы. В обычных программах поле уже различает target."""
    if target is None or _app(target) not in _BROWSERS:
        return None
    from .webfield import Field

    return Field()


def selected_text():
    from .selection import Reader

    return Reader()


def insert(text: str, target: tuple[int, int] | None,
           allowed: Callable[[], bool] = lambda: True) -> bool:
    """Вводит текст в исходный элемент с фокусом. allowed — последняя проверка перед вводом."""
    api = _api()
    if api is None or target is None or foreground() != target:
        return False
    user32, _ = api
    try:
        shift, lists = _newline(target) if "\n" in text else (None, False)
        if "\n" in text:
            text = layout(text.replace("\r\n", "\n"), lines=shift is not None, lists=lists)
        lines = [line.translate(_CONTROL_CHARS).encode("utf-16-le") for line in text.split("\n")]
    except UnicodeEncodeError:
        return False
    if not any(lines):
        return False

    events = []
    for number, encoded in enumerate(lines):
        if number:
            enter = [_key(_VK_RETURN), _key(_VK_RETURN, up=True)]
            events += [_key(_VK_SHIFT), *enter, _key(_VK_SHIFT, up=True)] if shift else enter
        # UTF-16 code units retain both halves of a supplementary character.
        for unit in (_WORD * (len(encoded) // 2)).from_buffer_copy(encoded):
            for flags in (_KEYEVENTF_UNICODE, _KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP):
                events.append(_INPUT(type=_INPUT_KEYBOARD,
                                     ki=_KEYBDINPUT(wScan=unit, dwFlags=flags)))
    inputs = (_INPUT * len(events))(*events)

    deadline = time.monotonic() + _MODIFIERS_TIMEOUT
    while any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in _MODIFIERS):
        if time.monotonic() >= deadline or foreground() != target:
            return False
        time.sleep(0.01)
    if shift is not None and len(lines) > 1 and _app(target) in _BROWSERS and _newline(target)[0] is None:
        return False                     # пока ждали, на странице сменилось поле
    if not allowed() or foreground() != target:
        return False
    return user32.SendInput(len(inputs), inputs, ctypes.sizeof(_INPUT)) == len(inputs)


def copy_text(text: str) -> bool:
    """Копирует текст в буфер обмена по отдельной команде пользователя."""
    api = _api()
    if api is None or "\x00" in text:
        return False
    user32, kernel32 = api
    try:
        data = (text + "\x00").encode("utf-16-le")
    except UnicodeEncodeError:
        return False

    memory = kernel32.GlobalAlloc(_GMEM_MOVEABLE, len(data))
    if not memory:
        return False
    try:
        pointer = kernel32.GlobalLock(memory)
        if not pointer:
            return False
        try:
            ctypes.memmove(pointer, data, len(data))
        finally:
            kernel32.GlobalUnlock(memory)

        # A message-only window can own the clipboard without taking focus.
        owner = user32.CreateWindowExW(
            0, "STATIC", None, 0, 0, 0, 0, 0, _HWND_MESSAGE, None,
            kernel32.GetModuleHandleW(None), None,
        )
        if not owner:
            return False
        try:
            if not user32.OpenClipboard(owner):
                return False
            try:
                if not user32.EmptyClipboard() or not user32.SetClipboardData(_CF_UNICODETEXT, memory):
                    return False
                memory = None  # The system owns the handle after a successful transfer.
                return True
            finally:
                user32.CloseClipboard()
        finally:
            user32.DestroyWindow(owner)
    finally:
        if memory:
            kernel32.GlobalFree(memory)

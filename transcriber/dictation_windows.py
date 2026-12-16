"""Глобальные клавиши диктовки и работа с исходным фокусом Windows."""
from __future__ import annotations

import ctypes
import sys
import time
from collections.abc import Callable
from functools import cache
from threading import Event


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
_VK_F9 = 0x78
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
    _bind(kernel32, "GetModuleHandleW", _HANDLE, ctypes.c_wchar_p)
    _bind(kernel32, "GlobalAlloc", _HANDLE, _DWORD, ctypes.c_size_t)
    _bind(kernel32, "GlobalFree", _HANDLE, _HANDLE)
    _bind(kernel32, "GlobalLock", ctypes.c_void_p, _HANDLE)
    _bind(kernel32, "GlobalUnlock", _BOOL, _HANDLE)
    return user32, kernel32


def run_hotkeys(
    stop: Event,
    toggle: Callable[[], None],
    cancel: Callable[[], None],
    on_error: Callable[[str], None],
) -> None:
    """Регистрирует клавиши для выделенного потока до остановки."""
    if stop.is_set():
        return
    api = _api()
    if api is None:
        on_error("Горячие клавиши диктовки доступны в Windows.")
        return

    user32, _ = api
    hotkeys = {
        1: (_VK_F9, "Ctrl+Alt+F9", toggle),
        2: (_VK_F10, "Ctrl+Alt+F10", cancel),
    }
    modifiers = _MOD_CONTROL | _MOD_ALT | _MOD_NOREPEAT
    registered = []
    try:
        for key_id, (key, label, _) in hotkeys.items():
            if not user32.RegisterHotKey(None, key_id, modifiers, key):
                error = ctypes.get_last_error()
                on_error(f"Не удалось зарегистрировать {label} (код Windows {error}).")
                return
            registered.append(key_id)

        message = _MSG()
        while not stop.is_set():
            if not user32.PeekMessageW(
                ctypes.byref(message), _THREAD_MESSAGES, _WM_HOTKEY, _WM_HOTKEY, _PM_REMOVE,
            ):
                stop.wait(0.025)
                continue
            if message.message == _WM_HOTKEY and message.wParam in hotkeys and not stop.is_set():
                _, label, action = hotkeys[message.wParam]
                try:
                    action()
                except Exception as error:
                    on_error(f"Ошибка обработки {label}: {error}")
    finally:
        for key_id in reversed(registered):
            user32.UnregisterHotKey(None, key_id)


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


def insert(text: str, target: tuple[int, int] | None) -> bool:
    """Вставляет текст в исходный элемент с фокусом через Unicode-ввод."""
    api = _api()
    if api is None or target is None or foreground() != target:
        return False
    user32, _ = api
    try:
        encoded = text.replace("\r\n", "\n").translate(_CONTROL_CHARS).encode("utf-16-le")
    except UnicodeEncodeError:
        return False
    if not encoded:
        return False

    # UTF-16 code units retain both halves of a supplementary character.
    units = (_WORD * (len(encoded) // 2)).from_buffer_copy(encoded)
    inputs = (_INPUT * (len(units) * 2))()
    for index, unit in enumerate(units):
        inputs[index * 2] = _INPUT(
            type=_INPUT_KEYBOARD, ki=_KEYBDINPUT(wScan=unit, dwFlags=_KEYEVENTF_UNICODE),
        )
        inputs[index * 2 + 1] = _INPUT(
            type=_INPUT_KEYBOARD,
            ki=_KEYBDINPUT(wScan=unit, dwFlags=_KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP),
        )

    deadline = time.monotonic() + _MODIFIERS_TIMEOUT
    while any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in _MODIFIERS):
        if time.monotonic() >= deadline or foreground() != target:
            return False
        time.sleep(0.01)
    if foreground() != target:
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

"""Окно панельки: стекло, сглаженные края, превращение в знак и обратно.

Окно прозрачно попиксельно, форму рисует и анимирует сама страница — поэтому
края гладкие. Развёрнутая панелька лежит на акриле Windows (размытый фон за ней);
акрил заполняет окно целиком, поэтому на время движения и в виде знака он
выключен. Регион окна — только маска для мыши: клики мимо знака идут дальше.
"""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

from .glass import ACRYLIC, BACKDROP_TYPE, _Margins, supported

DOT = 36                  # логических пикселей, как в toolbar.html
DURATION = 0.32           # чуть дольше движения на странице
NONE, CORNERS, BORDER, NO_COLOR = 1, 33, 34, 0xFFFFFFFE

user32 = ctypes.WinDLL("user32")
gdi32 = ctypes.WinDLL("gdi32")
dwmapi = ctypes.WinDLL("dwmapi")
user32.SetWindowRgn.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.BOOL]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetDpiForWindow.argtypes = [wintypes.HWND]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
gdi32.CreateRectRgn.restype = ctypes.c_void_p


class _BlurBehind(ctypes.Structure):
    _fields_ = [("flags", wintypes.DWORD), ("enable", wintypes.BOOL),
                ("region", ctypes.c_void_p), ("maximized", wintypes.BOOL)]


def visible_box(full: bool, w: int, h: int, scale: float) -> tuple[int, int, int, int]:
    """Видимая часть окна: целиком или знак в правом нижнем углу."""
    if full:
        return 0, 0, w, h
    dot = round(DOT * scale)
    return w - dot, h - dot, w, h


class ToolbarWindow:
    def __init__(self, window):
        self.window = window
        self.hwnd = window.native.Handle.ToInt64()
        self.full = False
        window.native.Invoke(self._action(self._make_clear))

    @staticmethod
    def _action(fn):
        from System import Action

        return Action(fn)

    def _make_clear(self) -> None:
        from System.Drawing import Color

        self.window.native.BackColor = Color.Black          # чёрный = прозрачный
        hwnd = wintypes.HWND(self.hwnd)
        # пустая область размытия включает попиксельную прозрачность
        blur = _BlurBehind(3, True, gdi32.CreateRectRgn(0, 0, -1, -1), False)
        dwmapi.DwmEnableBlurBehindWindow(hwnd, ctypes.byref(blur))
        dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(_Margins(-1, -1, -1, -1)))
        # не показывать на панели задач и в Alt+Tab: оттуда панельку закрывали,
        # а с ней завершалась вся программа
        style = user32.GetWindowLongW(hwnd, -20)
        user32.SetWindowLongW(hwnd, -20, (style | 0x80) & ~0x40000)

    def _attr(self, attr: int, value: int) -> None:
        v = wintypes.DWORD(value)
        dwmapi.DwmSetWindowAttribute(wintypes.HWND(self.hwnd), attr, ctypes.byref(v), 4)

    def _size(self) -> tuple[wintypes.RECT, float]:
        r = wintypes.RECT()
        user32.GetWindowRect(self.hwnd, ctypes.byref(r))
        return r, (user32.GetDpiForWindow(self.hwnd) or 96) / 96.0

    def mask(self) -> None:
        """Пустить мышь сквозь прозрачную часть окна."""
        if self.full:
            user32.SetWindowRgn(self.hwnd, None, True)
            return
        r, scale = self._size()
        box = visible_box(False, r.right - r.left, r.bottom - r.top, scale)
        user32.SetWindowRgn(self.hwnd, gdi32.CreateRectRgn(*box), True)

    def glass(self) -> None:
        """Акрил — только под развёрнутой. Смена темы Windows его сбрасывает."""
        on = self.full and supported()
        self._attr(CORNERS, 2 if on else 1)
        self._attr(BORDER, NO_COLOR)
        self._attr(BACKDROP_TYPE, ACRYLIC if on else NONE)

    def change(self, old: str | None, new: str) -> None:
        """Виды: full, dot, hidden. Панелька вырастает из знака и уходит в него."""
        if new == "full":
            if old in (None, "hidden"):
                self.full = False
                self.glass()
                self.mask()
                self.window.show()
            self.full = True
            self.mask()
            self.window.evaluate_js("setView('full')")
            time.sleep(DURATION)
            self.glass()
            if supported():
                self.window.evaluate_js("setGlass(true)")
            return
        self.full = False
        self.window.evaluate_js("setGlass(false); setView('dot')")
        self.glass()
        if old == "full":
            time.sleep(DURATION)
        self.mask()
        if new == "hidden":
            self.window.hide()
        elif old in (None, "hidden"):
            self.window.show()

    def hovered(self) -> bool:
        """Мышь над видимой частью окна."""
        p = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(p))
        r, scale = self._size()
        x1, y1, x2, y2 = visible_box(self.full, r.right - r.left, r.bottom - r.top, scale)
        return r.left + x1 <= p.x < r.left + x2 and r.top + y1 <= p.y < r.top + y2

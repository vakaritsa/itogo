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

DOT, PEEK = 36, 96        # логических пикселей, как в toolbar.html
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
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
gdi32.CreateRectRgn.restype = ctypes.c_void_p


class _BlurBehind(ctypes.Structure):
    _fields_ = [("flags", wintypes.DWORD), ("enable", wintypes.BOOL),
                ("region", ctypes.c_void_p), ("maximized", wintypes.BOOL)]


def visible_box(view: str, w: int, h: int, scale: float) -> tuple[int, int, int, int]:
    """Видимая часть окна: целиком, знак в правом нижнем углу или знак со стрелкой."""
    if view == "full":
        return 0, 0, w, h
    return w - round((PEEK if view == "peek" else DOT) * scale), h - round(DOT * scale), w, h


def fit(corner: tuple[int, int], size: tuple[int, int], area: tuple[int, int, int, int]) -> tuple[int, int]:
    """Правый нижний угол, при котором видимая часть целиком на экране."""
    left, top, right, bottom = area
    return (min(max(corner[0], left + size[0]), right), min(max(corner[1], top + size[1]), bottom))


def parse_place(text: str) -> tuple[int, int] | None:
    try:
        x, y = (int(v) for v in str(text).split(","))
    except ValueError:
        return None
    return (x, y) if max(abs(x), abs(y)) < 100_000 else None


class _Monitor(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("all", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


class ToolbarWindow:
    def __init__(self, window, place: str = "", save_fn=None):
        self.save_fn = save_fn or (lambda text: None)
        self.window = window
        self.hwnd = window.native.Handle.ToInt64()
        self.view = "dot"
        window.native.Invoke(self._action(self._make_clear))
        r, _ = self._size()
        self.home = parse_place(place) or (r.right, r.bottom)   # где живёт кружок
        self.corner = self.home                                  # где угол окна сейчас
        self.left = False                                        # стрелка открыта вправо: кружок у левого края
        self._held = False                                       # шапку панельки тянут мышью
        self.place()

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

    @staticmethod
    def _area(x: int, y: int) -> tuple[int, int, int, int]:
        """Рабочая область того экрана, где стоит кружок, или ближайшего."""
        info = _Monitor(size=ctypes.sizeof(_Monitor))
        user32.GetMonitorInfoW(user32.MonitorFromPoint(wintypes.POINT(x - 1, y - 1), 2), ctypes.byref(info))
        return info.work.left, info.work.top, info.work.right, info.work.bottom

    def _move(self, corner: tuple[int, int]) -> None:
        r, _ = self._size()
        user32.SetWindowPos(self.hwnd, None, corner[0] - (r.right - r.left), corner[1] - (r.bottom - r.top),
                            0, 0, 0x0001 | 0x0004 | 0x0010)      # размер, порядок и фокус не трогаем
        self.corner = corner

    def place(self) -> None:
        """Кружок у левого края: раскрытая панелька сдвигается, чтобы влезть, и потом уходит обратно."""
        r, scale = self._size()
        x1, y1, x2, y2 = visible_box(self.view, r.right - r.left, r.bottom - r.top, scale)
        # у левого края стрелка открывается вправо, а сам кружок остаётся под мышью
        home = (self.home[0] + round((PEEK - DOT) * scale), self.home[1]) if self.left else self.home
        corner = fit(home, (x2 - x1, y2 - y1), self._area(*self.home))
        if corner != (r.right, r.bottom):
            self._move(corner)
        self.corner = corner

    @staticmethod
    def _pressed() -> bool:
        """Главная кнопка мыши. Код физический, поэтому для левшей она вторая."""
        return bool(user32.GetAsyncKeyState(2 if user32.GetSystemMetrics(23) else 1) & 0x8000)

    def _settle(self, corner: tuple[int, int]) -> None:
        self.home = self.corner = corner
        self.save_fn(f"{corner[0]},{corner[1]}")

    def drag(self, grip: tuple[float, float], stop) -> None:
        """Идти за курсором, пока кнопка мыши нажата. grip — от мыши до угла, в пикселях страницы."""
        _, scale = self._size()
        dx = grip[0] - (PEEK - DOT if self.left else 0)
        if self.view != "dot":                           # стрелка на время переноса не нужна
            self.view, self.left = "dot", False
            self.window.evaluate_js("setView('dot')")
            self.mask()
        p, last = wintypes.POINT(), False
        while True:                                      # хотя бы раз: кнопку могли уже отпустить
            last = stop.is_set() or not self._pressed()
            user32.GetCursorPos(ctypes.byref(p))
            _, scale = self._size()                      # на другом экране масштаб свой
            dot = round(DOT * scale)
            corner = fit((p.x + round(dx * scale), p.y + round(grip[1] * scale)), (dot, dot), self._area(p.x + 1, p.y + 1))
            if corner != self.corner:
                self._move(corner)
            if last:
                break
            time.sleep(0.01)
        self._settle(corner)
        self.mask()

    def follow(self) -> None:
        """Раскрытую панельку перетащили за шапку: кружок теперь живёт там.

        Сдвиг без нажатой кнопки — это Windows убрала окно с отключённого экрана: место не меняем.
        """
        r, _ = self._size()
        corner = (r.right, r.bottom)
        moved = max(abs(corner[0] - self.corner[0]), abs(corner[1] - self.corner[1])) > 2
        if moved and self._pressed():
            self._held = True
        elif self._held:
            self._held = False
            self._settle(corner)
        elif moved:
            self.corner = corner

    def mask(self) -> None:
        """Пустить мышь сквозь прозрачную часть окна."""
        if self.view == "full":
            user32.SetWindowRgn(self.hwnd, None, True)
            return
        r, scale = self._size()
        box = visible_box(self.view, r.right - r.left, r.bottom - r.top, scale)
        user32.SetWindowRgn(self.hwnd, gdi32.CreateRectRgn(*box), True)

    def glass(self) -> None:
        """Акрил — только под развёрнутой. Смена темы Windows его сбрасывает."""
        on = self.view == "full" and supported()
        self._attr(CORNERS, 2 if on else 1)
        self._attr(BORDER, NO_COLOR)
        self._attr(BACKDROP_TYPE, ACRYLIC if on else NONE)

    def change(self, old: str | None, new: str) -> None:
        """Виды: full, dot, peek, hidden. Панелька вырастает из знака и уходит в него."""
        if new == "full":
            if old in (None, "hidden"):
                self.view = "dot"
                self.glass()
                self.mask()
                self.window.show()
            self.view, self.left = "full", False
            self.place()
            self.mask()
            self.window.evaluate_js("setView('full')")
            time.sleep(DURATION)
            self.glass()
            if supported():
                self.window.evaluate_js("setGlass(true)")
            return
        self.view = "peek" if new == "peek" else "dot"
        _, scale = self._size()
        was, self.left = self.left, new == "peek" and self.home[0] - PEEK * scale < self._area(*self.home)[0]
        if new == "peek" and not self.left:
            self.place()
            self.mask()                      # место под стрелку — до её появления
        self.window.evaluate_js(f"setGlass(false); setView('{self.view}', {str(self.left or was).lower()})")
        self.glass()
        if old in ("full", "peek") and not was:
            time.sleep(DURATION)
        self.place()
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
        x1, y1, x2, y2 = visible_box(self.view, r.right - r.left, r.bottom - r.top, scale)
        return r.left + x1 <= p.x < r.left + x2 and r.top + y1 <= p.y < r.top + y2

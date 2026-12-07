"""Прозрачное окно: под страницей — акриловый слой Windows 11.

Windows размывает то, что за окном, а страница кладёт поверх полупрозрачный
тон. На Windows 10 слоя нет: страница рисует свой фон сама.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

ACRYLIC = 3
BACKDROP_TYPE = 38


def supported() -> bool:
    return sys.getwindowsversion().build >= 22621


class _Margins(ctypes.Structure):
    _fields_ = [(n, ctypes.c_int) for n in ("left", "right", "top", "bottom")]


def apply(window) -> None:
    """Включить слой. Зовётся из событий окна, в том числе при смене темы."""
    from System import Action
    from System.Drawing import Color

    form = window.native

    def paint():
        # чёрный в области рамки Windows считает прозрачным
        form.BackColor = Color.Black
        hwnd = wintypes.HWND(form.Handle.ToInt64())
        dwm = ctypes.WinDLL("dwmapi")
        dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(_Margins(-1, -1, -1, -1)))
        kind = wintypes.DWORD(ACRYLIC)
        dwm.DwmSetWindowAttribute(hwnd, BACKDROP_TYPE, ctypes.byref(kind), 4)
    form.Invoke(Action(paint))

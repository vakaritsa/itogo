"""Какие устройства звука сейчас выбраны в Windows по умолчанию.

PortAudio запоминает список устройств при первом запуске и не видит, что
пользователь включил наушники или Bluetooth. Поэтому спрашиваем саму Windows
через Core Audio (IMMDeviceEnumerator) — на чистом ctypes, без зависимостей.
"""
from __future__ import annotations

import ctypes
import uuid
from ctypes import wintypes

_CLSID_ENUM = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
_IID_ENUM = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
E_RENDER, E_CAPTURE = 0, 1
E_CONSOLE = 0
CLSCTX_ALL = 0x17


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def of(cls, s: str) -> "_GUID":
        g = cls()
        ctypes.memmove(ctypes.byref(g), uuid.UUID(s).bytes_le, 16)
        return g


def _method(ptr, index: int, restype, *argtypes):
    """Метод COM-объекта по номеру в таблице виртуальных функций."""
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    proto = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return proto(vtbl[index])


def _release(ptr) -> None:
    if ptr:
        _method(ptr, 2, wintypes.ULONG)(ptr)


def default_ids() -> tuple[str | None, str | None]:
    """(выход по умолчанию, микрофон по умолчанию) как идентификаторы Windows."""
    ole32 = ctypes.windll.ole32
    hr = ole32.CoInitializeEx(None, 0)            # COINIT_MULTITHREADED
    uninit = hr in (0, 1)                         # S_OK / S_FALSE — уравновесить
    enum = ctypes.c_void_p()
    try:
        hr = ole32.CoCreateInstance(ctypes.byref(_GUID.of(_CLSID_ENUM)), None, CLSCTX_ALL,
                                    ctypes.byref(_GUID.of(_IID_ENUM)), ctypes.byref(enum))
        if hr != 0 or not enum:
            raise OSError(f"MMDeviceEnumerator недоступен (0x{hr & 0xFFFFFFFF:08X})")
        out: list[str | None] = []
        for flow in (E_RENDER, E_CAPTURE):
            dev = ctypes.c_void_p()
            get_default = _method(enum, 4, ctypes.c_long,
                                  ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))
            if get_default(enum, flow, E_CONSOLE, ctypes.byref(dev)) != 0 or not dev:
                out.append(None)                  # устройства этого вида нет вовсе
                continue
            try:
                pid = ctypes.c_wchar_p()
                get_id = _method(dev, 5, ctypes.c_long, ctypes.POINTER(ctypes.c_wchar_p))
                if get_id(dev, ctypes.byref(pid)) == 0 and pid.value:
                    out.append(pid.value)
                    ole32.CoTaskMemFree(pid)
                else:
                    out.append(None)
            finally:
                _release(dev)
        return out[0], out[1]
    finally:
        _release(enum)
        if uninit:
            ole32.CoUninitialize()

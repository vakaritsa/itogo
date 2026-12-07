"""Какие программы прямо сейчас пишут с микрофона или играют звук.

Спрашиваем аудиосистему Windows (WASAPI-сессии): учёт микрофона в реестре
на новых сборках Windows перестал обновляться, и созвоны по нему не видны.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from .endpoints import (_CLSID_ENUM, _GUID, _IID_ENUM, CLSCTX_ALL, E_CAPTURE, E_RENDER,
                        _method, _release)

_IID_MANAGER2 = "{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}"
_IID_CONTROL2 = "{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}"
DEVICE_STATE_ACTIVE = 1
SESSION_ACTIVE = 1
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_PTR = ctypes.POINTER(ctypes.c_void_p)


def _get(ptr, index: int, *args) -> ctypes.c_void_p | None:
    """Вызов метода, который последним аргументом возвращает COM-объект."""
    out = ctypes.c_void_p()
    types = [ctypes.c_int if isinstance(a, int) else ctypes.c_void_p for a in args]
    hr = _method(ptr, index, ctypes.c_long, *types, _PTR)(ptr, *args, ctypes.byref(out))
    return out if hr == 0 and out else None


def _count(ptr) -> int:
    n = ctypes.c_int()
    hr = _method(ptr, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_int))(ptr, ctypes.byref(n))
    return n.value if hr == 0 else 0


def _active_pid(control) -> int | None:
    state = ctypes.c_int()
    get_state = _method(control, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_int))
    if get_state(control, ctypes.byref(state)) != 0 or state.value != SESSION_ACTIVE:
        return None
    iid = _GUID.of(_IID_CONTROL2)
    control2 = _get(control, 0, ctypes.cast(ctypes.byref(iid), ctypes.c_void_p))
    if control2 is None:
        return None
    try:
        pid = wintypes.DWORD()
        get_pid = _method(control2, 14, ctypes.c_long, ctypes.POINTER(wintypes.DWORD))
        return pid.value if get_pid(control2, ctypes.byref(pid)) >= 0 else None
    finally:
        _release(control2)


def _device_pids(device) -> set[int]:
    iid = _GUID.of(_IID_MANAGER2)
    manager = ctypes.c_void_p()
    activate = _method(device, 3, ctypes.c_long, ctypes.c_void_p, wintypes.DWORD,
                       ctypes.c_void_p, _PTR)
    if activate(device, ctypes.byref(iid), CLSCTX_ALL, None, ctypes.byref(manager)) != 0:
        return set()
    pids: set[int] = set()
    sessions = None
    try:
        sessions = _get(manager, 5)
        for i in range(_count(sessions) if sessions else 0):
            control = _get(sessions, 4, i)
            if control is None:
                continue
            try:
                pid = _active_pid(control)
            finally:
                _release(control)
            if pid:
                pids.add(pid)
    finally:
        _release(sessions)
        _release(manager)
    return pids


def _exe_path(pid: int) -> str | None:
    k32 = ctypes.WinDLL("kernel32")
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        ok = k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        return buf.value if ok else None
    finally:
        k32.CloseHandle(handle)


def active_apps(flow: int) -> list[str]:
    """Пути программ с активным звуком на любом устройстве, через «#» как в реестре."""
    ole32 = ctypes.windll.ole32
    uninit = ole32.CoInitializeEx(None, 0) in (0, 1)
    enum = ctypes.c_void_p()
    devices = None
    pids: set[int] = set()
    try:
        hr = ole32.CoCreateInstance(ctypes.byref(_GUID.of(_CLSID_ENUM)), None, CLSCTX_ALL,
                                    ctypes.byref(_GUID.of(_IID_ENUM)), ctypes.byref(enum))
        if hr != 0 or not enum:
            raise OSError(f"MMDeviceEnumerator недоступен (0x{hr & 0xFFFFFFFF:08X})")
        devices = _get(enum, 3, flow, DEVICE_STATE_ACTIVE)
        for i in range(_count(devices) if devices else 0):
            device = _get(devices, 4, i)
            if device is not None:
                try:
                    pids |= _device_pids(device)
                finally:
                    _release(device)
    finally:
        _release(devices)
        _release(enum)
        if uninit:
            ole32.CoUninitialize()
    return sorted({p.replace("\\", "#") for p in map(_exe_path, pids) if p})


def capturing_apps() -> list[str]:
    return active_apps(E_CAPTURE)


def playing_apps() -> list[str]:
    return active_apps(E_RENDER)

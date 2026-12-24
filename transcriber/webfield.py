"""Многострочное ли поле в браузере. Спрашиваем у страницы через UI Automation.

В строке поиска Enter отправляет запрос, в поле письма переносит строку.
Браузер сам сообщает роль поля и признак multiline. Нет ответа или роль другая —
считаем поле однострочным: лишний пробел лучше отправленной недописанной фразы.
Текст поля не читается.
"""
from __future__ import annotations

import ctypes
import logging
import threading
import time
import uuid

TIMEOUT = 0.8
_busy = threading.Lock()            # зависший запрос не размножаем
_ROLE, _PROPERTIES, _PASSWORD = 30101, 30102, 30019
_RUNTIME_ID = 30000
_VT_BSTR, _VT_BOOL, _VT_INTS = 8, 11, 0x2003


class _VARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("value", ctypes.c_void_p), ("extra", ctypes.c_void_p)]


def _call(this, index, *args):
    """Метод COM по номеру в таблице. Отрицательный HRESULT — ошибка."""
    table = ctypes.cast(this, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    types = [ctypes.c_int if isinstance(a, int) else ctypes.c_void_p for a in args]
    result = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(table[index])(this, *args)
    if result < 0:
        raise OSError(f"UIA {result & 0xFFFFFFFF:#x}")


def _release(this) -> None:
    if this:
        table = ctypes.cast(this, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(this)


def _guid(text: str):
    return ctypes.create_string_buffer(uuid.UUID(text).bytes_le, 16)


def _property(element, number: int):
    value = _VARIANT()
    _call(element, 10, number, ctypes.byref(value))
    try:
        if value.vt == _VT_BSTR:
            return ctypes.wstring_at(value.value) if value.value else ""
        if value.vt == _VT_INTS and value.value:
            return _integers(value.value)
        return bool((value.value or 0) & 0xFFFF) if value.vt == _VT_BOOL else None
    finally:
        ctypes.WinDLL("oleaut32").VariantClear(ctypes.byref(value))


def _integers(array) -> tuple[int, ...]:
    ole, data = ctypes.WinDLL("oleaut32"), ctypes.c_void_p()
    low, top = ctypes.c_long(), ctypes.c_long()
    array = ctypes.c_void_p(array)
    if ole.SafeArrayGetLBound(array, 1, ctypes.byref(low)) < 0 or ole.SafeArrayGetUBound(
            array, 1, ctypes.byref(top)) < 0 or ole.SafeArrayAccessData(array, ctypes.byref(data)) < 0:
        return ()
    try:
        return tuple((ctypes.c_int * (top.value - low.value + 1)).from_address(data.value)) if data.value else ()
    finally:
        ole.SafeArrayUnaccessData(array)


def _focused(properties=(_ROLE, _PROPERTIES, _PASSWORD)) -> tuple:
    """(роль, свойства, пароль) поля с фокусом."""
    ole = ctypes.WinDLL("ole32")
    ready = ole.CoInitializeEx(None, 0) >= 0
    automation, element = ctypes.c_void_p(), ctypes.c_void_p()
    try:
        if ole.CoCreateInstance(_guid("ff48dba4-60ef-4201-aa87-54103eef594e"), None, 1,
                                _guid("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee"), ctypes.byref(automation)) < 0:
            raise OSError("UIA недоступен")
        _call(automation, 8, ctypes.byref(element))
        if not element:
            return (None,) * len(properties)
        return tuple(_property(element, n) for n in properties)
    finally:
        _release(element)
        _release(automation)
        if ready:
            ole.CoUninitialize()


def judge(role, properties, password) -> bool:
    if password is not False or (role or "").strip().casefold() != "textbox":
        return False                     # combobox и searchbox — строки поиска
    pairs = dict(p.partition("=")[::2] for p in (properties or "").casefold().split(";"))
    return pairs.get("multiline") == "true" and pairs.get("readonly") != "true"


def multiline(read=_focused, timeout: float = TIMEOUT) -> bool:
    """Ответ не дольше timeout: зависшая страница не должна держать диктовку."""
    busy = _busy
    if not busy.acquire(blocking=False):
        return False
    answer: list[bool] = []
    deadline = time.monotonic() + timeout * 0.8

    def ask():
        try:
            while True:
                role, *rest = read()
                # браузер строит дерево доступности по первому запросу, первый ответ бывает пустым
                if role in ("textbox", "combobox", "searchbox") or time.monotonic() > deadline:
                    answer.append(judge(role, *rest))
                    return
                time.sleep(0.05)
        except Exception as exc:
            logging.info("поле браузера не определено: %s", type(exc).__name__)
        finally:
            busy.release()
    thread = threading.Thread(target=ask, daemon=True, name="webfield")
    thread.start()
    thread.join(timeout)
    return bool(answer and answer[0])


class Field:
    """Поле, в котором начали диктовать. У всех полей вкладки одно окно, различаем их по номеру UIA."""

    def __init__(self, read=lambda: _focused((_RUNTIME_ID,))[0]):
        self._read = read
        self._first: list = []
        self._thread = self._ask(self._first)

    def _ask(self, out: list) -> threading.Thread:
        def run():
            try:
                out.append(self._read())
            except Exception as exc:
                logging.info("поле браузера не определено: %s", type(exc).__name__)
        thread = threading.Thread(target=run, daemon=True, name="webfield-id")
        thread.start()
        return thread

    def same(self, timeout: float = 0.6) -> bool:
        """Поле, известное с начала диктовки, должно подтвердиться. Не узнали его тогда — не мешаем."""
        if self._thread.is_alive() or not self._first or not self._first[0]:
            return True
        now: list = []
        self._ask(now).join(timeout)
        return bool(now) and now[0] == self._first[0]

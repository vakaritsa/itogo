"""Выделенный текст в активном поле. Читаем через доступность Windows (UI Automation).

Буфер обмена не трогаем: там может лежать картинка или файл, и вернуть их
обратно надёжно нельзя. Программа, которая не отдаёт выделение, просто не
поддерживается. Зовётся только по отдельной клавише владельца.
"""
from __future__ import annotations

import logging
import threading

MAX_CHARS = 4000
TIMEOUT = 1.5


def clean(raw: str) -> str:
    """Длину судим до замены переносов: обрезанное выделение не должно сойти за целое."""
    return raw if len(raw) > MAX_CHARS else raw.replace("\r\n", "\n").replace("\r", "\n")


def _read() -> str | None:
    import clr

    for name in ("UIAutomationClient", "UIAutomationTypes"):
        clr.AddReference(f"{name}, Version=4.0.0.0, Culture=neutral, PublicKeyToken=31bf3856ad364e35")
    from System.Windows.Automation import AutomationElement, TextPattern

    element = AutomationElement.FocusedElement
    if element is None or element.Current.IsPassword:
        return None
    found, pattern = element.TryGetCurrentPattern(TextPattern.Pattern, None)
    if not found:
        return None
    ranges = pattern.GetSelection()
    if ranges is None or len(ranges) != 1:
        return None
    return clean(ranges[0].GetText(MAX_CHARS + 1))


class Reader:
    """Чтение в отдельном потоке: чужая программа может зависнуть."""

    def __init__(self, read=_read):
        self._text: str | None = None
        self._thread = threading.Thread(target=self._run, args=(read,), daemon=True, name="selection")
        self._thread.start()

    def _run(self, read) -> None:
        try:
            self._text = read()
        except Exception as exc:
            logging.info("выделение недоступно: %s", type(exc).__name__)

    def text(self) -> str | None:
        self._thread.join(TIMEOUT)
        return None if self._thread.is_alive() else self._text

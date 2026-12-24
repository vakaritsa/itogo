"""Сочетание клавиш из настроек: разбор, проверка, подпись."""
from __future__ import annotations

from typing import NamedTuple

DEFAULT = "ctrl+alt+f9"
CANCEL = "ctrl+alt+f10"

# имя → (флаг RegisterHotKey, коды клавиш, подпись)
MODIFIERS = {
    "ctrl": (0x0002, (0x11,), "Ctrl"),
    "alt": (0x0001, (0x12,), "Alt"),
    "shift": (0x0004, (0x10,), "Shift"),
    "win": (0x0008, (0x5B, 0x5C), "Win"),
}
_ALONE = {f"f{n}": (0x6F + n, f"F{n}") for n in range(1, 25)}
_ALONE |= {"pause": (0x13, "Pause"), "scrolllock": (0x91, "Scroll Lock"), "insert": (0x2D, "Insert")}
_KEYS = _ALONE | {c: (ord(c.upper()), c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"}
_KEYS |= {"space": (0x20, "Пробел"), "home": (0x24, "Home"), "end": (0x23, "End"),
          "pageup": (0x21, "Page Up"), "pagedown": (0x22, "Page Down"), "backquote": (0xC0, "Ё")}
# заняты самой Windows или нужны в любой программе
_TAKEN = {"win+l", "ctrl+c", "ctrl+v", "ctrl+x", "ctrl+z", "ctrl+a", "ctrl+s", "alt+f4", "f1", "f5"}


class HotkeyError(ValueError):
    pass


class Hotkey(NamedTuple):
    name: str
    flags: int
    key: int | None                      # None — сочетание из одних модификаторов
    modifiers: tuple[str, ...]
    label: str


def parse(value: str) -> Hotkey:
    parts = [p.strip().lower() for p in value.split("+")] if isinstance(value, str) else []
    mods = tuple(m for m in MODIFIERS if m in parts)
    rest = [p for p in parts if p not in MODIFIERS]
    if not parts or len(set(parts)) != len(parts) or len(rest) > 1 or (rest and rest[0] not in _KEYS):
        raise HotkeyError("Это сочетание не поддерживается. Попробуйте другое.")
    name = "+".join((*mods, *rest))
    if name in _TAKEN:
        raise HotkeyError("Это сочетание нужно Windows и другим программам. Выберите другое.")
    if name == CANCEL:
        raise HotkeyError("Ctrl+Alt+F10 отменяет диктовку. Выберите другое сочетание.")
    if not rest and len(mods) < 2:
        raise HotkeyError("Нужны хотя бы две клавиши, например Ctrl+Win.")
    if rest and rest[0] not in _ALONE and not set(mods) - {"shift"}:
        raise HotkeyError("Добавьте Ctrl, Alt или Win, иначе клавиша перестанет печатать.")
    flags = sum(MODIFIERS[m][0] for m in mods)
    label = "+".join([MODIFIERS[m][2] for m in mods] + [_KEYS[r][1] for r in rest])
    return Hotkey(name, flags, _KEYS[rest[0]][0] if rest else None, mods, label)


def chosen(value: str) -> Hotkey:
    """Сочетание из настроек. Испорченная запись не должна лишать диктовки."""
    try:
        return parse(value)
    except HotkeyError:
        return parse(DEFAULT)

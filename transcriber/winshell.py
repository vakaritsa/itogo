"""Действия Windows для журнала: открыть, показать в папке, в Корзину, автозапуск."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from .config import ROOT

from .brand import NAME

AUTOSTART_NAME = f"{NAME}.lnk"


def open_path(path: Path) -> None:
    """Открыть файл или папку программой по умолчанию (Obsidian, Блокнот, Проводник)."""
    os.startfile(str(path))  # noqa: S606 — путь проверен вызывающим


def reveal(path: Path) -> None:
    """Проводник с выделенным файлом."""
    subprocess.Popen(["explorer.exe", f"/select,{path}"])


def open_url(url: str) -> None:
    os.startfile(url)


def copy_file(path: Path) -> None:
    """Файл — в буфер обмена, как Ctrl+C в Проводнике: вставляется вложением."""
    # путь через переменную среды: кавычки в названии встречи не станут кодом
    subprocess.run(["powershell.exe", "-NoProfile", "-STA", "-Command",
                    "Set-Clipboard -LiteralPath $env:TRANSCRIBATOR_FILE"],
                   env={**os.environ, "TRANSCRIBATOR_FILE": str(path)}, check=True,
                   timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)


def to_recycle_bin(path: Path) -> None:
    """Удалить в Корзину — восстановимо, в отличие от unlink/rmtree."""
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
                    ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                    ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p),
                    ("lpszProgressTitle", wintypes.LPCWSTR)]

    FO_DELETE = 3
    flags = 0x40 | 0x10 | 0x4 | 0x400   # ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI
    op = SHFILEOPSTRUCTW(None, FO_DELETE, str(Path(path).resolve()) + "\0", None,
                         flags, False, None, None)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc != 0 or op.fAnyOperationsAborted:
        raise OSError(f"не удалось отправить в Корзину: {path} (код {rc})")


def _startup_dir() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup"


def autostart_enabled() -> bool:
    return (_startup_dir() / AUTOSTART_NAME).exists()


def set_autostart(on: bool) -> None:
    lnk = _startup_dir() / AUTOSTART_NAME
    if not on:
        lnk.unlink(missing_ok=True)
        return
    exe = ROOT / "Itogo.exe"                   # установленная программа
    if not exe.exists():
        exe = ROOT / "Transcribator.exe"       # рабочая папка разработки
    if not exe.exists():
        raise FileNotFoundError(
            "Нет Transcribator.exe — выполните tools\\launcher\\install.ps1")
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK);"
          "$s.TargetPath=$env:EXE;$s.WorkingDirectory=$env:DIR;"
          "$s.IconLocation=$env:EXE+',0';$s.Save()")
    env = dict(os.environ, LNK=str(lnk), EXE=str(exe), DIR=str(ROOT))
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                   env=env, check=True, capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

"""Запись дорожки в WAV 16 кГц моно и упаковка сегмента в Opus."""
from __future__ import annotations

import os
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np

from ..config import ROOT

TARGET_RATE = 16000


def downmix_to_mono16k(raw: bytes, rate: int, channels: int) -> bytes:
    """PCM16 любой раскладки → PCM16 моно 16 кГц."""
    if rate == TARGET_RATE and channels == 1:
        return raw
    data = np.frombuffer(raw, dtype=np.int16)
    if channels > 1:
        usable = (len(data) // channels) * channels
        data = data[:usable].reshape(-1, channels).mean(axis=1)
    data = data.astype(np.float32)
    if rate != TARGET_RATE:
        n_out = int(round(len(data) * TARGET_RATE / rate))
        if n_out <= 0:
            return b""
        idx = np.linspace(0, len(data) - 1, n_out)
        data = np.interp(idx, np.arange(len(data)), data)
    return np.clip(data, -32768, 32767).astype(np.int16).tobytes()


class TrackWriter:
    """Пишет одну дорожку в WAV, открывая файл лениво."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._wav: wave.Wave_write | None = None

    def _ensure(self) -> wave.Wave_write:
        if self._wav is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            w = wave.open(str(self.path), "wb")
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(TARGET_RATE)
            self._wav = w
        return self._wav

    def write(self, mono16k: bytes) -> None:
        if mono16k:
            self._ensure().writeframes(mono16k)

    def close(self) -> None:
        if self._wav is not None:
            self._wav.close()
            self._wav = None


def to_opus(src: Path, dst: Path, bitrate: str = "24k") -> Path:
    """WAV → Opus. Час речи ≈ 12 МБ, что укладывается в лимит Groq 25 МБ."""
    src, dst = Path(src), Path(dst)
    cmd = [find_ffmpeg(), "-y", "-i", str(src), "-ac", "1", "-ar", str(TARGET_RATE),
           "-c:a", "libopus", "-b:a", bitrate, str(dst)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not dst.exists():
        raise RuntimeError(f"ffmpeg не сжал {src.name}:\n{proc.stderr[-1500:]}")
    return dst


def _fallback_ffmpeg() -> str | None:
    """Поиск ffmpeg.exe в типичных местах установки, если его нет в PATH.

    После `winget install Gyan.FFmpeg` бинарь попадает в PATH пользователя, но
    уже запущенные процессы (Explorer) могут не видеть обновлённый PATH до
    перелогина. Чтобы двойной клик по .bat работал сразу — ищем напрямую.
    """
    candidates: list[Path] = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / "Microsoft" / "WinGet" / "Packages")
    for base in candidates:
        if base.exists():
            found = sorted(base.glob("Gyan.FFmpeg*/**/bin/ffmpeg.exe"))
            if found:
                return str(found[-1])  # самая свежая версия
    return None


def find_ffmpeg() -> str:
    bundled = ROOT / "ffmpeg" / "ffmpeg.exe"       # приехал с установщиком
    exe = (str(bundled) if bundled.exists()
           else shutil.which("ffmpeg") or _fallback_ffmpeg())
    if not exe:
        raise RuntimeError(
            "ffmpeg не найден. Установите его командой: winget install Gyan.FFmpeg "
            "и перезапустите приложение (или перелогиньтесь в Windows)."
        )
    return exe


def to_wav16k(src: Path, dst: Path) -> Path:
    """Любой звуковой файл (ogg, m4a, mp3…) → WAV 16 кГц моно."""
    src, dst = Path(src), Path(dst)
    cmd = [find_ffmpeg(), "-y", "-i", str(src), "-ac", "1", "-ar", str(TARGET_RATE),
           "-c:a", "pcm_s16le", str(dst)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not dst.exists():
        raise RuntimeError(f"ffmpeg не прочитал {src.name}: {proc.stderr[-1500:]}")
    return dst

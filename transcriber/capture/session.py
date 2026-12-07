"""Папка одной записанной сессии и её метаданные."""
from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

META = "meta.json"


@dataclass
class Session:
    dir: Path

    @classmethod
    def create(cls, pending_dir: Path, started: datetime,
               source_app: str | None = None,
               kind: str = "meeting") -> "Session":
        pending_dir = Path(pending_dir)
        d = pending_dir / started.strftime("%Y-%m-%d_%H-%M-%S")
        d.mkdir(parents=True, exist_ok=True)
        s = cls(dir=d)
        s.write_meta({
            "started": started.isoformat(timespec="seconds"),
            "source_app": source_app,
            # meeting — микрофон + звук компьютера; mic — только микрофон
            # (разговор рядом, телефон на громкой связи)
            "kind": kind,
            "state": "recording",
            "duration_sec": 0.0,
            "attempts": 0,
        })
        return s

    @property
    def mic_wav(self) -> Path:
        return self.dir / "mic.wav"

    @property
    def sys_wav(self) -> Path:
        return self.dir / "sys.wav"

    def read_meta(self) -> dict:
        return json.loads((self.dir / META).read_text(encoding="utf-8"))

    def write_meta(self, meta: dict) -> None:
        (self.dir / META).write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    def update_meta(self, **changes) -> dict:
        meta = self.read_meta()
        meta.update(changes)
        self.write_meta(meta)
        return meta

    def finish(self, duration_sec: float) -> None:
        self.update_meta(state="ready", duration_sec=duration_sec)

    def discard(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)


def recover_orphans(pending_dir: Path, min_segment_sec: float) -> list[Session]:
    """Досталось от упавшего или убитого прошлого запуска.

    Сессия в состоянии recording означает, что программа не успела закрыть
    запись. Терять её нельзя: если звука достаточно — помечаем готовой, если
    это огрызок — убираем, чтобы не копился мусор. Возвращает спасённые.
    """
    import wave

    pending_dir = Path(pending_dir)
    if not pending_dir.exists():
        return []
    saved: list[Session] = []
    for d in sorted(pending_dir.iterdir()):
        if not d.is_dir() or not (d / META).exists():
            continue
        s = Session(dir=d)
        try:
            if s.read_meta().get("state") != "recording":
                continue
        except (json.JSONDecodeError, OSError):
            continue

        seconds = 0.0
        for track in (s.sys_wav, s.mic_wav):
            if not track.exists():
                continue
            try:
                with wave.open(str(track), "rb") as f:
                    seconds = max(seconds, f.getnframes() / float(f.getframerate()))
            except (wave.Error, OSError):
                continue

        if seconds >= min_segment_sec:
            s.finish(duration_sec=seconds)
            saved.append(s)
        else:
            s.discard()
    return saved

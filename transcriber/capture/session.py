"""Папка одной записанной сессии и её метаданные."""
from __future__ import annotations

import json
import logging
import re
import shutil
import wave
from dataclasses import dataclass
from datetime import datetime
from itertools import count
from pathlib import Path
from uuid import uuid4

from ..atomic import move, write_text

META = "meta.json"
RECOVERY_DIR = "_recovery"
MANUAL_MIN_SEC = 2.0
SESSION_FORMAT = "%Y-%m-%d_%H-%M-%S"
_SESSION_NAME = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}-[0-9]{2}-[0-9]{2})(?:_[1-9][0-9]*)?"
)
log = logging.getLogger(__name__)


def session_started(name: str) -> datetime:
    """Метка времени из имени папки, в том числе с суффиксом при совпадении."""
    match = _SESSION_NAME.fullmatch(name)
    if match is None:
        raise ValueError(f"неверное имя сессии: {name}")
    return datetime.strptime(match[1], SESSION_FORMAT)


@dataclass
class Session:
    dir: Path

    @classmethod
    def create(cls, pending_dir: Path, started: datetime,
               source_app: str | None = None,
               kind: str = "meeting", *, capture_mode: str | None = None,
               archive_dir: Path | None = None, private: bool = False) -> "Session":
        pending_dir = Path(pending_dir)
        archive_dir = Path(archive_dir) if archive_dir is not None else pending_dir.parent / "archive"
        pending_dir.mkdir(parents=True, exist_ok=True)
        base = started.strftime(SESSION_FORMAT)
        for i in count(1):
            name = base if i == 1 else f"{base}_{i}"
            candidate = pending_dir / name
            try:
                candidate.mkdir()
            except FileExistsError:
                continue
            archived = archive_dir / name
            if archived != candidate and (archived.exists() or archived.is_symlink()):
                candidate.rmdir()
                continue
            s = cls(dir=candidate)
            break
        meta = {
            "started": started.isoformat(timespec="seconds"),
            "source_app": source_app,
            # meeting — микрофон + звук компьютера; mic — только микрофон
            # (разговор рядом, телефон на громкой связи)
            "kind": kind,
            "state": "recording",
            "duration_sec": 0.0,
            "attempts": 0,
            "queue_id": uuid4().hex,
        }
        if private:
            meta["private"] = True       # в облако не уйдёт и после выключения режима
        if capture_mode is not None:
            meta["capture_mode"] = capture_mode
        s.write_meta(meta)
        return s

    @property
    def mic_wav(self) -> Path:
        return self.dir / "mic.wav"

    @property
    def sys_wav(self) -> Path:
        return self.dir / "sys.wav"

    def read_meta(self) -> dict:
        meta = json.loads((self.dir / META).read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            raise ValueError("метаданные сессии должны быть объектом JSON")
        return meta

    def write_meta(self, meta: dict) -> None:
        write_text(self.dir / META, json.dumps(meta, ensure_ascii=False, indent=2))

    def update_meta(self, **changes) -> dict:
        meta = self.read_meta()
        meta.update(changes)
        self.write_meta(meta)
        return meta

    def finish(self, duration_sec: float) -> None:
        self.update_meta(state="ready", duration_sec=duration_sec)

    def discard(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)


def _wav_duration(path: Path) -> float:
    try:
        f = wave.open(str(path), "rb")
    except FileNotFoundError:
        return 0.0
    with f:
        rate = f.getframerate()
        if rate <= 0:
            raise wave.Error(f"неверная частота дискретизации дорожки {path.name}")
        frames = f.getnframes()
        if frames:
            f.setpos(frames - 1)
            if len(f.readframes(1)) != f.getnchannels() * f.getsampwidth():
                raise wave.Error(f"неполная дорожка {path.name}")
        return frames / rate


def _isolate(d: Path, reason: str) -> None:
    recovery_dir = d.parent / RECOVERY_DIR
    recovery_dir.mkdir(exist_ok=True)
    if recovery_dir.is_symlink() or recovery_dir.is_junction():
        raise OSError(f"папка восстановления является ссылкой: {recovery_dir}")
    for i in count(1):
        target = recovery_dir / (d.name if i == 1 else f"{d.name}_{i}")
        if not target.exists() and not target.is_symlink():
            move(d, target)
            log.warning("Сессия сохранена для ручного восстановления (%s): %s", reason, target)
            return


def recover_orphans(pending_dir: Path, min_segment_sec: float) -> list[Session]:
    """Вернуть оборванное аудио в очередь или отложить его для ручного восстановления."""
    pending_dir = Path(pending_dir)
    if not pending_dir.exists():
        return []
    saved: list[Session] = []
    for d in sorted(pending_dir.iterdir()):
        if (d.name == RECOVERY_DIR or not d.is_dir() or d.is_symlink()
                or d.is_junction()):
            continue
        if not (d / META).exists() and _SESSION_NAME.fullmatch(d.name) is None:
            continue
        s = Session(dir=d)
        try:
            try:
                meta = s.read_meta()
            except (ValueError, OSError) as exc:
                _isolate(d, f"не удалось прочитать метаданные: {exc}")
                continue
            if meta.get("state") != "recording":
                continue
            try:
                seconds = max(_wav_duration(s.mic_wav), _wav_duration(s.sys_wav))
            except (EOFError, wave.Error, OSError, ValueError) as exc:
                _isolate(d, f"не удалось прочитать дорожки: {exc}")
                continue

            mode = meta.get("capture_mode")
            manual = mode == "manual" or (mode is None and meta.get("kind") == "mic")
            threshold = MANUAL_MIN_SEC if manual else min_segment_sec
            if mode != "import" and seconds > 0 and seconds >= threshold:
                s.finish(duration_sec=seconds)
                saved.append(s)
            else:
                _isolate(d, f"незавершённая запись ({seconds:.1f} с)")
        except OSError:
            log.exception("Не удалось восстановить сессию %s", d)
    return saved

"""Сохранение этапов обработки и доступ к очереди из трея и CLI."""
from __future__ import annotations

import json
import logging
import math
import os
import re
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from .atomic import write_text
from .capture.session import META, Session, session_started
from .journal import parse_frontmatter

COMPLETION = "_completion"
RESULT = "transcript.json"
CLEANUP = "_cleanup"
log = logging.getLogger("worker")
_QUEUE_ID = re.compile(r"[a-f0-9]{32}")


@contextmanager
def queue_lock(pending: Path):
    """Один обработчик на папку очереди, даже в разных процессах."""
    try:
        lock = (pending / ".worker.lock").open("a+b")
    except FileNotFoundError:
        yield False
        return
    with lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except PermissionError:
                yield False
                return
        else:
            import fcntl

            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
        yield True  # закрытие дескриптора снимает блокировку, в том числе при выходе процесса


def write_json(path: Path, data: dict) -> None:
    write_text(path, json.dumps(data, ensure_ascii=False))


def pending_sessions(directory: Path):
    if not directory.is_dir():
        return
    for path in sorted(directory.iterdir()):
        try:
            if (path.is_dir() and not path.is_symlink() and not path.is_junction()
                    and (path / META).is_file()):
                yield Session(path)
        except OSError as exc:
            log.warning("не удалось прочитать папку записи %s: %s", path.name, exc)


def read_queue_meta(session: Session, *, warn: bool = True) -> dict | None:
    """Проверяет метаданные одной записи, не прерывая обход очереди."""
    try:
        meta = session.read_meta()
        if not isinstance(meta, dict) or meta.get("state") not in (
                "recording", "ready", "failed", "done"):
            raise ValueError("неизвестное состояние записи")
        datetime.fromisoformat(meta["started"])
        if int(meta.get("attempts", 0)) < 0:
            raise ValueError("отрицательное число попыток")
        duration = float(meta.get("duration_sec", 0))
        if not math.isfinite(duration) or duration < 0:
            raise ValueError("недопустимая длительность")
        if meta.get("source_app") is not None and not isinstance(meta["source_app"], str):
            raise ValueError("недопустимый источник записи")
        queue_id = meta.get("queue_id")
        if queue_id is not None and not _QUEUE_ID.fullmatch(queue_id):
            raise ValueError("недопустимый идентификатор записи")
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError, OverflowError, OSError) as exc:
        if warn:
            log.warning("метаданные записи %s повреждены: %s", session.dir.name, exc)
        return None
    return meta


def _belongs_to(md: str, name: str, queue_id: str | None) -> bool:
    meta = parse_frontmatter(md)
    return meta.get("session") == name and meta.get("queue_id") == queue_id


def _output_name(value) -> str:
    if (not isinstance(value, str) or not value.endswith(".md")
            or any(char in value for char in "/\\:")):
        raise ValueError("недопустимое имя транскрипта")
    return value


def _matches(path: Path, name: str, queue_id: str | None) -> bool:
    try:
        if not path.is_file() or path.is_symlink():
            return False
        with path.open(encoding="utf-8") as source:
            first = source.readline()
            if first.strip() != "---":
                return False
            header = [first]
            for line in source:
                header.append(line)
                if line.strip() == "---":
                    return _belongs_to("".join(header), name, queue_id)
    except (FileNotFoundError, UnicodeError):
        return False
    return False


def find_transcript(folder: Path, name: str, queue_id: str | None,
                    preferred: Path | None = None) -> Path | None:
    """Находит уже опубликованный Markdown, в том числе после переименования."""
    if preferred is not None and _matches(preferred, name, queue_id):
        return preferred
    for path in sorted(folder.glob("*.md")):
        try:
            if path != preferred and _matches(path, name, queue_id):
                return path
        except OSError as exc:
            log.warning("не удалось прочитать транскрипт %s: %s", path.name, exc)
    return None


def read_result(session: Session, queue_id: str | None) -> dict | None:
    try:
        result = json.loads((session.dir / RESULT).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if (not isinstance(result, dict) or not isinstance(result.get("markdown"), str)
            or not _belongs_to(result["markdown"], session.dir.name, queue_id)
            or not isinstance(result.get("speakers"), dict)):
        raise ValueError("сохранённый транскрипт повреждён")
    if "output" in result:
        _output_name(result["output"])
    return result


def record_completion(pending: Path, session: Session, path: Path, queue_id: str | None) -> None:
    directory = pending / COMPLETION
    directory.mkdir(exist_ok=True)
    suffix = f".{queue_id}" if queue_id else ""
    write_json(directory / f"{session.dir.name}{suffix}.json", {"output": path.name})


def finish_completed(cfg, on_finished) -> None:
    """Передаёт опубликованные транскрипты, сохраняя задания при сбое обработчика."""
    pending = cfg.always_on.pending_dir
    with queue_lock(pending) as acquired:
        if not acquired:
            return
        for ticket in sorted((pending / COMPLETION).glob("*.json")):
            try:
                name, dot, queue_id = ticket.stem.partition(".")
                started = session_started(name)
                if dot and not _QUEUE_ID.fullmatch(queue_id):
                    raise ValueError("недопустимый идентификатор записи")
                queue_id = queue_id or None
                session = Session(pending / name)
                if session.dir.exists():
                    meta = read_queue_meta(session)
                    if meta is None or (meta.get("queue_id") == queue_id and meta["state"] != "done"):
                        continue
                output = _output_name(json.loads(ticket.read_text(encoding="utf-8"))["output"])
                folder = cfg.always_on.root / started.strftime("%Y-%m")
                path = find_transcript(folder, name, queue_id, folder / output)
                if path is not None:
                    on_finished(path)
                ticket.unlink()
            except Exception:
                log.exception("не удалось обработать готовую запись %s", ticket.stem)

"""Перестраиваемый индекс журнала. Markdown остаётся источником данных."""
from __future__ import annotations

import json
import re
import sqlite3
import stat
from dataclasses import dataclass
from pathlib import Path
from threading import RLock


_lock = RLock()
_database: sqlite3.Connection | None = None
_root: Path | None = None
_duration = re.compile(r"([0-9]{1,9})\s*([hms])")
_seconds = {"h": 3600, "m": 60, "s": 1}


@dataclass
class _Record:
    entry: dict
    content: str
    tasks: list[dict]
    duration_sec: int


def _read(path: Path) -> _Record | None:
    from .journal import _entry_from_text
    from .tasks import read_tasks

    try:
        text = path.read_text(encoding="utf-8")
        entry = _entry_from_text(path, text)
    except (OSError, ValueError):
        return None

    end = text.find("\n---", 3) if text.startswith("---") else -1
    if end == -1:
        content = f"{text}\n{path.stem}"
    else:
        content = f"{text[end + 4:]}\n{path.stem}\n{text[3:end]}"
    context = {key: entry[key] for key in ("rel", "title", "date", "project")}
    tasks = [{**task, **context} for task in read_tasks(text)]
    entry["task_keys"] = [task["key"] for task in tasks]
    entry["task_texts"] = [task["text"] for task in tasks]
    duration_sec = sum(int(n) * _seconds[unit] for n, unit in _duration.findall(entry["duration"]))
    precise = entry.pop("duration_sec", "")
    if re.fullmatch(r"[0-9]{1,9}", precise):
        duration_sec = int(precise)
    return _Record(entry, content, tasks, duration_sec)


def _paths(root: Path):
    for path in root.glob("*/*.md"):
        try:
            if path.resolve().is_relative_to(root):
                yield path
        except (OSError, RuntimeError):
            continue


def _stamp(path: Path) -> str | None:
    try:
        info = path.stat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    return ":".join(map(str, (info.st_dev, info.st_ino, info.st_size,
                              info.st_mtime_ns, info.st_ctime_ns)))


def _records(root: Path) -> list[_Record]:
    records = [record for path in _paths(root)
               if _stamp(path) is not None and (record := _read(path)) is not None]
    return sorted(records, key=lambda record: record.entry["date"], reverse=True)


def _open() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:", check_same_thread=False)
    try:
        db.executescript("""
            PRAGMA temp_store = MEMORY;
            PRAGMA secure_delete = ON;
            CREATE TABLE entries (
                rel TEXT PRIMARY KEY,
                stamp TEXT NOT NULL,
                raw INTEGER NOT NULL,
                ordinal INTEGER NOT NULL,
                date TEXT NOT NULL,
                ai_todo INTEGER NOT NULL,
                duration_sec INTEGER NOT NULL,
                entry TEXT NOT NULL,
                content TEXT NOT NULL,
                folded TEXT NOT NULL,
                tasks TEXT NOT NULL
            );
            CREATE INDEX entries_by_date ON entries (date DESC, ordinal);
            CREATE INDEX entries_pending_ai ON entries (date DESC, ordinal) WHERE ai_todo;
        """)
    except sqlite3.Error:
        db.close()
        raise
    return db


def _sync(db: sqlite3.Connection, root: Path) -> None:
    known = {rel: (stamp, raw, ordinal) for rel, stamp, raw, ordinal in
             db.execute("SELECT rel, stamp, raw, ordinal FROM entries")}
    with db:
        for ordinal, path in enumerate(_paths(root)):
            rel = path.relative_to(root).as_posix()
            stamp = _stamp(path)
            if stamp is None:
                continue
            old_stamp, old_raw, old_ordinal = known.get(rel, (None, None, None))
            if old_stamp == stamp:
                raw = (path.parent / "_raw" / path.name).exists()
                if raw != old_raw or ordinal != old_ordinal:
                    db.execute("UPDATE entries SET raw = ?, ordinal = ? WHERE rel = ?",
                               (raw, ordinal, rel))
            else:
                record = _read(path)
                if record is None or _stamp(path) != stamp:
                    continue
                entry = record.entry
                db.execute("""
                    INSERT OR REPLACE INTO entries
                    (rel, stamp, raw, ordinal, date, ai_todo, duration_sec,
                     entry, content, folded, tasks)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (rel, stamp, entry["raw"], ordinal, entry["date"], entry["ai_todo"],
                      record.duration_sec, json.dumps(entry, ensure_ascii=False),
                      record.content, record.content.casefold(),
                      json.dumps(record.tasks, ensure_ascii=False)))
            known.pop(rel, None)
        db.executemany("DELETE FROM entries WHERE rel = ?", ((rel,) for rel in known))


def _discard() -> None:
    global _database, _root
    if _database is not None:
        _database.close()
    _database = None
    _root = None


def _query(root: Path, read_index, read_markdown):
    global _database, _root
    try:
        root = Path(root).resolve()
    except (OSError, RuntimeError):
        return read_markdown([])
    with _lock:
        try:
            if _database is None or root != _root:
                _discard()
                _database = _open()
                _root = root
            _sync(_database, root)
            return read_index(_database)
        except (sqlite3.Error, OSError):
            _discard()
            return read_markdown(_records(root))


def _entry(raw_entry: str, raw: int) -> dict:
    return {**json.loads(raw_entry), "raw": bool(raw)}


def list_entries(root: Path) -> list[dict]:
    """Записи в порядке журнала, от новых к старым."""
    return _query(root, lambda db: [
        _entry(*row) for row in
        db.execute("SELECT entry, raw FROM entries ORDER BY date DESC, ordinal")
    ], lambda records: [record.entry for record in records])


def ai_pending(root: Path) -> list[dict]:
    """Транскрипты, ожидающие продолжения ИИ-обработки."""
    return _query(root, lambda db: [
        _entry(*row) for row in
        db.execute("SELECT entry, raw FROM entries WHERE ai_todo ORDER BY date DESC, ordinal")
    ], lambda records: [record.entry for record in records if record.entry["ai_todo"]])


def _excerpt(content: str, needle: str) -> str:
    folded = content.casefold()
    position = folded.index(needle)
    # casefold может развернуть один символ в несколько, например ß в ss.
    if len(folded) != len(content):
        offset = 0
        for i, char in enumerate(content):
            offset += len(char.casefold())
            if offset > position:
                position = i
                break
    line_start = content.rfind("\n", 0, position) + 1
    line_end = content.find("\n", position + min(len(needle), 80))
    start = max(line_start, position - 36)
    end = min(len(content) if line_end == -1 else line_end, position + 94)
    excerpt = " ".join(content[start:end].split())
    return ("…" if start > line_start else "") + excerpt + ("…" if end == position + 94 else "")


def search_any(root: Path, queries: list[str]) -> list[dict]:
    """Записи, где есть хотя бы одно из написаний. Выдержка — по первому найденному."""
    found: dict[str, dict] = {}
    for query in queries:
        for entry in search(root, query):
            found.setdefault(entry["rel"], entry)
    return sorted(found.values(), key=lambda e: e["date"], reverse=True)


def search(root: Path, query: str) -> list[dict]:
    """Регистронезависимый поиск подстроки в записях и именах файлов."""
    needle = query.strip().casefold()
    if not needle:
        return list_entries(root)
    return _query(root, lambda db: [
        {**_entry(raw_entry, raw), "match": _excerpt(content, needle)}
        for raw_entry, raw, content in db.execute("""
            SELECT entry, raw, content FROM entries
            WHERE instr(folded, ?) > 0 ORDER BY date DESC, ordinal
        """, (needle,))
    ], lambda records: [
        {**record.entry, "match": _excerpt(record.content, needle)}
        for record in records if needle in record.content.casefold()
    ])


def _statistics(db: sqlite3.Connection) -> dict:
    count, duration_sec = db.execute(
        "SELECT count(*), coalesce(sum(duration_sec), 0) FROM entries"
    ).fetchone()
    return {"count": count, "duration_sec": duration_sec}


def _disk_statistics(records: list[_Record]) -> dict:
    return {"count": len(records), "duration_sec": sum(record.duration_sec for record in records)}


def _tasks(db: sqlite3.Connection) -> list[dict]:
    return [
        task for (raw,) in db.execute(
            "SELECT tasks FROM entries WHERE tasks != '[]' ORDER BY date DESC, ordinal"
        ) for task in json.loads(raw)
    ]


def _disk_tasks(records: list[_Record]) -> list[dict]:
    return [task for record in records for task in record.tasks]


def tasks(root: Path, project: str | None = None) -> list[dict]:
    result = _query(root, _tasks, _disk_tasks)
    if project is None:
        return result
    project = project.casefold()
    return [task for task in result if task["project"].casefold() == project]


def stats(root: Path) -> dict:
    return _query(root, _statistics, _disk_statistics)


def overview(root: Path) -> dict:
    """Статистика и задачи после одного обновления журнала."""
    return _query(root, lambda db: {**_statistics(db), "tasks": _tasks(db)},
                  lambda records: {**_disk_statistics(records), "tasks": _disk_tasks(records)})

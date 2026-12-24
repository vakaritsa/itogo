"""Убранные задачи: не выполнены и не отменены, а просто больше не нужны в списках.

Файлы встреч не меняются и галочка не ставится: программа не знает, сделано ли
дело. Список убранного хранится в профиле, вернуть можно всё сразу.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path

from .atomic import write_text
from .config import PROFILE

STORE = PROFILE / "task_archive.json"
_lock = threading.Lock()


def _read(store: Path) -> set[str]:
    try:
        data = json.loads(store.read_text(encoding="utf-8"))
        return {x for x in data.get("tasks", []) if isinstance(x, str)}
    except FileNotFoundError:
        return set()


def _seen(store: Path) -> set[str]:
    """Для показа. Нечитаемый файл только временно возвращает задачи в списки."""
    try:
        return _read(store)
    except (OSError, ValueError, AttributeError, TypeError):
        return set()


def _id(task: dict, sessions: dict) -> str:
    # имя файла меняется вместе с названием встречи, номер записи — нет
    # ключ задачи не видит знаков, а «+10 %» и «−10 %» — разные поручения
    text = sha256(task["text"].encode("utf-8")).hexdigest()[:16]
    return f"{sessions.get(task['rel']) or task['rel']}#{text}"


def _sessions(entries: list[dict]) -> dict:
    return {e["rel"]: e.get("session") for e in entries}


def mark(tasks: list[dict], entries: list[dict], store: Path | None = None) -> list[dict]:
    """Проставить archived каждой задаче."""
    hidden, sessions = _seen(Path(store or STORE)), _sessions(entries)
    for t in tasks:
        t["archived"] = not t["done"] and _id(t, sessions) in hidden
    return tasks


def stale(tasks: list[dict], days: int, now: datetime | None = None) -> list[dict]:
    """Открытые задачи из встреч старше days дней. Без понятной даты не трогаем."""
    edge = (now or datetime.now()).date() - timedelta(days=days)
    out = []
    for t in tasks:
        try:
            old = datetime.fromisoformat(t["date"][:10]).date() < edge
        except ValueError:
            continue
        if old and not t["done"]:
            out.append(t)
    return out


OLD_DAYS = 14


def put(tasks: list[dict], entries: list[dict], store: Path | None = None) -> int:
    """Убрать из списков. Прежний список не прочитался — ошибка, а не запись поверх."""
    store, sessions = Path(store or STORE), _sessions(entries)
    with _lock:
        hidden = _read(store)
        new = {_id(t, sessions) for t in tasks} - hidden
        if new:
            write_text(store, json.dumps({"tasks": sorted(hidden | new)}, ensure_ascii=False, indent=1))
    return len(new)


def restore(store: Path | None = None) -> int:
    store = Path(store or STORE)
    with _lock:
        count = len(_read(store))
        if count:
            write_text(store, json.dumps({"tasks": []}))
    return count

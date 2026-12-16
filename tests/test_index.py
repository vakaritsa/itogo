import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from transcriber import index, journal


NOTE = """---
title: "Статус проекта"
date: 2026-07-24 13:15
duration: 1h 03m
source_app: Zoom
project: "Альфа"
ai_todo: retry
---

## Задачи

- [ ] **Маша** — отправить письмо (до: пятницы)

## Разговор

**Маша** (0:00)

Лид обещал проверить ДОМЕН на 10% бюджета.
"""


def _note(root, name="звонок.md", text=NOTE):
    month = root / "2026-07"
    month.mkdir(parents=True, exist_ok=True)
    path = month / name
    path.write_text(text, encoding="utf-8")
    return path


def test_index_reuses_notes_and_tracks_edits_moves_and_deletions(tmp_path, monkeypatch):
    path = _note(tmp_path)
    reads = []
    read_text = Path.read_text

    def track_read(self, *args, **kwargs):
        reads.append(self)
        return read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", track_read)
    expected = journal.list_entries(tmp_path)
    assert len(expected) == 1
    assert index.list_entries(tmp_path) == expected
    assert index.search(tmp_path, "домен")[0]["match"] == "Лид обещал проверить ДОМЕН на 10% бюджета."
    assert index.search(tmp_path, "10%")[0]["rel"] == expected[0]["rel"]
    assert index.search(tmp_path, "_")[0]["rel"] == expected[0]["rel"]
    assert index.search(tmp_path, "нет такого текста") == []
    assert index.ai_pending(tmp_path) == expected
    assert reads == [path]

    raw = path.parent / "_raw" / path.name
    raw.parent.mkdir()
    raw.write_text("Исходник не участвует в поиске", encoding="utf-8")
    assert index.list_entries(tmp_path)[0]["raw"]
    assert index.search(tmp_path, "не участвует") == []
    assert reads == [path]

    path.write_text(NOTE.replace("ДОМЕН", "БАЗА").replace("ai_todo: retry\n", ""), encoding="utf-8")
    assert index.ai_pending(tmp_path) == []
    assert index.search(tmp_path, "домен") == []
    assert index.search(tmp_path, "база")
    assert reads == [path, path]

    new = path.rename(path.with_name("новое имя.md"))
    assert index.list_entries(tmp_path)[0]["rel"] == "2026-07/новое имя.md"
    assert index.search(tmp_path, "новое ИМЯ")
    assert index.search(tmp_path, "звонок") == []
    new.unlink()
    assert index.list_entries(tmp_path) == []
    assert index.search(tmp_path, "база") == []
    assert list(tmp_path.iterdir()) == [path.parent]
    assert list(path.parent.iterdir()) == [raw.parent]


def test_file_replaced_with_same_mtime_and_size(tmp_path):
    path = _note(tmp_path)
    assert index.search(tmp_path, "домен")
    before = path.stat()
    replacement = path.with_suffix(".tmp")
    replacement.write_text(NOTE.replace("ДОМЕН", "АРХИВ"), encoding="utf-8")
    os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
    replacement.replace(path)
    assert index.search(tmp_path, "архив")
    assert index.search(tmp_path, "домен") == []


def test_overview_reads_project_task_status_and_duration(tmp_path):
    _note(tmp_path)
    _note(tmp_path, "планёрка.md", NOTE.replace("2026-07-24", "2026-07-20")
          .replace("1h 03m", "29s").replace("Альфа", "Бета").replace("[ ]", "[x]"))

    overview = index.overview(tmp_path)
    assert overview["count"] == 2
    assert overview["duration_sec"] == 3809
    task, earlier = overview["tasks"]
    assert task == {
        "index": 0, "title": "Статус проекта", "date": "2026-07-24 13:15",
        "rel": "2026-07/звонок.md", "project": "Альфа", "key": task["key"],
        "text": "**Маша** — отправить письмо (до: пятницы)",
        "who": "Маша", "what": "отправить письмо", "due": "пятницы", "done": False,
    }
    assert earlier["project"] == "Бета"
    assert earlier["done"]
    assert index.tasks(tmp_path, "АЛЬФА") == [task]
    assert [entry["task_keys"] for entry in index.list_entries(tmp_path)] == [
        [task["key"]], [earlier["key"]],
    ]


def test_concurrent_queries_and_fallback_match_the_index(tmp_path, monkeypatch):
    _note(tmp_path)
    (tmp_path / "2026-07" / "повреждён.md").write_bytes(b"\xff")
    with ThreadPoolExecutor(max_workers=4) as threads:
        results = list(threads.map(lambda _: index.overview(tmp_path), range(12)))
    assert all(result == results[0] for result in results)
    assert results[0]["count"] == 1
    matches = index.search(tmp_path, "ДОМЕН")
    todo = index.ai_pending(tmp_path)

    def sqlite_unavailable():
        raise sqlite3.OperationalError("невозможно открыть индекс")

    monkeypatch.setattr(index, "_open", sqlite_unavailable)
    assert index.list_entries(tmp_path / "missing") == []
    assert index.overview(tmp_path) == results[0]
    assert index.search(tmp_path, "домен") == matches
    assert index.ai_pending(tmp_path) == todo

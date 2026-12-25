"""История живого перевода и диктовок. Лежит только на этом компьютере.

Живой перевод дописывается построчно (JSONL): сбой или выключение компьютера
не стирают уже услышанное. Диктовки — один файл, последние двести.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path

from .i18n import tr
from .atomic import write_text

KEEP_SAID = 200
_ID = re.compile(r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d(?:-\d+)?")


def folder(cfg) -> Path:
    return cfg.always_on.root / "history"


def _rows(path: Path, strict: bool = False) -> list[dict]:
    """Строки файла; оборванная последняя запись не мешает прочитать остальное.

    strict — перед перезаписью: файл, который сейчас не читается, нельзя принять за пустой.
    """
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                try:
                    row = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    out.append(row)
    except FileNotFoundError:
        pass
    except OSError:
        if strict:
            raise
    return out


# --- живой перевод ---
class LiveLog:
    """Один включённый перевод. Файл появляется с первой репликой."""

    def __init__(self, root: Path, now=datetime.now):
        self.root, self.now = Path(root), now
        self.path: Path | None = None
        self.lock = threading.Lock()

    def add(self, lines) -> None:
        rows = [{"id": x.id, "at": round(x.at), "text": x.text, "ru": x.ru} for x in lines]
        if not rows:
            return
        with self.lock:
            try:
                if self.path is None:
                    self.path = self._create()
                # r+ не создаёт файл заново, если его удалили из истории, пока перевод идёт
                with open(self.path, "r+", encoding="utf-8") as f:
                    f.seek(0, 2)
                    f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
            except FileNotFoundError:
                pass
            except OSError as exc:               # история не должна мешать переводу
                logging.warning("история перевода: %s", type(exc).__name__)

    def _create(self) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        stem, n = self.now().strftime("%Y-%m-%d_%H-%M-%S"), 1
        while True:
            path = self.root / (f"{stem}.jsonl" if n == 1 else f"{stem}-{n}.jsonl")
            try:
                open(path, "x").close()
                return path
            except FileExistsError:
                n += 1


def _live_file(cfg, id: str) -> Path | None:
    if not isinstance(id, str) or not _ID.fullmatch(id):
        return None
    path = folder(cfg) / "live" / f"{id}.jsonl"
    return path if path.is_file() else None


def read_live(cfg, id: str) -> dict | None:
    path = _live_file(cfg, id)
    if path is None:
        return None
    lines: dict[int, dict] = {}
    for row in _rows(path):                      # перевод мог прийти позже: верна последняя запись
        if isinstance(row.get("id"), int) and isinstance(row.get("text"), str):
            old = lines.get(row["id"], {})
            at = row.get("at")
            lines[row["id"]] = {"id": row["id"], "at": at if isinstance(at, (int, float)) else 0,
                                "text": row["text"], "ru": str(row.get("ru") or old.get("ru", ""))}
    day, clock = id.split("_")
    return {"id": id, "date": f"{day} {clock[:5].replace('-', ':')}",
            "lines": [lines[k] for k in sorted(lines)]}


def list_live(cfg) -> list[dict]:
    try:
        ids = sorted((p.stem for p in (folder(cfg) / "live").glob("*.jsonl")), reverse=True)
    except OSError:
        return []
    out = []
    for id in ids:
        got = read_live(cfg, id)
        if got and got["lines"]:
            first = got["lines"][0]
            out.append({"id": id, "date": got["date"], "count": len(got["lines"]),
                        "seconds": got["lines"][-1]["at"], "preview": (first["ru"] or first["text"])[:160]})
    return out


def live_markdown(got: dict) -> str:
    """Тот же вид, что у встречи: из него собираются текст и Word."""
    turns = "".join(f"\n**Собеседник** ({x['at'] // 60:.0f}:{x['at'] % 60:02.0f})\n\n"
                    f"{x['text']}{' — ' + x['ru'] if x['ru'] else ''}\n" for x in got["lines"])
    return f"---\ntitle: {tr('Живой перевод')}\ndate: {got['date']}\n---\n{turns}"


def delete_live(cfg, id: str) -> bool:
    path = _live_file(cfg, id)
    if path is None:
        return False
    path.unlink(missing_ok=True)
    return True


# --- диктовки ---
class Said:
    """Последние диктовки, новые впереди."""

    def __init__(self, path: Path):
        self.path, self.lock = Path(path), threading.Lock()

    def items(self) -> list[dict]:
        with self.lock:
            return self._read()

    def _read(self, strict: bool = False) -> list[dict]:
        return [r for r in _rows(self.path, strict) if isinstance(r.get("text"), str) and isinstance(r.get("id"), str)]

    def _write(self, rows) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_text(self.path, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))

    def add(self, text: str) -> str:
        """Записать до вставки: если поле не приняло текст, он уже здесь."""
        row = {"id": uuid.uuid4().hex, "at": datetime.now().strftime("%Y-%m-%d %H:%M"),
               "text": text, "inserted": False}
        try:
            with self.lock:
                self._write([row, *self._read(True)][:KEEP_SAID])
        except OSError as exc:
            logging.warning("история диктовок: %s", type(exc).__name__)
            return ""
        return row["id"]

    def inserted(self, id: str) -> None:
        try:
            with self.lock:
                rows = self._read(True)
                for row in rows:
                    if row["id"] == id:
                        row["inserted"] = True
                        self._write(rows)
                        return
        except OSError as exc:
            logging.warning("история диктовок: %s", type(exc).__name__)

    def delete(self, id: str) -> None:
        with self.lock:
            self._write([r for r in self._read(True) if r["id"] != id])

    def clear(self) -> None:
        with self.lock:
            self.path.unlink(missing_ok=True)

"""Чекбоксы итогов встречи и сопоставление задач при повторной обработке."""
from __future__ import annotations

import re
from collections import Counter
from hashlib import sha256

_CHECKBOX = re.compile(r"- \[([ x])\] (.*)")
_TURN_START = re.compile(r"\*\*.+?\*\* \([\d:]+\)\s*$")
_OWNER = re.compile(r"^\*\*(.+?)\*\*\s+[—–-]\s+")
_DUE = re.compile(r"\s+\(до:\s*(.*?)\)\s*$", re.I)
_STOP_WORDS = set("а в во для из и к ко на над о об от по под с со у".split())
_ACTION_EQUIVALENTS = {
    "выслать": "отправить", "переслать": "отправить", "направить": "отправить",
    "созвониться": "позвонить", "перезвонить": "позвонить",
}


def _checkboxes(md: str):
    offset, section = 0, False
    head_end = md.find("\n---", 3) + 4 if md.startswith("---") else 0
    for line in md.splitlines(keepends=True):
        value = line.rstrip("\r\n")
        if offset >= head_end:
            if value == "## Разговор" or _TURN_START.fullmatch(value):
                break
            if value.startswith("## "):
                section = True
            match = _CHECKBOX.fullmatch(value) if section else None
            if match:
                yield offset + match.start(1), match[1] == "x", match[2]
        offset += len(line)


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.casefold().replace("ё", "е"))


def _identity(task: dict) -> tuple[str, str, str]:
    return tuple(" ".join(_words(task[k])) for k in ("who", "what", "due"))


def _key(task: dict) -> str:
    return sha256("\0".join(_identity(task)).encode("utf-8")).hexdigest()[:24]


def read_tasks(md: str) -> list[dict]:
    """Видимые чекбоксы по порядку, с index, key, text, who, what, due и done."""
    out = []
    for index, (_, done, text) in enumerate(_checkboxes(md)):
        owner = _OWNER.match(text)
        body = text[owner.end():] if owner else text
        due = _DUE.search(body)
        task = {"index": index, "text": text, "done": done,
                "who": owner[1] if owner else "",
                "what": (body[:due.start()] if due else body).strip(),
                "due": due[1] if due else ""}
        task["key"] = _key(task)
        out.append(task)
    return out


def check_task(md: str, index: int, done: bool, *, key: str | None = None) -> str:
    """Меняет чекбокс, проверяя задачу по ключу, если его прислал интерфейс."""
    marks = list(_checkboxes(md))
    if key is not None:
        candidates = [t["index"] for t in read_tasks(md) if t["key"] == key]
        if len(candidates) == 1:
            index = candidates[0]
        elif index not in candidates:
            raise ValueError(key)
    if not 0 <= index < len(marks):
        raise ValueError(index)
    pos = marks[index][0]
    return md[:pos] + ("x" if done else " ") + md[pos + 1:]


def task_line(task: dict) -> str:
    """Строка для журнала, Obsidian и экспорта."""
    mark = "x" if task.get("done") else " "
    who = f"**{task['who']}** — " if task["who"] else ""
    due = f" (до: {task['due']})" if task["due"] else ""
    return f"- [{mark}] {who}{task['what']}{due}"


def _equivalent(old: dict, new: dict) -> bool:
    old_who, old_what, old_due = _identity(old)
    new_who, new_what, new_due = _identity(new)
    if old_who != new_who or old_due != new_due:
        return False

    # Похожие формулировки могут различаться получателем или суммой.
    # Разрешаем только перестановки, известные синонимы и служебные слова.
    def terms(text):
        return Counter(_ACTION_EQUIVALENTS.get(w, w) for w in text.split() if w not in _STOP_WORDS)

    return old_what == new_what or bool(terms(old_what)) and terms(old_what) == terms(new_what)


def _unique(tasks: list[dict]) -> list[dict]:
    out = {}
    for task in tasks:
        key = _identity(task)
        if key not in out or task.get("done"):
            out[key] = task
    return list(out.values())


def merge_tasks(previous: list[dict], generated: list[dict], *, incomplete: bool = False) -> list[dict]:
    """Сохраняет выполненные поручения, не приписывая галочку другой задаче."""
    old, new = _unique(previous), []
    for task in _unique(generated):
        if not any(_equivalent(task, item) for item in new):
            new.append(task)
    out, used = [], set()
    for task in new:
        matches = [i for i, item in enumerate(old) if _equivalent(item, task)]
        exact = next((i for i in matches if _identity(old[i]) == _identity(task)), None)
        chosen = exact if exact is not None else matches[0] if len(matches) == 1 else None
        if chosen is not None:
            used.add(chosen)
            if old[chosen]["done"]:
                task = old[chosen]
        out.append(task)
    out.extend(task for i, task in enumerate(old) if i not in used and (task["done"] or incomplete))
    return out

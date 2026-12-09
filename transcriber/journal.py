"""Чтение подшитых транскриптов из папки вывода для веб-журнала."""
from __future__ import annotations

import re
from pathlib import Path


def _split_frontmatter(text: str) -> str:
    if not text.startswith("---"):
        return ""
    end = text.find("\n---", 3)
    return text[3:end] if end != -1 else ""


def _parse_list(value: str) -> list[str]:
    # ["[[Вы]]", "[[Спикер 1]]"] → ["Вы", "Спикер 1"]
    items = re.findall(r'"?\[\[([^\]]+)\]\]"?', value)
    if items:
        return items
    inner = value.strip().strip("[]").strip()
    return [p.strip().strip('"') for p in inner.split(",") if p.strip()]


def parse_frontmatter(text: str) -> dict:
    """Разбирает YAML-шапку в словарь. Списки и пустые значения поддержаны."""
    out: dict = {}
    for line in _split_frontmatter(text).splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if not key:
            continue
        if key in ("participants", "tags"):
            out[key] = _parse_list(value)
        elif key == "title":
            out[key] = value.strip('"')
        else:
            out[key] = value
    return out


TITLE_MAX = 90


def clean_title(text: str) -> str:
    """Одна строка без символов, которые сломают YAML-шапку."""
    text = re.sub(r"\s+", " ", str(text)).replace('"', "").replace("\\", "/").strip(" .")
    return text[:TITLE_MAX].strip()


def set_title(md: str, title: str) -> str:
    """Записывает название в шапку транскрипта (или меняет его)."""
    line = f'title: "{clean_title(title)}"'
    end = md.find("\n---", 3)
    if not md.startswith("---") or end == -1:
        return md
    head = [x for x in md[4:end].splitlines() if not x.startswith("title:")]
    return "\n".join(["---", line, *head]) + md[end:]


def rename_everywhere(path: Path, old: str, new: str) -> None:
    """Подписать участника в транскрипте и в его исходнике."""
    for p in (Path(path), Path(path).parent / "_raw" / Path(path).name):
        if p.exists():
            try:
                p.write_text(rename_speaker(p.read_text(encoding="utf-8"), old, new),
                             encoding="utf-8")
            except RenameError:
                pass


def check_task(md: str, index: int, done: bool) -> str:
    """Отметить задачу номер index выполненной — тот же флажок видит Obsidian."""
    marks = list(re.finditer(r"^- \[[ x]\] ", md, re.M))
    if not 0 <= index < len(marks):
        raise ValueError(index)
    m = marks[index]
    return md[:m.start()] + ("- [x] " if done else "- [ ] ") + md[m.end():]


def rename_file(path: Path) -> Path:
    """Имя файла по шапке: «2026-12-07 10-07 Zoom - Цены на кабель.md».

    Исходник в _raw переезжает следом. Не вышло (файл открыт) — имя прежнее,
    название всё равно видно в журнале.
    """
    path = Path(path)
    fm = parse_frontmatter(path.read_text(encoding="utf-8"))
    title, date = fm.get("title", ""), fm.get("date", "").replace(":", "-")
    if not title or not date:
        return path
    parts = [f"{date} {fm.get('source_app', '')}".strip(), title]
    stem = re.sub(r'[<>:"/\\|?*]', "-", " - ".join(parts)).strip(" .")
    new, n = path.with_name(f"{stem}.md"), 2
    while new != path and (new.exists() or (new.parent / "_raw" / new.name).exists()):
        new, n = path.with_name(f"{stem} ({n}).md"), n + 1
    if new == path:
        return path
    raw = path.parent / "_raw" / path.name
    try:
        path.rename(new)
    except OSError:
        return path
    try:
        if raw.exists():
            raw.rename(raw.with_name(new.name))
    except OSError:
        new.rename(path)                 # пара файлов должна остаться парой
        return path
    return new


def _turns(text: str) -> list[list]:
    """[говорящий, секунда начала, знаков] — для ленты разговора."""
    out: list[list] = []
    for line in text.splitlines():
        m = re.match(r"^\*\*(.+?)\*\* \(([\d:]+)\)\s*$", line)
        if m:
            sec = 0
            for x in m[2].split(":"):
                sec = sec * 60 + int(x)
            out.append([m[1], sec, 0])
        elif out and line.strip():
            out[-1][2] += len(line)
    return out


def _preview(text: str) -> str:
    """Начало первой реплики: подпись для коротких записей без названия."""
    m = re.search(r"^\*\*.+?\*\* \([\d:]+\)\s*\n+(.+)$", text, re.M)
    return m[1][:80] if m else ""


def list_entries(output_dir: Path) -> list[dict]:
    """Все подшитые транскрипты, новые сверху."""
    output_dir = Path(output_dir)
    if not output_dir.exists():
        return []
    entries: list[dict] = []
    for md in output_dir.glob("*/*.md"):
        try:
            text = md.read_text(encoding="utf-8")
            fm = parse_frontmatter(text)
        except OSError:
            continue
        entries.append({
            "name": md.stem,
            "rel": f"{md.parent.name}/{md.name}",
            "title": fm.get("title", ""),
            "topic": fm.get("topic", "").strip('"'),
            "ai_todo": bool(fm.get("ai_todo")),
            "preview": _preview(text),
            "turns": _turns(text),
            "date": fm.get("date", ""),
            "duration": fm.get("duration", ""),
            "source_app": fm.get("source_app", ""),
            "participants": fm.get("participants", []),
            "ai": fm.get("ai", ""),
            "raw": (md.parent / "_raw" / md.name).exists(),
        })
    entries.sort(key=lambda e: e["date"], reverse=True)
    return entries


def read_entry(output_dir: Path, rel: str) -> str | None:
    """Текст одного транскрипта. None, если путь выходит за папку вывода."""
    output_dir = Path(output_dir).resolve()
    target = (output_dir / rel).resolve()
    if output_dir not in target.parents:
        return None
    if not target.exists():
        return None
    return target.read_text(encoding="utf-8")


def resolve_entry(output_dir: Path, rel: str) -> Path | None:
    """Путь к транскрипту внутри папки вывода или None (выход за папку, нет файла)."""
    output_dir = Path(output_dir).resolve()
    target = (output_dir / rel).resolve()
    if output_dir not in target.parents or target.suffix != ".md":
        return None
    return target if target.exists() else None


_SPEAKER_LINE = re.compile(r"^\*\*(.+?)\*\* \(\d", re.M)


def speakers(text: str) -> list[str]:
    """Подписи говорящих в порядке появления."""
    out: list[str] = []
    for m in _SPEAKER_LINE.finditer(text):
        if m.group(1) not in out:
            out.append(m.group(1))
    return out


class RenameError(ValueError):
    """Новое имя непригодно."""


def rename_speaker(text: str, old: str, new: str) -> str:
    """«Спикер 1» → «Анна» в репликах и в участниках (ссылки Obsidian)."""
    new = new.strip()
    if not new or any(c in new for c in "*[]\n\r|#"):
        raise RenameError("Имя не должно быть пустым и содержать * [ ] | #")
    if old not in speakers(text):
        raise RenameError(f"В транскрипте нет «{old}»")
    text = re.sub(rf"^\*\*{re.escape(old)}\*\* \(", f"**{new}** (", text, flags=re.M)
    # и в итогах: «**Спикер 4** — связаться с брокером»; «Спикер 1» не задевает «Спикер 10»
    head, sep, talk = text.partition("\n## Разговор")
    if sep:                                  # без итогов трогать нечего
        head = re.sub(rf"(?<![\w-]){re.escape(old)}(?![\w-])", lambda m: new, head)
        text = head + sep + talk
    text = text.replace(f"[[{old}]]", f"[[{new}]]")

    # два спикера могли слиться в одного — убираем повтор в участниках
    def dedupe(m: re.Match) -> str:
        seen: list[str] = []
        for p in re.findall(r'"\[\[[^\]]+\]\]"', m.group(1)):
            if p not in seen:
                seen.append(p)
        return f"participants: [{', '.join(seen)}]"
    return re.sub(r"^participants: \[(.*)\]$", dedupe, text, count=1, flags=re.M)

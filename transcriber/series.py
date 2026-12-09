"""Регулярные созвоны: планёрка в 10:00 с теми же людьми — одно и то же название.

Серия — время начала и состав участников. Встреча относится к серии, если
началась в пределах получаса от её времени и в ней есть хотя бы половина
постоянных участников. Серии хранятся в series.json в папке программы.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from .config import ROOT
from .journal import clean_title, list_entries, rename_file, set_title
from .voices import is_unnamed

STORE = ROOT / "series.json"
NEAR_MIN = 30
SAME_PEOPLE = 0.5
MIN_DAYS = 3                 # столько разных дней, чтобы назвать это привычкой
LOOK_BACK_DAYS = 21
DAYS = "понедельникам вторникам средам четвергам пятницам субботам воскресеньям".split()


def _read(store: Path) -> dict:
    try:
        data = json.loads(Path(store).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(store: Path, data: dict) -> None:
    Path(store).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def people(entry: dict) -> set[str]:
    return {p for p in entry.get("participants") or [] if p != "Вы" and not is_unnamed(p)}


def _when(entry: dict) -> datetime | None:
    try:
        return datetime.strptime(entry.get("date", ""), "%Y-%m-%d %H:%M")
    except ValueError:
        return None


def _minutes(t: datetime) -> int:
    return t.hour * 60 + t.minute


def _alike(a: dict, b: dict) -> bool:
    ta, tb = _when(a), _when(b)
    if not ta or not tb or abs(_minutes(ta) - _minutes(tb)) > NEAR_MIN:
        return False
    pa, pb = people(a), people(b)
    return bool(pa and pb) and len(pa & pb) >= SAME_PEOPLE * min(len(pa), len(pb))


def matching(entry: dict, store: Path = None) -> dict | None:
    """Названная серия, к которой относится встреча."""
    t = _when(entry)
    if t is None:
        return None
    for s in _read(store or STORE).get("named", []):
        core = set(s["people"])
        if (abs(_minutes(t) - s["minute"]) <= NEAR_MIN and core
                and len(people(entry) & core) >= SAME_PEOPLE * len(core)):
            return s
    return None


def _days_text(days: list[datetime]) -> str:
    weekdays = sorted({d.weekday() for d in days})
    if len(weekdays) == 1:
        return "по " + DAYS[weekdays[0]]
    return "каждый день" if set(weekdays) <= set(range(5)) or len(weekdays) >= 5 else "регулярно"


def suggest(entry: dict, entries: list[dict], store: Path = None) -> dict | None:
    """Предложить назвать серию: встреча повторяется в это время с этими людьми."""
    data = _read(store or STORE)
    t = _when(entry)
    if t is None or matching(entry, store) or not people(entry):
        return None
    same = [e for e in entries if _alike(entry, e) and _when(e)
            and abs((t - _when(e)).days) <= LOOK_BACK_DAYS]
    days = sorted({_when(e).date(): _when(e) for e in same + [entry]}.values())
    key = f"{_minutes(t) // NEAR_MIN}:{','.join(sorted(people(entry)))}"
    if len(days) < MIN_DAYS or key in data.get("ignored", []):
        return None
    minute = round(sum(map(_minutes, days)) / len(days))
    core = [p for p in sorted(people(entry))
            if sum(p in people(e) for e in same) >= len(same) / 2]
    return {"key": key, "time": f"{minute // 60}:{minute % 60:02d}", "minute": minute,
            "days": _days_text(days), "people": core or sorted(people(entry)),
            "count": len(days)}


def name(entry: dict, entries: list[dict], title: str, root: Path,
         store: Path = None) -> list[str]:
    """Назвать серию и все её встречи. Возвращает новые пути встреч (rel)."""
    store = store or STORE
    s = suggest(entry, entries, store)
    title = clean_title(title)
    if not s or not title:
        return []
    data = _read(store)
    data.setdefault("named", []).append({"name": title, "minute": s["minute"],
                                        "people": s["people"]})
    _write(store, data)
    moved = []
    for e in entries:
        if matching(e, store) and e.get("title") != title:
            moved.append(apply(Path(root) / e["rel"], title))
    return moved


def ignore(key: str, store: Path = None) -> None:
    store = store or STORE
    data = _read(store)
    data.setdefault("ignored", []).append(key)
    _write(store, data)


def apply(path: Path, title: str) -> str:
    """Название серии встрече; её собственная тема остаётся подзаголовком."""
    from .journal import parse_frontmatter

    md = Path(path).read_text(encoding="utf-8")
    topic = parse_frontmatter(md).get("title", "")
    if topic and topic != title:
        md = md.replace("\n---", f'\ntopic: "{clean_title(topic)}"\n---', 1)
    Path(path).write_text(set_title(md, title), encoding="utf-8")
    new = rename_file(Path(path))
    return f"{new.parent.name}/{new.name}"


def after_meeting(path: Path, root: Path, store: Path = None) -> Path:
    """Новая встреча названной серии сразу получает её название."""
    root = Path(root)
    rel = Path(path).resolve().relative_to(root.resolve()).as_posix()
    entry = next((e for e in list_entries(root) if e["rel"] == rel), None)
    s = entry and matching(entry, store)
    if not s or entry.get("title") == s["name"]:
        return Path(path)
    return root / apply(path, s["name"])

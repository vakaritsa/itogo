"""Подготовка к созвону: что решили и что осталось открытым с этим человеком или проектом.

Собирается из готовых встреч на этом компьютере, без запросов к ИИ.
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from .series import people

LAST = 3
OPEN_DAYS = 14                   # старше — скорее забытое, чем повестка
SHOW = 10
TERMS = 40                       # строк с ценами и условиями на экране
_TERM = re.compile(r"срок|поставк|гаранти|предоплат|постоплат|отсроч|оплат|изготов|рассроч", re.I)


def subjects(entries: list[dict]) -> dict:
    """О чём можно спросить: проекты и названные собеседники, частые первыми."""
    projects = Counter(e["project"] for e in entries if e["project"])
    names = Counter(p for e in entries for p in people(e) if not p.startswith("Спикер "))
    return {"projects": [p for p, _ in projects.most_common()], "people": [p for p, _ in names.most_common()]}


def _matches(entry: dict, project: str, person: str) -> bool:
    return (bool(project or person) and (not project or entry["project"].casefold() == project.casefold())
            and (not person or person in people(entry)))


def _age(entry: dict, newest: dict) -> int:
    from datetime import datetime

    try:
        a, b = (datetime.fromisoformat(e["date"][:10]) for e in (entry, newest))
    except ValueError:
        return 0
    return (b - a).days


def terms(found: list[dict], read) -> list[dict]:
    """Строки итогов с деньгами, процентами и сроками оплаты или поставки, свежие первыми.

    Одинаковые ли это комплектации, по итогам не узнать. Поэтому программа ставит
    условия рядом и не говорит, что цена изменилась.
    """
    from .figures import extract
    from .share import collect

    out = []
    for e in found:
        seen: list[tuple[frozenset, set]] = []
        parts = dict(collect(read(e["rel"]) or "", ["Кратко", "Решения", "Задачи"])["sections"])
        for name in ("Решения", "Кратко", "Задачи"):
            for line in parts.get(name, []):
                figures = [f for f in extract([("", "", line)])
                           if f["kind"] in ("money", "percent") or f["kind"] == "time" and _TERM.search(line)]
                key = frozenset(" ".join(f["figure"].casefold().split()) for f in figures)
                rest = line
                for f in figures:
                    rest = rest.replace(f["figure"], " ")
                about = {w[:5].casefold() for w in re.findall(r"[^\W\d_]{5,}", rest)}
                # то же число о том же предмете; «скидка 30 %» и «предоплата 30 %» — разное
                if not key or any(key == k and len(about & a) * 2 > min(len(about), len(a)) for k, a in seen):
                    continue
                seen.append((key, about))
                out.append({**{k: e[k] for k in ("rel", "title", "date")}, "section": name, "line": line,
                            "figures": [f["figure"] for f in figures]})
    return out


def build(entries: list[dict], tasks: list[dict], read, *, project: str = "", person: str = "") -> dict:
    from .share import collect

    found = sorted((e for e in entries if _matches(e, project, person)), key=lambda e: e["date"], reverse=True)
    meetings = []
    for e in found[:LAST]:
        md = read(e["rel"]) or ""
        sections = dict(collect(md, ["Кратко", "Решения"])["sections"])
        meetings.append({**{k: e[k] for k in ("rel", "title", "date", "project")},
                         "summary": sections.get("Кратко", []), "decisions": sections.get("Решения", [])})
    recent = {e["rel"] for e in found if _age(e, found[0]) <= OPEN_DAYS}
    mine, theirs, nobody, seen = [], [], [], set()
    for t in sorted((t for t in tasks if t["rel"] in recent and not t["done"]), key=lambda t: t["date"], reverse=True):
        key = (t["who"].casefold(), " ".join(t["what"].casefold().split()))
        if key in seen:
            continue
        seen.add(key)
        row = {k: t[k] for k in ("rel", "index", "who", "what", "due", "date", "title")}
        if t["who"].casefold() == "вы":
            mine.append(row)
        elif not t["who"]:
            nobody.append(row)
        elif not person or person.casefold() in t["who"].casefold():
            theirs.append(row)
    conditions = terms(found, read)
    return {"count": len(found), "terms": conditions[:TERMS], "terms_more": max(0, len(conditions) - TERMS), "meetings": meetings, "mine": mine[:SHOW], "theirs": theirs[:SHOW],
            "nobody": nobody[:SHOW],
            "more": max(0, len(mine) - SHOW) + max(0, len(theirs) - SHOW) + max(0, len(nobody) - SHOW)}


def for_call(root: Path, project: str = "", person: str = "") -> dict:
    from . import index, task_archive
    from .journal import resolve_entry

    def read(rel):
        path = resolve_entry(root, rel)
        try:
            return path.read_text(encoding="utf-8") if path else None
        except OSError:
            return None
    entries = index.list_entries(root)
    tasks = [t for t in task_archive.mark(index.tasks(root), entries) if not t["archived"]]
    return {**subjects(entries), **build(entries, tasks, read, project=project, person=person)}

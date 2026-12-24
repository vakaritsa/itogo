"""Markdown с YAML-шапкой и [[ссылками]] под граф Obsidian."""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from ..merge import MIC_SPEAKER, Line, fmt_ts


def labels(lines: list[Line]) -> dict[str, str]:
    """Дорожка микрофона — всегда «Вы»; остальные нумеруются по появлению."""
    mapping: dict[str, str] = {}
    n = 0
    for ln in lines:
        if ln.speaker in mapping:
            continue
        if ln.speaker == MIC_SPEAKER:
            mapping[ln.speaker] = "Вы"
        else:
            n += 1
            mapping[ln.speaker] = f"Спикер {n}"
    return mapping


def _fmt_duration(seconds: float) -> str:
    """Человеческая длительность: 45s / 12m / 1h 03m."""
    total = int(seconds)
    if total < 60:
        return f"{total}s"
    h, rem = divmod(total, 3600)
    m = rem // 60
    return f"{h}h {m:02d}m" if h else f"{m}m"


def render(lines: list[Line], started: datetime, duration_sec: float,
           source_app: str | None, engine: str, session: str = "",
           *, queue_id: str | None = None, private: bool = False) -> str:
    mapping = labels(lines)
    order, seen = [], set()
    for ln in lines:
        lbl = mapping[ln.speaker]
        if lbl not in seen:
            seen.add(lbl)
            order.append(lbl)
    participants = ", ".join(f'"[[{p}]]"' for p in order)

    out = [
        "---",
        f"date: {started.strftime('%Y-%m-%d %H:%M')}",
        f"duration: {_fmt_duration(duration_sec)}",
        f"duration_sec: {max(0, round(duration_sec))}",
        f"source_app: {source_app or ''}",
        f"participants: [{participants}]",
        "project:",
        "tags: [встреча]",
        f"engine: {engine}",
        *([f"session: {session}"] if session else []),
        *([f"queue_id: {queue_id}"] if queue_id else []),
        *(["private: true"] if private else []),
        "---",
        "",
    ]
    if not lines:
        out.append("> _Речь не распознана: на записи тишина или неразборчивый шум._")
    for ln in lines:
        out.append(f"**{mapping[ln.speaker]}** ({fmt_ts(ln.start)})")
        out.append("")
        out.append(ln.text)
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def _safe(part: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "-", part).strip()


SOURCE_MAX = 80             # имя импортированного файла может не влезть в предел Windows


def target_path(root: Path, started: datetime, source_app: str | None) -> Path:
    folder = Path(root) / started.strftime("%Y-%m")
    folder.mkdir(parents=True, exist_ok=True)
    stem = started.strftime("%Y-%m-%d %H-%M")
    if source_app:
        stem = f"{stem} {_safe(source_app)[:SOURCE_MAX].rstrip()}"
    p = folder / f"{stem}.md"
    n = 2
    # занятый исходник в _raw — чужой разговор: ИИ-обработка взяла бы текст из него
    while p.exists() or (folder / "_raw" / p.name).exists():
        p = folder / f"{stem} ({n}).md"
        n += 1
    return p

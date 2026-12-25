"""«Поделиться»: разбор встречи обычным текстом или документом Word.

Word собирается вручную (это zip с XML), чтобы не тянуть зависимость ради
заголовков, абзацев и списков.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from .i18n import label, tr
from .journal import parse_frontmatter, speakers

PARTS = ("Кратко", "Решения", "Задачи", "Разговор")
_TURN = re.compile(r"^\*\*(.+?)\*\* \(([\d:]+)\)\s*$")


MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря"


def _date(text: str) -> str:
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)(?: (\d\d:\d\d))?", text)
    if not m or not 1 <= int(m[2]) <= 12:
        return text
    day = f"{int(m[3])} {tr(MONTHS).split()[int(m[2]) - 1]} {m[1]}"
    return f"{day}, {m[4]}" if m[4] else day


def _duration(text: str) -> str:
    units = {"h": "ч", "m": "мин", "s": "с"}
    return re.sub(r"0?(\d+)([hms])", lambda m: f"{m[1]} {tr(units[m[2]])}", text)


def collect(md: str, parts, hide=None) -> dict:
    """Транскрипт → заголовок, подпись и выбранные разделы [(название, строки)].

    hide — регулярка: строки и реплики, где она нашлась, в результат не попадут.
    """
    fm = parse_frontmatter(md)
    head, closed, rest = md.partition("\n---")
    body = rest if md.startswith("---") and closed else md
    found: dict[str, list[str]] = {p: [] for p in PARTS}
    task_done = []
    section, in_turns = None, False
    for line in body.splitlines():
        turn = _TURN.match(line)
        if turn:
            in_turns = True
            found["Разговор"].append(f"{turn[1]} ({turn[2]}): ")
        elif in_turns:
            if line.strip():
                found["Разговор"][-1] += line.strip() + " "
        elif line.startswith("## "):
            section = line[3:].strip()
        elif line.startswith("- ") and section in found:
            item = re.sub(r"^- (\[[ x]\] )?", "", line).replace("**", "")
            found[section].append(item)
            if section == "Задачи":
                task_done.append(line.startswith("- [x] "))
    if hide is not None:
        task_done = [done for done, line in zip(task_done, found["Задачи"]) if not hide.search(line)]
        found = {p: [x for x in lines if not hide.search(x)] for p, lines in found.items()}
    title = fm.get("title") or label("Разговор")
    info = [label(fm.get("source_app", "")), _date(fm.get("date", "")),
            _duration(fm.get("duration", ""))]
    people = fm.get("participants") or speakers(md)
    if hide is not None:
        people = [p for p in people if not hide.search(p)]
    return {"title": title, "info": ", ".join(x for x in info if x),
            "people": ", ".join(people),
            "task_done": task_done,
            "sections": [(p, [x.strip() for x in found[p]])
                         for p in PARTS if p in parts and found[p]]}


def _shown(section: str, item: str) -> str:
    """Подписи на языке программы. Только при выводе: скрытые строки ищутся по исходному тексту."""
    if section != "Разговор":
        return label(item)
    who, at, said = item.partition(" (")
    return label(who) + at + said


def as_text(md: str, parts, hide=None) -> str:
    d = collect(md, parts, hide)
    out = [d["title"], d["info"]]
    if d["people"]:
        out.append(f"{label('Участники')}: {', '.join(map(label, d['people'].split(', ')))}")
    for name, items in d["sections"]:
        items = [_shown(name, x) for x in items]
        out += ["", label(name)]
        out += items if name == "Разговор" else [f"• {x}" for x in items]
    return "\n".join(out) + "\n"


def write_txt(md: str, parts, dst: Path, hide=None) -> Path:
    """Тот же чистый текст, что в окне «Поделиться», файлом .txt.

    С меткой UTF-8 в начале: так кириллицу правильно открывают и старые
    программы, а не только современный Блокнот.
    """
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(as_text(md, parts, hide), encoding="utf-8-sig")
    return dst


def _p(text: str, size: int = 22, bold: bool = False, before: int = 0,
       after: int = 100, color: str = "", indent: bool = False,
       lead: str = "") -> str:
    # символы, запрещённые в XML, сделали бы файл нечитаемым для Word
    text_raw = text
    text = escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", text))
    if lead:                             # имя говорящего — жирным, речь — обычным
        head, close = _p(lead, size, True, before, after, color, indent), "</w:p>"
        return head.removesuffix(close) + _p(text_raw, size).partition("</w:pPr>")[2]
    run = ("<w:b/>" if bold else "") + (f'<w:color w:val="{color}"/>' if color else "")
    ind = '<w:ind w:left="360" w:hanging="240"/>' if indent else ""
    return (f'<w:p><w:pPr><w:spacing w:before="{before}" w:after="{after}"/>{ind}</w:pPr>'
            f'<w:r><w:rPr><w:rFonts w:ascii="Segoe UI" w:hAnsi="Segoe UI" w:cs="Segoe UI"/>'
            f'{run}<w:sz w:val="{size}"/></w:rPr>'
            f'<w:t xml:space="preserve">{text}</w:t></w:r></w:p>')


def write_docx(md: str, parts, dst: Path, hide=None) -> Path:
    d = collect(md, parts, hide)
    body = [_p(d["title"], size=36, bold=True, after=60),
            _p(d["info"], size=20, color="5A6B70", after=40)]
    if d["people"]:
        body.append(_p(f"{label('Участники')}: {', '.join(map(label, d['people'].split(', ')))}", size=20, color="5A6B70"))
    for name, items in d["sections"]:
        items = [_shown(name, x) for x in items]
        body.append(_p(label(name), size=26, bold=True, before=320))
        if name == "Задачи":
            body += [_p(("☑ " if done else "☐ ") + item, indent=True)
                     for item, done in zip(items, d["task_done"])]
        else:
            mark = "" if name == "Разговор" else "• "
            for x in items:
                who = re.match(r"(.+? \([\d:]+\):) (.*)", x, re.S) if name == "Разговор" else None
                body.append(_p(who[2], lead=who[1] + " ") if who else _p(mark + x, indent=bool(mark)))
    ns = "http://schemas.openxmlformats.org"
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<w:document xmlns:w="{ns}/wordprocessingml/2006/main"><w:body>'
                + "".join(body) +
                '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" '
                'w:right="1134" w:bottom="1134" w:left="1134" w:header="709" '
                'w:footer="709" w:gutter="0"/></w:sectPr></w:body></w:document>')
    types = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             f'<Types xmlns="{ns}/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-'
             'package.relationships+xml"/><Override PartName="/word/document.xml" '
             'ContentType="application/vnd.openxmlformats-officedocument.'
             'wordprocessingml.document.main+xml"/></Types>')
    rels = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{ns}/package/2006/relationships"><Relationship Id="rId1" '
            f'Type="{ns}/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/></Relationships>')
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document)
    return dst

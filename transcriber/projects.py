"""Подсказка проекта: компании, страны и марки, которые повторяются в итогах встреч.

Считается на этом компьютере. Программа только предлагает, проект ставит владелец.
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

LIMIT = 3
MIN_MEETINGS = 2
MAX_SHARE = 0.3                  # слово из трети всех встреч уже ничего не различает

# Имя собственное не в начале предложения и не в начале пункта списка
_NAME = re.compile(r"(?<=[\w,)»] )[«\"(]?([A-ZА-ЯЁ][\w-]{2,}|[A-ZА-ЯЁ]{2,6})\b")
_COMMON = set("""oil engineering ии кп тз ндс api pdf лпр ок сша рф ceo crm usb wi-fi excel word zoom teams telegram whatsapp
    youtube google outlook bitrix битрикс24 инн бин спикер спикеру вы нет вот это январь""".split())
_VERB = re.compile(r"(?:ть|ться|ите|йте)$")
_PEOPLE = tuple("""александр алексе алексан андре анна анне анной анто артем борис вадим валент васил виктор виталь
    владим владис вячес гали генна григор данил дании даниэл денис дмитр евген екатер елен иван игор ильдар инна ирин
    кирил колей коля коле колю кост ксени лена лени леонид мари михаи мирон мухамм нарим натал никит никол нурсул нурлан
    олег олес ольг павел павл петр поли рафаэ ринат роман русл светл серг слав соф станис стас степан султан тать
    тимур федор эдуар эльдар юли юр ярос жанар айгер ерал ержан санжар
    юле юля вова вове саша саши наст маша миша даша нового новый новом""".split())
_COUNTRIES = ("Азербайджан", "Казахстан", "Узбекистан", "Туркменистан", "Кыргызстан", "Таджикистан", "Россия",
              "Беларусь", "Грузия", "Армения", "Турция", "Иран", "Ирак", "Египет", "Китай", "Индия", "Оман", "Кувейт",
              "Катар", "Саудовская Аравия", "Эмираты", "Алжир", "Ливия", "Колумбия", "Венесуэла", "Румыния")
_PATRONYMIC = re.compile(r"(?:вич|вича|вичу|вичем|вна|вны|вне|вной)$", re.I)


def _digest(md: str) -> str:
    """Название, тема и итоги. Сам разговор слишком шумный."""
    head, _, body = md.partition("\n---")
    lines = [m[1].strip(' "') for m in re.finditer(r"(?m)^(?:title|topic):(.*)$", head)]
    body = body.split("## Разговор")[0]
    if "## " in body:
        lines += [re.sub(r"^\s*- (?:\[.\] )?(?:\*\*.+?\*\* [—–-] )?", "", x) for x in body.splitlines()
                  if not x.startswith("#")]
    return "\n".join(filter(None, lines))


def _stem(word: str) -> str:
    low = word.casefold().replace("ё", "е")
    for country in _COUNTRIES:
        if low.startswith(country[:max(4, len(country) - 2)].casefold()):
            return country.casefold()
    return low if word.isupper() or len(low) < 5 else low[:max(4, len(low) - 2)]


def _names(text: str, people: set[str]) -> dict[str, set[str]]:
    found = defaultdict(set)
    for m in _NAME.finditer(text):
        word = m[1]
        low = word.casefold().replace("ё", "е")
        if (low in _COMMON or _VERB.search(low) or _PATRONYMIC.search(low)
                or not word.isupper() and low.startswith(_PEOPLE)
                or any(low[:4] == p[:4] for p in people if len(p) > 3)):
            continue
        found[_stem(word)].add(word)
    return found


def _title(forms: set[str]) -> str:
    """«Египте», «Египет» → «Египет»: именительный падеж чаще кончается на согласную."""
    for country in _COUNTRIES:
        if any(_stem(f) == country.casefold() for f in forms):
            return country
    plain = [f for f in forms if re.search(r"[^аеёиоуыэюяaeiou]$", f, re.I) and not re.search(r"(?:ом|ем|ов|ах)$", f)]
    return min(plain or forms, key=lambda f: (len(f), f))


def suggest(rel: str, entries: list[dict], read) -> list[str]:
    """До трёх проектов для встречи: сначала уже существующие, потом новые."""
    current = next((e for e in entries if e["rel"] == rel), None)
    if current is None or current["project"]:
        return []
    people = {w.casefold().replace("ё", "е") for e in entries for p in e["participants"] for w in p.split()}
    text = read(rel)
    if text is None:
        return []
    here_text = _digest(text)
    flat = here_text.casefold().replace("ё", "е")
    known = [p for p in dict.fromkeys(e["project"] for e in entries if e["project"])
             if re.search(r"(?<!\w)" + re.escape(_stem(p) if " " not in p else p.casefold().replace("ё", "е")), flat)]
    here = _names(here_text, people)
    if not here:
        return known[:LIMIT]
    seen: dict[str, set[str]] = defaultdict(set)
    forms: dict[str, set[str]] = defaultdict(set)
    for e in entries:
        md = text if e["rel"] == rel else read(e["rel"])
        for stem, words in _names(_digest(md or ""), people).items():
            seen[stem].add(e["rel"])
            forms[stem] |= words
    top = max(MIN_MEETINGS, len(entries) * MAX_SHARE)
    good = [s for s in here if MIN_MEETINGS <= len(seen[s]) <= top]
    # чаще названное в этой встрече важнее, при равенстве — знакомое по другим встречам
    good.sort(key=lambda s: (-len(re.findall(r"(?<!\w)" + re.escape(s[:max(4, len(s) - 2)]), flat)), -len(seen[s]), s))
    fresh = [t for t in (_title(forms[s]) for s in good)
             if not any(t.casefold() in p.casefold() for p in known)]
    return (known + fresh)[:LIMIT]


def for_meeting(root: Path, rel: str) -> list[str]:
    from .index import list_entries
    from .journal import resolve_entry

    def read(name):
        path = resolve_entry(root, name)
        try:
            return path.read_text(encoding="utf-8") if path else None
        except OSError:
            return None
    return suggest(rel, list_entries(root), read)

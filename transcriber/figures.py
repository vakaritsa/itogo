"""Цифры разговора: цены, проценты, количества, сроки. И проверка итогов по ним.

Считается на этом компьютере. Программа не решает, какое число верное, а
показывает место в разговоре, где его можно послушать.
"""
from __future__ import annotations

import re

_UNITS = {
    "money": r"руб\w*|₽|тенге|₸|долл\w*|\$|usd|евро|€|eur|юан\w*|сум\w{0,2}(?!м)|dollars?|euros?|rubles?",
    "percent": r"%|процент\w*|percent",
    "time": r"дн\w{1,3}|день|недел\w+|месяц\w*|лет|год\w*|час\w*|минут\w*|days?|weeks?|months?|years?|hours?",
    "size": r"мм|см|метр\w*|км|атм\w*|бар|мпа|квт|мвт|кв|гц|ампер\w*|вольт\w*|куб\w*|тонн\w*|кг|литр\w*|дюйм\w*|psi|kw|hz|inch\w*|tons?",
    "count": r"шт\w*|станци\w+|установ\w+|насос\w*|комплект\w*|единиц\w*|скважин\w*|двигател\w+|трансформатор\w*|pcs|units?|pieces?|stations?|wells?|pumps?",
}
_SCALE = {"тыс": 1e3, "тысяч": 1e3, "тысячи": 1e3, "тысяча": 1e3, "тысячу": 1e3, "k": 1e3, "thousand": 1e3,
          "млн": 1e6, "миллион": 1e6, "миллиона": 1e6, "миллионов": 1e6, "million": 1e6,
          "млрд": 1e9, "миллиард": 1e9, "миллиарда": 1e9, "миллиардов": 1e9, "billion": 1e9}
_NUMBER = r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?|\d{1,3}(?:,\d{3})+(?!\d)|\d+(?:[.,]\d+)?"
_FIGURE = re.compile(
    rf"(?<![\w.,:/-])(?P<sign>\$|€|₽)?\s?(?P<number>{_NUMBER})(?![\w:/-]|[.,]\d)"
    rf"(?:[ \u00a0\u202f]?(?P<scale>{'|'.join(sorted(_SCALE, key=len, reverse=True))})\b\.?)?"
    r"(?:[ \u00a0\u202f]?(?P<unit>" + "|".join(f"(?P<{k}>{v})" for k, v in _UNITS.items()) + r")(?!\w))?", re.I)
_ANY = re.compile(rf"(?<![\w]){_NUMBER}")

_WORDS = {w: n for n, group in {
    1: "один одна одно одного одной первый первого one", 2: "два две двух второй второго two", 3: "три трех третий третьего three",
    4: "четыре четырех four", 5: "пять пяти five", 6: "шесть шести six", 7: "семь семи seven", 8: "восемь восьми eight",
    9: "девять девяти nine", 10: "десять десяти десяток ten", 11: "одиннадцать eleven", 12: "двенадцать twelve",
    13: "тринадцать thirteen", 14: "четырнадцать fourteen", 15: "пятнадцать fifteen", 16: "шестнадцать sixteen",
    17: "семнадцать seventeen", 18: "восемнадцать eighteen", 19: "девятнадцать nineteen", 20: "двадцать twenty",
    30: "тридцать thirty", 40: "сорок forty", 50: "пятьдесят fifty полтинник", 60: "шестьдесят sixty",
    70: "семьдесят seventy", 80: "восемьдесят eighty", 90: "девяносто ninety", 100: "сто ста hundred",
    200: "двести", 300: "триста", 400: "четыреста", 500: "пятьсот", 600: "шестьсот", 700: "семьсот",
    800: "восемьсот", 900: "девятьсот"}.items() for w in group.split()}


def _value(number: str) -> float:
    text = re.sub(r"[ \u00a0\u202f]", "", number)
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+", text):
        text = text.replace(",", "")
    return float(text.replace(",", "."))


def extract(turns: list[tuple[str, str, str]]) -> list[dict]:
    """[(кто, время, текст)] → числа с единицей и окружением. Голые числа не берём."""
    out = []
    for i, (who, at, text) in enumerate(turns):
        for m in _FIGURE.finditer(text):
            kind = "money" if m["sign"] else next((k for k in _UNITS if m[k]), None)
            if kind is None and not m["scale"]:
                continue
            start, end = max(0, m.start() - 70), min(len(text), m.end() + 70)
            before = text[start:m.start()] if not start else "…" + text[start:m.start()].split(" ", 1)[-1]
            after = text[m.end():end] if end == len(text) else text[m.end():end].rsplit(" ", 1)[0] + "…"
            out.append({"turn": i, "who": who, "at": at, "kind": kind or "count", "figure": m[0].strip(),
                        "before": before, "after": after})
    return out


def _spoken(text: str) -> set[float]:
    """Все числа фразы: цифрами, словами («двадцать пять») и с множителем («полтора миллиона»)."""
    found: set[float] = set()
    tokens = re.findall(rf"{_NUMBER}|[^\W\d_]+", text.casefold().replace("ё", "е"))
    current, chain = None, None
    for token in [*tokens, "."]:
        if token[0].isdigit():
            value = _value(token)
        elif token in _WORDS:
            value = float(_WORDS[token])
            if chain is not None and value < chain[1]:       # «сто двадцать пять»
                found.discard(current)               # «двадцать пять» — это не 20 и не 5
                current, chain = current + value, (current + value, value)
                found.add(current)
                continue
            chain = (value, value)
            current = value
            found.add(value)
            continue
        elif token in _SCALE and current is not None:
            found.discard(current)                   # «5 тысяч» не подтверждает 5 млн
            current *= _SCALE[token]
            found.add(current)
            chain = None
            continue
        elif token in ("полтора", "полторы"):
            value = 1.5
        else:
            current, chain = None, None
            continue
        current, chain = value, None
        found.add(value)
    return found


def unsupported(line: str, spoken: set[float]) -> list[str]:
    """Числа из строки итогов, которых в разговоре не было ни в каком виде."""
    missing = []
    for m in _ANY.finditer(line):
        tail = re.match(r"[ \u00a0\u202f]?([^\W\d_]+)", line[m.end():])
        scale = _SCALE.get(tail[1].casefold(), 1) if tail else 1
        value = _value(m[0])
        if any(abs(v - value * scale) <= 1e-6 * max(1, value * scale) for v in spoken):
            continue
        missing.append(m[0])
    return missing


def check(md: str, raw: str | None = None) -> dict:
    """Цифры встречи и строки итогов с числами, которых не нашлось в разговоре."""
    from .ai.enhance import parse
    from .share import collect

    turns = [(t.who, t.ts, t.text) for t in parse(md)[1]]
    spoken: set[float] = set()
    for text in [t for _, _, t in turns] + [t.text for t in (parse(raw)[1] if raw else [])]:
        spoken |= _spoken(text)
    doubts = []
    for name, lines in collect(md, ["Кратко", "Решения", "Задачи"])["sections"]:
        for line in lines:
            # номера спикеров и цифры внутри названий (Bitrix24) — не числа разговора
            missing = unsupported(re.sub(r"(?i)спикер\w*\s+\d+|(?<![^\W\d_])[^\W\d_]{1,40}\d+", "", line), spoken)
            if missing:
                doubts.append({"section": name, "line": line, "numbers": missing})
    return {"figures": extract(turns), "doubts": doubts}

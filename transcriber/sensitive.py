"""Что стоит перечитать перед отправкой наружу: закупка, маржа, «только между нами».

Поиск по словам на этом компьютере. Программа предупреждает, а решает человек:
отсутствие предупреждения не значит, что в тексте нет ничего внутреннего.
"""
from __future__ import annotations

import re

# только запрет: «клиент не сообщил адрес» — обычная строка
_TELL = r"(?:говор(?:и|ите|ить|им)|(?:показыва|сообща|раскрыва|рассказыва|пересыла)(?:й|йте|ть|ем))"
_WORDS = [
    r"закупочн\w+", r"закуп(?:к[аиуе]|кой|ил\w*|аем)(?=[^.]{0,40}\d)", r"купили за", r"себестоимост\w*", r"марж\w+", r"наценк\w+", r"накрутк\w+",
    r"вход(?:н|ящ)\w+ цен\w+", r"цен\w+ (?:завода|производителя|поставщика)", r"откат(?:а|у|ы|ов|ом)?",
    r"(?:только|строго|чисто|это|пусть|остан\w+|остав\w+)(?: это)? между нами", r"конфиденциальн\w+", r"коммерческ\w+ тайн\w+",
    r"внутренн\w+ (?:цен|документ|информаци|расч[её]т)\w*",
    rf"не {_TELL} (?:им|ему|ей|клиент\w*|заказчик\w*|покупател\w*|партн[её]р\w*)",
    rf"(?:клиент|заказчик|покупател)\w* (?:об этом |это |пока |лучше )?не {_TELL}",
    rf"не {_TELL} \w{{1,20}} (?:клиент|заказчик|покупател)\w*",
    r"между нами(?=,| говоря)",
    r"не для (?:клиент\w*|заказчик\w*|передачи|пересылки)", r"парол\w+",
    r"(?:profit |gross )?margins?", r"mark-?up", r"cost price", r"purchase price", r"confidential\w*", r"between us", r"passwords?",
]


def own_words(text: str) -> list[str]:
    """Слова владельца: по одному на строку или через запятую."""
    return [w for w in (" ".join(x.split()) for x in re.split(r"[\n,;]", text or "")) if len(w) > 1]


def pattern(own: str = "") -> re.Pattern:
    mine = [re.escape(w).replace(r"\ ", r"\s+") + r"\w*" for w in own_words(own)]
    return re.compile(r"(?<!\w)(?:" + "|".join([*mine, *_WORDS]) + r")(?!\w)", re.I)


def find(sections, title: str = "", own: str = "") -> list[dict]:
    """[(раздел, строки)] → подозрительные строки со словом, из-за которого они здесь."""
    look = pattern(own)
    out = []
    for section, line in [("Название", title)] + [(name, line) for name, lines in sections for line in lines]:
        m = look.search(line)
        if m:
            start = max(0, m.start() - 80)
            text = ("…" if start else "") + line[start:m.end() + 80] + ("…" if m.end() + 80 < len(line) else "")
            out.append({"section": section, "word": m[0], "line": text})
    return out

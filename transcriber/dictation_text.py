"""Правила для текста диктовки: оговорки, абзацы, списки, проверка правок ИИ.

Всё работает на этом компьютере. Смысл меняют только правила, у которых обе
стороны оговорки одного вида: день на день, время на время, число на число.
"""
from __future__ import annotations

import re

_I = re.IGNORECASE

# --- оговорки ---
_DAY = r"(?:понедельник|вторник|сред[уыа]|четверг|пятниц[уыа]|суббот[уыа]|воскресенье)"
_MONTH = (r"(?:январ|феврал|март|апрел|ма|июн|июл|август|сентябр|октябр|ноябр|декабр)"
          r"(?:е|я|а|ь|ю|у|й)?")
_REL = r"(?:сегодня|завтра|послезавтра|вчера)"
_TIME = r"\d{1,2}[:.]\d{2}(?![.:]?\d)"
_NUM = r"(?:\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?:[.,]\d+)?(?![\d:.,]*\d)"
_PREP = r"(?:во?|на|к|до|с|после)\s+"
# «точнее» само по себе — обычное слово, поэтому нужны запятые с обеих сторон
_SLIP = (r"\s*,\s*(?:(?:ой|то есть|а)\s*,?\s*)?"
         r"(?:нет\s*,\s*(?:извини(?:те)?|прости(?:те)?|точнее|вернее)|нет|точнее|вернее|ой)\s*,\s*")
_SLIPS = [re.compile(rf"(?<![\w-])(?<!\d[ \u00a0.,:])(?P<was>{_PREP})?{kind}{_SLIP}"
                     rf"(?P<now>{_PREP})?(?P<last>{kind})(?![\w-])", _I)
          for kind in (_DAY, _MONTH, _REL, _TIME, _NUM)]

# --- время: «в 15.30» рядом с разговором о встрече ---
# «с 15.30 до 16.20» бывает и про курс, поэтому там нужна явная встреча
_CLOCK = re.compile(r"\b((?:в|к|до|с|после)\s+)([01]?\d|2[0-3])\.([0-5]\d)"
                    r"(?=\s*(?:[,;!?]|\.(?!\d)|$|\s(?:утра|дня|вечера|ночи|по|до)\b))", _I)
_MEETING = re.compile(r"\b(?:встре[тч]\w+|созв[ао]н\w*|позвон\w+|совещани\w+|утра|вечера)\b", _I)
_DAYS = re.compile(rf"\b(?:{_DAY}|{_REL})\b", _I)
_NEGATION = re.compile(r"\b(?:не|ни|кроме|нельзя)\b", _I)
_SENTENCE = re.compile(r"(?<=[.!?])(?=\s)")

# --- запинки, абзацы, списки ---
_HESITATION = re.compile(r"(?:^|(?<=[\s,]))(?:э{2,}м*|э(?:-э)+м*|эм+)(?![\w-])\s*,?\s*", _I)
_BREAK = re.compile(r"(?:^|(?<=[.!?,;:…]))\s*(новый абзац|с красной строки|новая строка|с новой строки)"
                    r"\s*(?:[.,!;:…]+\s*|$)", _I)
_ORDER = ("перв", "втор", "трет", "четв[её]рт", "пят", "шест", "седьм", "восьм", "девят", "десят")
_ITEM = re.compile(r"(?:^|(?<=[.!?:;]\s))(?:во?-)?(?:" + "|".join(
    f"(?P<n{i}>{stem}(?:ое|ье|ых|ьих))" for i, stem in enumerate(_ORDER, 1))
    + r")\s*(?:[–—:,]|\s-)\s*", _I)

# --- проверка правок ---
_WORD = re.compile(r"\w+")
_TOKEN = re.compile(r"\d+(?:[.,:/-]\d+)+(?![\w-])|\w+(?:-\w+)*")
_CODE = re.compile(r"\d|[A-ZА-ЯЁ]{2}")                      # числа, марки, сокращения
_SIGNS = re.compile(r"(?<!\w)[-−+](?=\d)|[%‰°$€₽№§/=<>&@#*_\\]")
# Только те, без которых смысл не меняется никогда: «как бы», «короче»,
# «это самое» бывают и обычными словами.
_FILLERS = [f.split() for f in ("ну", "вот", "в общем", "в общем то", "так сказать")]
_IN_GENERAL = ("случа", "вид", "зач", "поряд", "дост", "итог", "счет", "счёт", "объ", "план")
_MAX_STATES = 20_000
_MEANING = {"не", "ни", "нет", "без", "нельзя"}


def phrases(text: str) -> dict[str, str]:
    """Быстрые фразы из настроек: «моя подпись = С уважением,\\nАнна»."""
    out = {}
    for line in (text or "").splitlines():
        name, sep, value = line.partition("=")
        key = " ".join(_WORD.findall(name.casefold().replace("ё", "е")))
        if sep and key and value.strip():
            out[key] = value.strip().replace("\\n", "\n")
    return out


def quick_phrase(said: str, known: dict[str, str]) -> str | None:
    """Только если сказана ровно эта фраза и ничего больше."""
    return known.get(" ".join(_WORD.findall(said.casefold().replace("ё", "е"))))


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _last(m: re.Match) -> str:
    prep, value = m["now"] or m["was"] or "", m["last"]
    if prep.lower().startswith(("в ", "во ")):
        prep = "во " if value.lower().startswith("вт") else "в "
    out = prep + value
    return _capital(out) if m[0][0].isupper() else out


def _slips(text: str) -> str:
    if _NEGATION.search(text):       # «не в среду, нет, в четверг», «…в четверг не сможем»
        return text
    for pattern in _SLIPS:
        for _ in range(3):
            text, found = pattern.subn(_last, text)
            if not found:
                break
    return text


def _times(text: str) -> str:
    if _MEETING.search(text):
        return _CLOCK.sub(r"\1\2:\3", text)
    if _DAYS.search(text):
        return _CLOCK.sub(lambda m: f"{m[1]}{m[2]}:{m[3]}" if m[1].strip().lower() == "в" else m[0], text)
    return text


def _breaks(text: str) -> str:
    out, at = "", 0
    for m in _BREAK.finditer(text):
        out += text[at:m.start()].strip()
        out += "\n\n" if "абзац" in m[1].lower() or "красной" in m[1].lower() else "\n"
        at = m.end()
        text = text[:at] + _capital(text[at:])
    return (out + text[at:]).strip()


def _lists(line: str) -> str:
    marks = [(m, next(int(k[1:]) for k, v in m.groupdict().items() if v))
             for m in _ITEM.finditer(line)]
    if len(marks) < 2 or [n for _, n in marks] != list(range(1, len(marks) + 1)):
        return line
    out = [line[:marks[0][0].start()].strip()]
    for i, (m, n) in enumerate(marks):
        end = marks[i + 1][0].start() if i + 1 < len(marks) else len(line)
        out.append(f"{n}. {_capital(line[m.end():end].strip())}")
    return "\n".join(filter(None, out))


def polish(text: str) -> str:
    """Распознанная фраза → текст с исправленными оговорками и разметкой строк."""
    text = _HESITATION.sub("", text)
    text = _breaks("".join(_times(_slips(part)) for part in _SENTENCE.split(_capital(text))))
    return "\n".join(_lists(line) for line in text.split("\n"))


def _shortened(before: list[str], after: list[str]) -> bool:
    """after — это before без слов-паразитов и подряд повторённых слов."""
    seen = set()
    todo = [(0, 0)]
    while todo:
        i, j = state = todo.pop()
        if state in seen:
            continue
        if len(seen) > _MAX_STATES:
            return False
        seen.add(state)
        if i == len(before):
            if j == len(after):
                return True
            continue
        if j < len(after) and before[i] == after[j]:
            todo.append((i + 1, j + 1))
        for filler in _FILLERS:
            end = i + len(filler)
            if before[i:end] == filler and not (
                    filler == ["в", "общем"] and "".join(before[end:end + 1]).startswith(_IN_GENERAL)):
                todo.append((i + len(filler), j))
        for n in (1, 2, 3):
            if before[i:i + n] == before[i + n:i + 2 * n] and not _MEANING & set(before[i:i + n]):
                todo.append((i + n, j))
    return False


def _exact(line: str) -> list[str]:
    return [t for t in _TOKEN.findall(line) if _CODE.search(t)] + _SIGNS.findall(line)


def _safe_line(before: str, after: str) -> bool:
    return (_exact(before) == _exact(after)
            and _shortened(_WORD.findall(before.casefold()), _WORD.findall(after.casefold())))


def safe_edit(source: str, candidate) -> str:
    """Правка ИИ построчно: пунктуация, регистр, паразиты и повторы. Иначе — как было."""
    if not isinstance(candidate, str) or not candidate.strip():
        return source
    old = source.split("\n")
    new = [" ".join(line.split()) for line in candidate.strip().split("\n")]
    if len(old) != len(new):
        return source
    return "\n".join(b if _safe_line(a, b) else a for a, b in zip(old, new))


def layout(text: str, *, lines: bool, lists: bool) -> str:
    """Подогнать переносы под приложение, где их нельзя ввести безопасно."""
    if not lines:
        return " ".join(text.split())
    return text if lists else re.sub(r"\n(?=\d+\. )", " ", text)

"""Словарь: как пишутся важные слова и как их обычно неверно слышит распознавание.

Два механизма, как у Wispr Flow и Superwhisper:
- термин подсказывается распознаванию (Deepgram keyterm, подсказка Groq) и ИИ;
- замена «как слышится → как писать» правит текст реплик после распознавания.

Замены идут одним проходом: правило «АПИ → ОПИ» рядом с «ОПИ → API» не
превратит АПИ в API. Совпадают только целые слова и фразы, без угадывания
окончаний: подстановка по основе портит падежи и цепляет чужие имена.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from .config import PROFILE

STORE = PROFILE / "dictionary.json"
DEEPGRAM_MAX = 100          # предел Deepgram на число терминов
DEEPGRAM_CHARS = 1500       # и на их общий объём (~500 токенов)
PROMPT_CHARS = 400          # подсказка Whisper: кириллица ~2 знака на токен, предел 224
ARROWS = re.compile(r"\s*(?:->|→|=>|—>|–>|-->)\s*")


class VocabError(ValueError):
    pass


def norm(text: str) -> str:
    """Для сравнения: NFC, без регистра, ё как е, одиночные пробелы."""
    text = unicodedata.normalize("NFC", text).casefold().replace("ё", "е")
    return " ".join(text.split())


def _clean(entry) -> dict | None:
    term = " ".join(str(entry.get("term", "")).split())
    if not term:
        return None
    heard, seen = [], {norm(term)}
    for h in entry.get("heard") or []:
        h = " ".join(str(h).split())
        if h and norm(h) not in seen:
            seen.add(norm(h))
            heard.append(h)
    return {"term": term, "heard": heard}


def check(entries: list[dict]) -> list[dict]:
    """Привести в порядок и проверить. Одно написание — одна цель."""
    out: list[dict] = []
    terms: dict[str, int] = {}
    targets: dict[str, str] = {}
    for raw in entries:
        e = _clean(raw)
        if e is None:
            continue
        key = norm(e["term"])
        if key in terms:                       # тот же термин ещё раз — объединяем
            old = out[terms[key]]
            old["heard"] = _clean({"term": old["term"], "heard": old["heard"] + e["heard"]})["heard"]
            e = old
        else:
            terms[key] = len(out)
            out.append(e)
        for h in e["heard"]:
            other = targets.setdefault(norm(h), e["term"])
            if norm(other) != key:
                raise VocabError(f"«{h}» уже исправляется на «{other}». "
                                 f"Одно написание не может вести к двум словам.")
    return out


def chains(entries: list[dict]) -> dict[str, str]:
    """Термины, которые сами стоят в «как слышится» у другого: термин → во что."""
    heard = {norm(h): e["term"] for e in entries for h in e["heard"]}
    return {e["term"]: heard[norm(e["term"])] for e in entries
            if e["heard"] and norm(e["term"]) in heard}


def load(path: Path | None = None, seed: list[str] | None = None) -> list[dict]:
    """Словарь с диска. Файла ещё нет — начинаем со старого списка терминов."""
    path = Path(path or STORE)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return check(data.get("entries", []))
    except FileNotFoundError:
        return check([{"term": t} for t in seed or []])
    except (ValueError, OSError, AttributeError):
        return check([{"term": t} for t in seed or []])


def save(entries: list[dict], path: Path | None = None) -> list[dict]:
    """Проверить и записать атомарно: сбой посреди записи не съест словарь."""
    path = Path(path or STORE)
    entries = check(entries)
    from .atomic import write_text

    write_text(path, json.dumps({"entries": entries}, ensure_ascii=False, indent=1))
    return entries


def parse_import(text: str) -> list[dict]:
    """Строки «термин» или «неправильно → правильно» (можно несколько через запятую)."""
    out = []
    for line in text.splitlines():
        line = line.strip().lstrip("•-*").strip()
        if not line:
            continue
        parts = ARROWS.split(line, maxsplit=1)
        if len(parts) == 2:
            heard = [h.strip() for h in parts[0].split(",")]
            out.append({"term": parts[1].strip(), "heard": heard})
        else:
            out.append({"term": line, "heard": []})
    return out


_NUMERAL = re.compile(r"(?<!\w)(?:\w*(?:надцат|десят)|сорок|девяност|ст[ао](?!\w)|двест|двухсот|трист|тр[её]хсот|\w+(?:сот|ста)(?!\w)"
                      r"|тысяч|миллион|миллиард|од(?:ин|н)|дв(?:а|е|ух|ум)|тр(?:и|[её]х|[её]м)(?!\w)|четыр|пят[ьи]|шест[ьи]|сем[ьи](?!\w)"
                      r"|вос[ье]м|девят|перв|втор|трет|четв[её]рт|пят[ыо]|шест[оы]|седьм)", re.I)


def corrections(old: str, new: str) -> list[dict]:
    """Что владелец поправил в диктовке: [{term, heard}] на его подтверждение.

    Только замены в несколько слов. Числа и короткие слова не предлагаем: такая
    замена испортила бы все следующие тексты.
    """
    from difflib import SequenceMatcher

    from .figures import _spoken

    a, b = (re.findall(r"[\w-]*\w", unicodedata.normalize("NFC", t)) for t in (old, new))
    out = []
    for tag, i, j, k, m in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        wrong, right = " ".join(a[i:j]), " ".join(b[k:m])
        if tag != "replace" or j - i > 3 or m - k > 3 or _spoken(wrong) or _spoken(right) or _NUMERAL.search(wrong + " " + right) or len(right) < 2:
            continue
        if norm(wrong) == norm(right):           # поправили только регистр: «абк» → «АБК»
            if right[1:] != right[1:].lower():
                out.append({"term": right, "heard": []})
        elif len(wrong) > 3:
            out.append({"term": right, "heard": [wrong]})
    return out


# --- замены ---
def _pattern(variant: str) -> str:
    """Вариант → регулярка: любой регистр, ё/е, любые пробелы между словами."""
    out = []
    for ch in unicodedata.normalize("NFC", variant):
        if ch in "её":
            out.append("[её]")
        elif ch.isspace():
            if not out or out[-1] != r"\s+":
                out.append(r"\s+")
        else:
            out.append(re.escape(ch))
    return "".join(out)


class Replacer:
    """Один проход по тексту: длинные варианты раньше коротких."""

    def __init__(self, entries: list[dict]):
        pairs = sorted(((h, e["term"]) for e in entries for h in e["heard"]),
                       key=lambda p: len(p[0]), reverse=True)
        self._to = {norm(h): t for h, t in pairs}
        self._re = (re.compile(r"(?<![\w-])(?:" + "|".join(_pattern(h) for h, _ in pairs)
                               + r")(?![\w-])", re.IGNORECASE) if pairs else None)

    def __call__(self, text: str) -> str:
        if self._re is None or not text:
            return text
        text = unicodedata.normalize("NFC", text)
        return self._re.sub(lambda m: self._to.get(norm(m[0]), m[0]), text)


def variants(query: str, entries: list[dict], limit: int = 12) -> list[str]:
    """Тот же запрос с другими написаниями слова из словаря: «Айгерим» найдёт и «Айгирим»."""
    out, seen = [query], {norm(query)}
    for e in entries:
        family = [e["term"], *e["heard"]]
        for word in sorted(family, key=len, reverse=True):
            found = re.compile(r"(?<!\w)" + _pattern(word) + r"(?!\w)", re.I)
            if not found.search(query):
                continue
            for text in [found.sub(lambda _: other, q) for other in family for q in list(out)]:
                if norm(text) not in seen and len(out) <= limit:
                    seen.add(norm(text))
                    out.append(text)
            break
    return out[1:]


# --- подсказки ---
def hints(entries: list[dict], seed: list[str] | None = None,
          limit: int = DEEPGRAM_MAX, chars: int = DEEPGRAM_CHARS) -> list[str]:
    """Термины для Deepgram: по порядку словаря, в пределах его лимитов."""
    out, seen, size = [], set(), 0
    for t in [e["term"] for e in entries] + list(seed or []):
        key = norm(t)
        if not key or key in seen:
            continue
        if len(out) >= limit or size + len(t) > chars:
            break
        seen.add(key)
        out.append(t)
        size += len(t)
    return out


def prompt(base: str, terms: list[str], chars: int = PROMPT_CHARS) -> str:
    """Подсказка Whisper: своя фраза владельца плюс термины, сколько влезет.

    Whisper читает только хвост подсказки, поэтому её не раздуваем: лишние
    термины просто не добавляются.
    """
    base = (base or "").strip()
    room = chars - len(base)
    picked: list[str] = []
    for t in terms:
        if norm(t) in norm(base):
            continue
        if len(", ".join(picked + [t])) + 2 > room:
            break
        picked.append(t)
    if not picked:
        return base
    tail = ", ".join(picked) + "."
    return f"{base} {tail}".strip() if base else tail


def glossary(entries: list[dict], seed: list[str] | None = None) -> list[str]:
    """Для ИИ: правильное написание и, если есть, как его путает распознавание."""
    out = [f"{e['term']} (не «{'», «'.join(e['heard'])}»)" if e["heard"] else e["term"]
           for e in entries]
    known = {norm(e["term"]) for e in entries}
    return out + [t for t in seed or [] if norm(t) not in known]


# --- то, что видит остальная программа ---
def summary(cfg) -> dict:
    """Для экрана «Словарь»: записи, цепочки и сколько подсказок реально уходит."""
    entries = current(cfg)
    sent = hints(entries)
    final = norm(prompt(getattr(cfg, "stt_prompt", "") or "", sent))
    return {"entries": entries, "chains": chains(entries),
            "deepgram": {"used": len(sent), "limit": DEEPGRAM_MAX,
                         "all": len({norm(e["term"]) for e in entries})},
            "groq": len([t for t in sent if norm(t) in final])}


def _on(cfg) -> bool:
    # переспрос проглоченных мест идёт без подсказок: на коротком куске они
    # сами провоцируют выдумки
    return getattr(cfg, "use_dictionary", True)


def _seed(cfg) -> list[str]:
    """Старый список терминов из настроек — только пока словаря ещё нет.

    Потом всё живёт в словаре: старое слово могло стать там неправильным
    написанием, и подсказывать его распознаванию уже вредно.
    """
    return [] if STORE.exists() else list(getattr(cfg, "keyterms", []) or [])


def current(cfg) -> list[dict]:
    return load(seed=_seed(cfg))


def keyterms(cfg) -> list[str]:
    return hints(current(cfg)) if _on(cfg) else []


def stt_prompt(cfg) -> str:
    """Подсказка, которая реально уходит в Groq: по ней же ищем её эхо."""
    base = getattr(cfg, "stt_prompt", "")
    return prompt(base, keyterms(cfg)) if _on(cfg) else base


def ai_glossary(cfg) -> list[str]:
    return glossary(current(cfg))

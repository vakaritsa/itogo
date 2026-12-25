"""Грамотный текст и итоги разговора, как у диктовок вроде Willow Voice.

Модель получает реплики с номерами и возвращает их же с теми же номерами:
спикеры и таймкоды не может перепутать, а сбойный кусок просто остаётся
как был. Исходник без правок кладётся в _raw/ рядом — из него же делается
повторная обработка.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path

from ..atomic import write_text
from ..cleanup import HALLUCINATIONS, norm_tokens
from ..i18n import answer_in, cleaning
from ..journal import (clean_title, parse_frontmatter, rename_file, replace_speaker_names,
                       set_title, track_entry)
from ..tasks import merge_tasks, read_tasks, task_line
from .llm import Chat, LLMError
from ..relay import route

RAW_DIR = "_raw"
CHUNK_CHARS = 3500          # ~1–1.5 тыс. токенов: влезает в минутный лимит с ответом
SUMMARY_PART_CHARS = 14000
MIN_SUMMARY_CHARS = 300     # «алло, да, перезвоню» итогов не требует
KEEP_RATIO = 0.3            # ужал реплику сильнее — значит, выкинул смысл
MERGE_MAX_CHARS = 450       # длиннее — оставляем отдельными абзацами со своим временем

CLEAN_PROMPT = """Ты редактор расшифровок деловых разговоров на русском языке.
Перепиши каждую реплику так, как её записал бы аккуратный секретарь:
- убери слова-паразиты («ну», «вот», «как бы», «э-э»), повторы, оговорки и брошенные на полуслове начала фраз;
- расставь пунктуацию и заглавные буквы, разбей на предложения;
- исправь явно неверно распознанные слова, если правильное однозначно следует из контекста (например, «гуглтерия» → «бухгалтерия»);
- термины и названия пиши так: {glossary};
- реплики, которые целиком состоят из мусора распознавания («Продолжение следует...», «Субтитры сделал...», «Спасибо за просмотр»), верни пустой строкой.
Реплики на английском и других языках оставь на языке оригинала, не переводи.
Строго нельзя: менять смысл, добавлять то, чего не было, объединять или переставлять реплики, пересказывать.
Числа, суммы, даты, номера переписывай ровно как в исходнике, не пересчитывай и не толкуй; непонятное число оставь как есть.
Ответ — JSON {{"turns": [{{"i": номер, "text": "..."}}]}} с теми же номерами, что во входе."""

SUMMARY_PROMPT = """Ты помощник, который подводит итоги делового разговора на русском языке.
По расшифровке составь JSON:
{"title": "о чём разговор: 3–7 слов, как тема письма",
 "summary": ["3–6 коротких пунктов, каждый — одна тема разговора"],
 "decisions": ["о чём договорились, если договорились"],
 "tasks": [{"who": "кто делает (как подписан в разговоре)", "what": "что сделать", "due": "срок, если назван, иначе пусто"}]}
В title — главный предмет и компания или проект, если названы («Цены на кабель для Вектора»);
без слов «разговор», «встреча», «обсуждение», без даты, без «Спикер 1». Если тем много — общая рамка и
две главные («Планёрка: договор с Вектором, оплата склада»).
Пропускай приветствия, прощания, «слышно ли меня» и прочие мелочи.
Пиши только то, что прямо прозвучало. Числа и суммы — ровно как в тексте; год, месяц и единицы
не добавляй, если их не произнесли. Людей называй ровно как они подписаны в расшифровке
(«Вы», «Спикер 4», «Анна»), не переводи и не переименовывай. Пиши по-русски. Чего нет — пустой список."""

MERGE_PROMPT = """Ниже итоги нескольких частей одного разговора в JSON. Объедини их в один JSON того же вида
{"title": "...", "summary": [...], "decisions": [...], "tasks": [...]}: title — 3–7 слов о разговоре в целом; убери повторы, сохрани все разные решения и задачи,
summary — 3–6 отдельных пунктов по главным темам, каждый пункт — одна тема в одно-два предложения,
не склеивай темы через точку с запятой; мелочи (приветствия, «созвонимся через 10 минут») выбрось.
Людей называй как во входе. Ничего не добавляй от себя."""


@dataclass
class Turn:
    who: str
    ts: str
    text: str


_TURN = re.compile(r"^\*\*(.+?)\*\* \(([\d:]+)\)\s*$")


def parse(md: str) -> tuple[list[str], list[Turn]]:
    """(строки YAML-шапки без ---, реплики). Итоги и заметки отбрасываются."""
    fm: list[str] = []
    body = md
    if md.startswith("---"):
        end = md.find("\n---", 3)
        fm = md[3:end].strip("\n").splitlines()
        body = md[end + 4:]
    turns: list[Turn] = []
    cur: Turn | None = None
    for line in body.splitlines():
        m = _TURN.match(line)
        if m:
            cur = Turn(m.group(1), m.group(2), "")
            turns.append(cur)
        elif cur is not None and line.strip() and not line.startswith(("## ", "> ")):
            cur.text = f"{cur.text} {line.strip()}".strip()
    return fm, turns


def _is_junk(text: str) -> bool:
    joined = " ".join(norm_tokens(text))
    return not joined or any(joined == p or joined.startswith(p) and len(joined) < len(p) + 6
                             for p in HALLUCINATIONS)


def _chunks(turns: list[Turn]) -> list[list[int]]:
    out, cur, size = [], [], 0
    for i, t in enumerate(turns):
        if cur and size + len(t.text) > CHUNK_CHARS:
            out.append(cur)
            cur, size = [], 0
        cur.append(i)
        size += len(t.text)
    if cur:
        out.append(cur)
    return out


# Готовые куски недоделанных транскриптов: повтор после лимита платит только за остаток.
# Только в памяти, чтобы текст не оседал ещё в одном файле.
_unfinished: dict[str, dict[str, dict[int, str]]] = {}
UNFINISHED_MAX = 8


def clean_turns(turns: list[Turn], chat, glossary: list[str],
                ready: dict[str, dict[int, str]] | None = None) -> tuple[list[Turn], int]:
    """Грамотные реплики. Возвращает (реплики, сколько кусков не удалось).

    ready — ответы прошлого запуска по тексту запроса; новые добавляются туда же.
    """
    ready = {} if ready is None else ready
    turns = [t for t in turns if not _is_junk(t.text)]
    system = cleaning(CLEAN_PROMPT).format(glossary=", ".join(glossary) or "как в исходнике")
    texts = [t.text for t in turns]
    failed = 0
    for idx in _chunks(turns):
        payload = json.dumps({"turns": [{"i": i, "text": turns[i].text} for i in idx]},
                             ensure_ascii=False)
        got = ready.get(system + payload)
        if got is None:
            try:
                out = chat([{"role": "system", "content": system},
                            {"role": "user", "content": payload}])
                got = {int(x["i"]): str(x.get("text", "")).strip()
                       for x in out.get("turns", []) if "i" in x}
            except (LLMError, ValueError, TypeError, AttributeError):
                failed += 1
                continue
            ready[system + payload] = got
        for i in idx:
            if i not in got:
                continue                              # пропустил — оставляем как было
            new, old = got[i], turns[i].text
            if not new and len(old) > 40:
                continue                              # выкинул настоящую реплику — не верим
            if new and len(old) > 200 and len(new) < len(old) * KEEP_RATIO:
                continue                              # пересказал вместо правки
            # неразрывные дефисы и пробелы модели ломают поиск по тексту
            texts[i] = new.replace("‑", "-").replace(" ", " ")
    cleaned = [Turn(t.who, t.ts, txt) for t, txt in zip(turns, texts) if txt]
    # после выброса мусора соседние реплики одного человека склеиваем
    merged: list[Turn] = []
    for t in cleaned:
        if (merged and merged[-1].who == t.who
                and len(merged[-1].text) + len(t.text) <= MERGE_MAX_CHARS):
            merged[-1].text = f"{merged[-1].text} {t.text}"
        else:
            merged.append(Turn(t.who, t.ts, t.text))
    return merged, failed


def _as_text(turns: list[Turn]) -> str:
    return "\n".join(f"{t.who} ({t.ts}): {t.text}" for t in turns)


def _tidy(text: str) -> str:
    """Неразрывные дефисы ломают поиск; «Speaker 4» — модель перевела подпись."""
    text = str(text).replace("\u2011", "-").replace("\u00a0", " ").strip()
    return re.sub(r"\bSpeaker[ _]?(\d+)", r"Спикер \1", text)


def _norm_summary(d: dict) -> dict:
    for key in ("summary", "decisions", "tasks"):
        if d.get(key) is not None and not isinstance(d[key], list):
            raise ValueError(f"Ожидался список в поле {key}")
    tasks = []
    for t in d.get("tasks") or []:
        if isinstance(t, dict) and isinstance(t.get("what"), str) and t["what"].strip():
            tasks.append({k: " ".join(_tidy(t.get(k) or "").split()) for k in ("who", "what", "due")})
    return {"title": clean_title(_tidy(d.get("title") or "")),
            "summary": [_tidy(x) for x in d.get("summary") or [] if str(x).strip()],
            "decisions": [_tidy(x) for x in d.get("decisions") or [] if str(x).strip()],
            "tasks": tasks}


def summarize(turns: list[Turn], chat, glossary: list[str] | None = None) -> dict | None:
    text = _as_text(turns)
    system = answer_in(SUMMARY_PROMPT) + (f"\n\nИмена и термины пиши так: {', '.join(glossary)}."
                               if glossary else "")
    if len(text) < MIN_SUMMARY_CHARS:
        return None
    parts, cur = [], ""
    for line in text.splitlines():
        if cur and len(cur) + len(line) > SUMMARY_PART_CHARS:
            parts.append(cur)
            cur = ""
        cur += line + "\n"
    parts.append(cur)
    results = [_norm_summary(chat([{"role": "system", "content": system},
                                   {"role": "user", "content": p}])) for p in parts]
    if len(results) == 1:
        return results[0]
    return _norm_summary(chat([{"role": "system", "content": answer_in(MERGE_PROMPT)},
                               {"role": "user", "content": json.dumps(results, ensure_ascii=False)}]))


def render(fm: list[str], turns: list[Turn], summary: dict | None, model: str,
           title: str = "", *, previous_digest: str = "") -> str:
    people: list[str] = []
    for t in turns:
        if t.who not in people:
            people.append(t.who)
    head = [ln for ln in fm if not ln.startswith(("ai:", "participants:"))]
    pos = next((i for i, ln in enumerate(head) if ln.startswith("project:")), len(head))
    head.insert(pos, "participants: [" + ", ".join(f'"[[{p}]]"' for p in people) + "]")
    head.append(f"ai: {model}")
    out = ["---", *head, "---", ""]
    if summary:
        if summary["summary"]:
            out += ["## Кратко", *[f"- {x}" for x in summary["summary"]], ""]
        if summary["decisions"]:
            out += ["## Решения", *[f"- {x}" for x in summary["decisions"]], ""]
        if summary["tasks"]:
            out += ["## Задачи", *map(task_line, summary["tasks"]), ""]
    elif previous_digest:
        out += [previous_digest, ""]
    if summary or previous_digest:
        out += ["## Разговор", ""]
    if not turns:
        out += ["> _Речь не распознана: на записи тишина или неразборчивый шум._", ""]
    for t in turns:
        out += [f"**{t.who}** ({t.ts})", "", t.text, ""]
    md = "\n".join(out).rstrip() + "\n"
    return set_title(md, title) if title else md


def raw_path(path: Path) -> Path:
    return Path(path).parent / RAW_DIR / Path(path).name


def _speaker_labels(source: list[Turn], current: list[Turn]) -> dict[str, str]:
    """Восстанавливает подписи по таймкодам, которые остаются при чистке реплик."""
    original, edited, by_name = defaultdict(set), defaultdict(set), defaultdict(set)
    for turn in source:
        original[turn.ts].add(turn.who)
    for turn in current:
        edited[turn.ts].add(turn.who)
    for turn in source:
        if len(original[turn.ts]) == len(edited[turn.ts]) == 1:
            by_name[turn.who].update(edited[turn.ts])
    return {who: next(iter(names)) for who, names in by_name.items() if len(names) == 1}


def _apply_labels(turns: list[Turn], names: dict[str, str]) -> list[Turn]:
    return [replace(turn, who=names.get(turn.who, turn.who)) for turn in turns]


def _update_summary_labels(summary: dict, names: dict[str, str]) -> None:
    for key in ("summary", "decisions"):
        summary[key] = [replace_speaker_names(text, names) for text in summary[key]]
    for task in summary["tasks"]:
        task["who"] = names.get(task["who"], task["who"])
        task["what"] = replace_speaker_names(task["what"], names)


def _previous_digest(md: str) -> str:
    body = md[md.find("\n---", 3) + 4:] if md.startswith("---") else md
    lines = []
    for line in body.splitlines():
        if line == "## Разговор" or _TURN.match(line):
            break
        lines.append(line)
    return "\n".join(lines).strip("\n") if any(line.startswith("## ") for line in lines) else ""


def enhance_file(path: Path, chat, glossary: list[str] | None = None,
                 with_summary: bool = True) -> dict:
    """Переписывает транскрипт грамотно и с итогами; исходник — в _raw/."""
    with track_entry(path) as entry:
        with entry.locked() as path:
            current = path.read_text(encoding="utf-8")
            raw = raw_path(path)
            if raw.exists():
                source = raw.read_text(encoding="utf-8")
            else:
                source = current
                raw.parent.mkdir(exist_ok=True)
                write_text(raw, source)

        def ask(messages):
            with entry.locked() as now:
                if not now.exists():       # встречу удалили — её текст больше не отправляем
                    raise FileNotFoundError(now)
            return chat(messages)

        _, turns = parse(source)
        job = sha256("\0".join(t.ts + t.text for t in turns).encode("utf-8")).hexdigest()
        ready = _unfinished.pop(job, {})
        _, previous_turns = parse(current)
        initial_labels = _speaker_labels(turns, previous_turns)
        labeled = _apply_labels(turns, initial_labels)
        cleaned, failed = clean_turns(labeled, ask, glossary or [], ready)
        summary, names = None, None
        if with_summary:
            try:
                summary = summarize(cleaned, ask, glossary)
            except (LLMError, ValueError, TypeError, AttributeError):
                failed += 1
            try:
                names = guess_names(cleaned, ask)
            except (LLMError, ValueError, TypeError, AttributeError):
                pass
        if failed:
            _unfinished[job] = ready
            while len(_unfinished) > UNFINISHED_MAX:
                _unfinished.pop(next(iter(_unfinished)), None)
        model = "+".join(getattr(chat, "used", [])) or "llm"

        with entry.locked() as path:
            latest = path.read_text(encoding="utf-8")
            fm, latest_turns = parse(latest)
            latest_raw = raw_path(path).read_text(encoding="utf-8")
            if latest != current or latest_raw != source:
                _, raw_turns = parse(latest_raw)
                labels = {**initial_labels, **_speaker_labels(turns, raw_turns),
                          **_speaker_labels(turns, latest_turns)}
                changes = {turn.who: labels.get(old.who, old.who) for old, turn in zip(turns, labeled)
                           if turn.who != labels.get(old.who, old.who)}
                cleaned = _apply_labels(cleaned, changes)
                if summary:
                    _update_summary_labels(summary, changes)
                if names is not None:
                    names = {who: name for who, name in names.items() if who not in changes}

            if names is not None:
                fm = [x for x in fm if not x.startswith("names:")]
                if names:
                    fm.append("names: " + json.dumps(names, ensure_ascii=False))
            old_title = parse_frontmatter(latest).get("title", "")
            title = "" if old_title else (summary or {}).get("title", "")
            fm = [x for x in fm if not x.startswith("ai_todo:")]
            if failed:
                fm.append(f"ai_todo: {failed}")
            if summary:
                summary["tasks"] = merge_tasks(read_tasks(latest), summary["tasks"], incomplete=bool(failed))
            digest = _previous_digest(latest) if summary is None else ""
            write_text(path, render(fm, cleaned, summary, model, title, previous_digest=digest))
            if title:
                path = rename_file(path)
    return {"path": path, "failed_chunks": failed, "turns": len(cleaned), "summary": summary is not None}


TITLE_PROMPT = """Придумай название деловому разговору по его итогам: 3–7 слов, как тема письма.
Главный предмет и компания или проект, если названы. Без слов «разговор», «встреча», «обсуждение»,
без даты, без «Спикер 1». Если тем много — общая рамка и две главные. Ответ — JSON {"title": "..."}."""


def name_file(path: Path, chat) -> Path:
    """Название для транскрипта, обработанного до появления названий."""
    with track_entry(path) as entry:
        with entry.locked() as path:
            md = path.read_text(encoding="utf-8")
            if parse_frontmatter(md).get("title"):
                return path
        body = md.split("\n---", 1)[-1].split("## Разговор")[0][:6000]
        title = clean_title(_tidy(chat([{"role": "system", "content": answer_in(TITLE_PROMPT)},
                                        {"role": "user", "content": body}]).get("title") or ""))
        with entry.locked() as path:
            latest = path.read_text(encoding="utf-8")
            if not title or parse_frontmatter(latest).get("title"):
                return path
            write_text(path, set_title(latest, title))
            return rename_file(path)


NAMES_PROMPT = """В расшифровке разговора часть людей подписана «Спикер N». Определи их имена, только если
это прямо следует из текста: человек сам назвался, или к нему обратились по имени и он сразу ответил.
Имя, которое просто упомянули, не подходит. Сомневаешься — пропусти. «Вы» не называй.
Ответ — JSON {"names": {"Спикер 1": "Имя"}}, имена в именительном падеже; никого — {"names": {}}."""


def guess_names(turns: list[Turn], chat) -> dict[str, str]:
    """Подсказки имён из самого разговора: «Анна, тебе вопрос» — «да, слушаю»."""
    unnamed = {t.who for t in turns if re.fullmatch(r"Спикер \d+", t.who)}
    if not unnamed:
        return {}
    got = chat([{"role": "system", "content": NAMES_PROMPT},
                {"role": "user", "content": _as_text(turns)[:SUMMARY_PART_CHARS]}]).get("names")
    out: dict[str, str] = {}
    for who, name in (got.items() if isinstance(got, dict) else ()):
        name = re.sub(r"[^\w .-]", "", str(name)).strip()[:40]
        if who in unnamed and name and name not in out.values() and "Спикер" not in name:
            out[who] = name
    return out


def make_chat(cfg) -> Chat:
    from ..privacy import require_cloud

    return Chat(cfg.groq_api_key, list(getattr(cfg, "ai_models", None)
                                       or ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]),
                cloud_proxy=route(cfg),
                before_send=lambda: require_cloud(cfg))


def ai_allowed(cfg) -> bool:
    from ..privacy import enabled

    return (bool(getattr(cfg, "ai_enabled", False)) and bool(cfg.groq_api_key)
            and not enabled(cfg))

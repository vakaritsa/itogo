"""Локальный поиск, задачи, проекты и прослушивание фрагментов архива."""
from __future__ import annotations

import io
import re
import wave
from pathlib import Path

import numpy as np
from fastapi import Body, HTTPException, Query, Response

from . import i18n
from . import index, series, share, vocab, voices, winshell
from .atomic import lock_for, write_text
from .privacy import CloudBlocked
from .journal import clean_title, parse_frontmatter, resolve_entry


def _tracks(archive: Path, text: str) -> list[Path]:
    folder = voices.session_dir(archive, text)
    if folder is None or folder.resolve().parent != archive.resolve():
        return []
    return [p for p in (folder / "mic.wav", folder / "sys.wav")
            if p.is_file() and not p.is_symlink()]


def clip(tracks: list[Path], start: int, seconds: int = 45) -> bytes:
    """Читаем только запрошенный фрагмент PCM16. Сохраняем общую шкалу времени."""
    chunks = []
    for path in tracks:
        try:
            with wave.open(str(path), "rb") as wav:
                if wav.getparams()[:3] != (1, 2, 16000) or start * 16000 >= wav.getnframes():
                    continue
                wav.setpos(start * 16000)
                frames = wav.readframes(seconds * 16000)
                if frames:
                    chunks.append(np.frombuffer(frames, dtype="<i2"))
        except (wave.Error, EOFError, ValueError, OSError):
            continue
    if not chunks:
        raise HTTPException(404, "Звук для этой реплики недоступен")
    mix = np.zeros(max(map(len, chunks)), dtype=np.int32)
    for chunk in chunks:
        mix[:len(chunk)] += chunk
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        w.writeframes(mix.clip(-32768, 32767).astype("<i2").tobytes())
    return buf.getvalue()


def _points(md: str) -> dict[str, str]:
    return {" ".join(line.casefold().split()): line
            for _, lines in share.collect(md, ["Кратко", "Решения"])["sections"]
            for line in lines}


def comparison(root: Path, rel: str) -> dict:
    from .tasks import read_tasks

    entries = index.list_entries(root)
    current = next((e for e in entries if e["rel"] == rel), None)
    groups = series.groups()
    group = current and series.match_group(current, groups)
    if not group:
        return {"previous": None}
    prev = next((e for e in entries if e["date"] < current["date"]
                 and e["project"] == current["project"]
                 and series.match_group(e, groups) == group), None)
    if not prev:
        return {"previous": None}
    old, new = resolve_entry(root, prev["rel"]), resolve_entry(root, rel)
    if not old or not new:
        return {"previous": None}
    before = old.read_text(encoding="utf-8")
    a, b = _points(before), _points(new.read_text(encoding="utf-8"))
    if not a or not b:
        return {"previous": None}
    return {"previous": {k: prev[k] for k in ("rel", "title", "date")},
            "added": [v for k, v in b.items() if k not in a],
            "removed": [v for k, v in a.items() if k not in b],
            "open_tasks": [t["text"] for t in read_tasks(before) if not t["done"]]}


def _reset_at(raw: str, observed: float) -> float | None:
    """Groq возвращает длительность, Retry-After может содержать число секунд."""
    match = re.fullmatch(r"(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?(?:(\d+(?:\.\d+)?)ms)?", raw)
    if raw and match:
        duration = sum(float(n or 0) * scale for n, scale in
                       zip(match.groups(), (86400, 3600, 60, 1, .001)))
    elif re.fullmatch(r"\d+(?:\.\d+)?", raw):
        duration = float(raw)
    else:
        return None
    return observed + duration if duration <= 366 * 86400 else None


def quota_rows(cfg) -> list[dict]:
    from .quota import snapshot

    rows = []
    for item in snapshot(cfg):
        headers = item["headers"]
        provider = item["provider"]
        at = item["observed_at"]
        base = {k: item[k] for k in ("provider", "model", "operation", "observed_at")}
        for key, value in headers.items():
            retry = key == "retry-after"
            if "remaining" not in key and not retry:
                continue
            unit = key.partition("remaining")[2].lstrip("-") or "остаток"
            label = {"tokens": "Токены", "requests": "Запросы",
                     "audio-seconds": "Секунды аудио"}.get(unit, unit)
            if provider == "groq":
                label = {"requests": "Запросы за сутки", "tokens": "Токены за минуту"}.get(unit, label)
            limit = None if retry else headers.get(key.replace("remaining", "limit"))
            reset = value if retry else headers.get(key.replace("remaining", "reset"), "")
            valid = (limit and limit.isascii() and limit.isdecimal() and value.isascii()
                     and value.isdecimal() and 0 <= int(value) <= int(limit) and int(limit) > 0)
            rows.append({**base, "label": "Повтор запроса" if retry else label,
                         "value": f"{value} / {limit}" if limit else value,
                         "percent": 100 * int(value) / int(limit) if valid else None,
                         "reset_at": _reset_at(reset, at) if retry or not reset.isdecimal() else None,
                         "retry": retry})
    return rows


def quota_providers(cfg):
    return [name for name in ("groq", "deepgram") if getattr(cfg, name + "_api_key", "")]


def register(app, state):
    ao = state.cfg.always_on
    root = Path(ao.root)
    recovery = Path(ao.pending_dir) / "_recovery"

    def entry(rel):
        p = resolve_entry(root, rel)
        if p is None:
            raise HTTPException(404, "Встреча не найдена")
        return p

    @app.get("/api/journal")
    def journal(q: str = ""):
        entries = index.search_any(root, [q, *vocab.variants(q, vocab.current(state.cfg))]) if q.strip() else index.list_entries(root)
        archive = Path(ao.archive_dir)
        folders = {d.name for d in archive.iterdir() if d.is_dir()} if archive.is_dir() else set()
        return [dict(e, audio=e["session"] in folders if e["session"] else
                     bool(folders and _tracks(archive, f"---\ndate: {e['date']}\n---")))
                for e in entries]

    @app.get("/api/quotas")
    def quotas():
        return {"quotas": i18n.deep(quota_rows(state.cfg), ("label",)), "providers": quota_providers(state.cfg)}

    @app.get("/api/home")
    def home():
        """Последние решения с цифрами, не больше двух из одного созвона."""
        from .figures import extract

        agreed, project = [], ""
        for e in index.list_entries(root)[:30]:
            path = resolve_entry(root, e["rel"])
            try:
                text = path.read_text(encoding="utf-8") if path else ""
            except (OSError, ValueError):
                continue
            if parse_frontmatter(text).get("private") == "true":
                continue                         # главную видно при показе экрана, а пример вопроса уходит в облако
            project = project or e["project"]
            lines = dict(share.collect(text, ["Решения"])["sections"]).get("Решения") or []
            found = [(line, [f["figure"] for f in extract([("", "", line)])]) for line in lines]
            found.sort(key=lambda x: not x[1])       # сначала цены, сроки и проценты
            agreed += [{"rel": e["rel"], "title": e["title"], "date": e["date"], "line": line, "figures": figures}
                       for line, figures in found[:2]]
            if len(agreed) >= 6:
                break
        return {"agreed": agreed[:6], "project": project}

    @app.get("/api/overview")
    def overview():
        count = sum(1 for _ in recovery.iterdir()) if recovery.is_dir() else 0
        from . import task_archive

        found = index.overview(root)
        task_archive.mark(found["tasks"], index.list_entries(root))
        old = {id(t) for t in task_archive.stale(found["tasks"], task_archive.OLD_DAYS)}
        for t in found["tasks"]:
            t["stale"] = id(t) in old and not t["archived"]
        return {**found, "quotas": quota_rows(state.cfg), "providers": quota_providers(state.cfg),
                "recovery_count": count}

    @app.post("/api/recovery/open")
    def open_recovery():
        if not recovery.is_dir() or recovery.resolve().parent != ao.pending_dir.resolve():
            raise HTTPException(404, "Нет записей для восстановления")
        winshell.open_path(recovery)
        return {"ok": True}

    @app.get("/api/transcript/audio")
    def audio(rel: str, start: int = Query(0, ge=0), side: str = Query("", pattern="^(mic|sys)?$")):
        text = entry(rel).read_text(encoding="utf-8")
        tracks = [p for p in _tracks(ao.archive_dir, text) if not side or p.stem == side]
        return Response(clip(tracks, start), media_type="audio/wav",
                        headers={"Cache-Control": "no-store"})

    @app.post("/api/transcript/project")
    def project(body: dict = Body(...)):
        path = entry(body.get("rel", ""))
        if not isinstance(body.get("project"), str):
            raise HTTPException(400, "Укажите название проекта")
        value = clean_title(body["project"])
        with lock_for(path):
            md = path.read_text(encoding="utf-8")
            head, sep, rest = md.partition("\n---")
            if not sep or not head.startswith("---\n"):
                raise HTTPException(400, "В документе нет шапки")
            line = f'project: "{value}"' if value else "project:"
            if "project" in parse_frontmatter(md):
                head = re.sub(r"(?m)^project:.*$", lambda _: line, head, count=1)
            else:
                head += "\n" + line
            write_text(path, head + sep + rest)
        return {"ok": True, "project": value}

    @app.post("/api/tasks/archive")
    def archive_tasks(body: dict = Body(...)):
        from . import task_archive

        try:
            return {"changed": _archive(task_archive, body)}
        except (OSError, ValueError, AttributeError, TypeError) as e:
            raise HTTPException(500, "Не удалось прочитать или записать список убранных задач") from e

    def _archive(task_archive, body):
        if body.get("restore") is True:
            return task_archive.restore()
        one = body.get("task")
        tasks, entries = index.tasks(root), index.list_entries(root)
        if isinstance(one, dict):
            tasks = [t for t in tasks if t["rel"] == one.get("rel") and t["text"] == one.get("text")]
            if not tasks:
                raise HTTPException(409, "Задачи изменились. Обновите список")
            return task_archive.put(tasks, entries)
        if body.get("stale") is not True:
            raise HTTPException(400, "Укажите, какие задачи убрать")
        return task_archive.put(task_archive.stale(tasks, task_archive.OLD_DAYS), entries)

    @app.post("/api/ask")
    def ask_meetings(body: dict = Body(default={})):
        from . import recall
        from .ai.enhance import ai_allowed
        from .ai.llm import LLMError

        question = body.get("question")
        if not isinstance(question, str) or not question.strip():
            raise HTTPException(400, "Напишите вопрос")
        if len(question) > recall.MAX_QUESTION:
            raise HTTPException(400, f"Слишком длинно, можно до {recall.MAX_QUESTION} знаков")
        rel = body.get("rel", "")                    # пусто — по всем встречам
        if not isinstance(rel, str):
            raise HTTPException(400, "Встреча указана неверно")
        cloud = ai_allowed(state.cfg)
        try:
            return recall.ask(root, question, state.cfg, cloud=cloud, rel=rel)
        except (LLMError, CloudBlocked):         # отрывки полезны и без ответа
            return {**recall.ask(root, question, state.cfg, cloud=False, rel=rel), "failed": True}

    @app.get("/api/brief")
    def brief_for_call(project: str = "", person: str = ""):
        from . import brief

        return brief.for_call(root, project, person)

    @app.get("/api/transcript/figures")
    def meeting_figures(rel: str):
        from . import figures
        from .ai.enhance import raw_path

        path = entry(rel)
        try:
            raw = raw_path(path).read_text(encoding="utf-8")
        except OSError:
            raw = None
        return figures.check(path.read_text(encoding="utf-8"), raw)

    @app.get("/api/transcript/projects")
    def project_hints(rel: str):
        from . import projects

        entry(rel)
        return {"projects": projects.for_meeting(root, rel)}

    @app.post("/api/agreements/check")
    def agreements_check():
        from . import agreements
        from .ai.enhance import ai_allowed
        from .ai.llm import LLMError

        if not ai_allowed(state.cfg):
            raise HTTPException(400, "ИИ-обработка выключена, нет ключа Groq или включён приватный режим")
        try:
            return {"checked": agreements.check_guesses(root, state.cfg)}
        except LLMError:
            raise HTTPException(503, "Groq не ответил или лимит на сегодня исчерпан. Попробуйте позже.")

    @app.get("/api/agreements")
    def agreements_list():
        from . import agreements

        found = agreements.overview(root)
        for chain in found:
            for step in chain["steps"]:
                path = resolve_entry(root, step["rel"])
                step["changes"] = i18n.deep(step["changes"], ("name",))
                try:
                    step["source"] = path and agreements.source(path.read_text(encoding="utf-8"), step["what"])
                except OSError:
                    step["source"] = None
        return {"chains": found, "rejected": agreements.rejected()}

    @app.post("/api/agreements/restore")
    def agreements_restore():
        from . import agreements

        agreements.restore()
        return {"ok": True}

    @app.post("/api/agreements/link")
    def agreements_link(body: dict = Body(...)):
        from . import agreements

        a, b, same = body.get("a"), body.get("b"), body.get("same")
        if not (isinstance(a, str) and isinstance(b, str) and a and b and a != b and isinstance(same, bool)):
            raise HTTPException(400, "Не удалось понять ответ")
        agreements.decide(a, b, same)
        return {"ok": True}

    @app.get("/api/series/compare")
    def compare(rel: str):
        entry(rel)
        return comparison(root, rel)

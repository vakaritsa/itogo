"""FastAPI-приложение журнала: состояние, записи, чтение, команды управления."""
from __future__ import annotations

from pathlib import Path

import io
import json
import subprocess
import threading
from urllib.parse import quote, urlsplit

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FunctionLoader, select_autoescape

from .atomic import lock_for, write_text
from .capture.recorder import KINDS
from . import library_api
from . import brand, history, i18n, keys, local_tools, sensitive, settings, share, updates, vocab, voices, winshell
from .ai.enhance import raw_path
from .privacy import enabled, is_private
from .journal import (RenameError, check_task, clean_title, list_entries, parse_frontmatter, read_entry, rename_file,
                      rename_speaker, resolve_entry, set_title, speakers)

LOCAL_HOSTS = ("127.0.0.1", "localhost", "testserver")   # последний — тесты
PAGES = Path(__file__).parent / "templates"


def _templates(language: str) -> Jinja2Templates:
    """Свой набор страниц на каждый язык: русские куски заменяются до сборки страницы."""
    def load(name):
        path = PAGES / name
        text, seen = path.read_text(encoding="utf-8"), path.stat().st_mtime
        return (text if language == i18n.RU else i18n.english_page(text)), None, lambda: path.stat().st_mtime == seen
    return Jinja2Templates(env=Environment(loader=FunctionLoader(load), autoescape=select_autoescape()))


TEMPLATES = {language: _templates(language) for language in (i18n.RU, i18n.EN)}


def _page(request, name: str, context: dict):
    return TEMPLATES[i18n.language()].TemplateResponse(request, name, context)


def build_app(state) -> FastAPI:
    app = FastAPI(title="Журнал поступлений")

    shown = {"intro": False}

    @app.middleware("http")
    async def only_local(request: Request, call_next):
        # Журнал и ключи — только для самой программы: страница в браузере не
        # должна достучаться сюда ни чужим Origin, ни подменой имени хоста.
        host = request.headers.get("host", "").rsplit(":", 1)[0]
        origin = request.headers.get("origin")
        if host not in LOCAL_HOSTS or (
                origin and urlsplit(origin).netloc != request.headers.get("host")):
            return JSONResponse({"detail": "Доступ только с этого компьютера"},
                                status_code=403)
        return await call_next(request)

    @app.exception_handler(HTTPException)
    async def told(request: Request, exc: HTTPException):
        return JSONResponse({"detail": i18n.tr(exc.detail)}, status_code=exc.status_code)

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request, glass: bool = False):
        # заставка — один раз за запуск программы, а не при каждом открытии окна
        intro, shown["intro"] = not shown["intro"], True
        return _page(request, "panel.html",
                                          {"name": brand.NAME, "mark": brand.MARK,
                                           "glass": glass, "intro": intro,
                                           "side_width": int(getattr(state.cfg, "side_width", 306)), "side_folded": bool(getattr(state.cfg, "side_folded", False)),
                                           "tour": "tour" not in str(getattr(state.cfg, "seen_hints", "")).split(",")})

    @app.get("/api/state")
    def api_state(full: bool = True):
        found = state.snapshot(full=full)
        for part in ("recorder", "intake", "ai"):            # только сообщения программы, не имена встреч
            found[part] = i18n.deep(found[part], ("error", "audio_warning", "device_error"))
        found["language"] = i18n.language()
        if found["dictation"]:
            found["dictation"]["hotkey"] = i18n.tr(found["dictation"]["hotkey"])
        found["ai"]["errors"] = {rel: i18n.tr(text) for rel, text in found["ai"]["errors"].items()}
        return found

    library_api.register(app, state)

    @app.get("/api/transcript", response_class=PlainTextResponse)
    def api_transcript(rel: str):
        text = read_entry(state.cfg.always_on.root, rel)
        if text is None:
            return PlainTextResponse("Не найдено", status_code=404)
        return text

    @app.post("/api/pause")
    def api_pause():
        state.pause()
        return {"ok": True}

    @app.post("/api/resume")
    def api_resume():
        state.resume()
        return {"ok": True}

    @app.post("/api/stop")
    def api_stop():
        state.end_current()
        return {"ok": True}

    # --- панелька записи ---
    @app.get("/toolbar", response_class=HTMLResponse)
    def toolbar(request: Request):
        return _page(request, "toolbar.html",
                                          {"name": brand.NAME, "mark": brand.MARK})

    @app.post("/api/record/start")
    def api_record_start(body: dict = Body(default={})):
        kind = (body or {}).get("kind", "meeting")
        if kind not in KINDS:
            return JSONResponse({"error": f"неизвестный вид записи: {kind}"},
                                status_code=400)
        return {"ok": state.start_recording(kind)}

    @app.post("/api/record/stop")
    def api_record_stop():
        state.stop_recording()
        return {"ok": True}

    @app.post("/api/record/pause")
    def api_record_pause():
        state.pause()
        return {"ok": True}

    @app.post("/api/record/resume")
    def api_record_resume():
        state.resume()
        return {"ok": True}

    @app.post("/api/record/keep")
    def api_record_keep():
        state.keep_recording()
        return {"ok": True}

    @app.post("/api/prompt/accept")
    def api_prompt_accept():
        return {"ok": state.accept_prompt()}

    @app.post("/api/prompt/dismiss")
    def api_prompt_dismiss():
        state.dismiss_prompt()
        return {"ok": True}

    # --- журнал: действия с транскриптами ---
    def _entry(body: dict):
        path = resolve_entry(state.cfg.always_on.root, (body or {}).get("rel", ""))
        if path is None:
            raise HTTPException(404, "Транскрипт не найден")
        return path

    @app.get("/api/transcript/speakers")
    def api_speakers(rel: str):
        path = _entry({"rel": rel})
        return speakers(path.read_text(encoding="utf-8"))

    @app.post("/api/transcript/open")
    def api_transcript_open(body: dict = Body(default={})):
        winshell.open_path(_entry(body))
        return {"ok": True}

    @app.post("/api/transcript/reveal")
    def api_transcript_reveal(body: dict = Body(default={})):
        winshell.reveal(_entry(body))
        return {"ok": True}

    @app.post("/api/transcript/delete")
    def api_transcript_delete(body: dict = Body(default={})):
        """Вместе с исходником без правок: в нём весь текст той же встречи."""
        path = _entry(body)
        with lock_for(path):
            raw = raw_path(path)
            if raw.exists():
                winshell.to_recycle_bin(raw)
            winshell.to_recycle_bin(path)
        return {"ok": True}

    @app.post("/api/transcript/rename_speaker")
    def api_rename_speaker(body: dict = Body(default={})):
        path = _entry(body)
        with lock_for(path):
            try:
                text = rename_speaker(path.read_text(encoding="utf-8"),
                                      str(body.get("old", "")), str(body.get("new", "")))
            except RenameError as e:
                raise HTTPException(400, str(e))
            session = voices.session_dir(state.cfg.always_on.archive_dir, text)
            if session is not None and getattr(state.cfg, "voice_names", True):
                try:
                    voices.remember(session, path.read_text(encoding="utf-8"),
                                    str(body["old"]), str(body["new"]).strip())
                except OSError:
                    pass                        # имя в тексте важнее отпечатка
            write_text(path, text, encoding="utf-8")
            # исходник подписываем так же — иначе повторная обработка вернёт «Спикер 1»
            raw = raw_path(path)
            if raw.exists():
                try:
                    write_text(raw, rename_speaker(raw.read_text(encoding="utf-8"),
                                                  str(body.get("old", "")),
                                                  str(body.get("new", ""))), encoding="utf-8")
                except RenameError:
                    pass
        return {"ok": True}

    @app.post("/api/transcript/enhance")
    def api_transcript_enhance(body: dict = Body(default={})):
        from .ai.enhance import ai_allowed

        path = _entry(body)
        if not ai_allowed(state.cfg):
            raise HTTPException(400, "ИИ-обработка выключена, нет ключа Groq "
                                     "или включён приватный режим")
        if is_private(path.read_text(encoding="utf-8")):
            raise HTTPException(400, "Встреча записана в приватном режиме. Сначала разрешите её отправку.")
        threading.Thread(target=state.enhance, args=(path,), daemon=True).start()
        return {"ok": True}

    @app.get("/api/transcript/people")
    def api_people(rel: str):
        """Неподписанные участники: подсказка имени и можно ли послушать голос."""
        md = _entry({"rel": rel}).read_text(encoding="utf-8")
        here = speakers(md)
        session = voices.session_dir(state.cfg.always_on.archive_dir, md)
        use = getattr(state.cfg, "voice_names", True)
        prints = voices.prints(session) if session and use else {}
        parts = voices.spans(session, md) if session else {}
        try:
            hints = json.loads(parse_frontmatter(md).get("names") or "{}")
        except ValueError:
            hints = {}
        out, taken = [], set(here)
        for who in filter(voices.is_unnamed, here):
            name = who in prints and voices.guess(prints[who], exclude=taken)
            how = "voice"
            if not name:
                name, how = hints.get(who), "text"
            if name in taken:
                name = None
            if name:
                taken.add(name)
            out.append({"who": who, "guess": name or None, "how": how, "sample": who in parts})
        return {"people": out, "known": voices.known() if use else [],
                "voice": use and local_tools.can_voice()}

    @app.get("/api/transcript/sample")
    def api_sample(rel: str, who: str):
        md = _entry({"rel": rel}).read_text(encoding="utf-8")
        session = voices.session_dir(state.cfg.always_on.archive_dir, md)
        buf = io.BytesIO()
        if session is None or not voices.sample(session, md, who, buf):
            raise HTTPException(404, "Аудио этой встречи уже удалено")
        return Response(buf.getvalue(), media_type="audio/wav")

    @app.post("/api/voices/forget")
    def api_voices_forget():
        voices.forget_all()
        return {"ok": True}

    @app.post("/api/done/{what}")
    def api_done(what: str):
        state.close_done(show=what == "open")
        return {"ok": True}

    @app.post("/api/focus")
    def api_focus():
        return {"rel": state.take_focus()}

    @app.get("/api/series/suggest")
    def api_series_suggest(rel: str):
        from . import series

        entries = list_entries(state.cfg.always_on.root)
        entry = next((e for e in entries if e["rel"] == rel), None)
        return {"series": i18n.deep(entry and series.suggest(entry, entries), ("days",))}

    @app.post("/api/series")
    def api_series(body: dict = Body(default={})):
        """name — назвать серию и её встречи, ignore — «не повторяется»."""
        from . import series

        if body.get("ignore"):
            series.ignore(str(body["ignore"]))
            return {"ok": True}
        root = state.cfg.always_on.root
        entries = list_entries(root)
        entry = next((e for e in entries if e["rel"] == body.get("rel")), None)
        if entry is None:
            raise HTTPException(404, "Встреча не найдена")
        moved = series.name(entry, entries, str(body.get("name", "")), root)
        if not moved:
            raise HTTPException(400, "Название не может быть пустым")
        # открытая встреча тоже переименована: ищем её по дате в имени файла
        stem = Path(entry["rel"]).name[:16]
        mine = next((m for m in moved if Path(m).name.startswith(stem)), entry["rel"])
        return {"count": len(moved), "rel": mine}

    @app.post("/api/transcript/title")
    def api_transcript_title(body: dict = Body(default={})):
        path = _entry(body)
        title = clean_title(body.get("title", ""))
        if not title:
            raise HTTPException(400, "Название не может быть пустым")
        with lock_for(path):
            write_text(path, set_title(path.read_text(encoding="utf-8"), title), encoding="utf-8")
            path = rename_file(path)
        return {"rel": f"{path.parent.name}/{path.name}"}

    @app.post("/api/transcript/task")
    def api_transcript_task(body: dict = Body(default={})):
        path = _entry(body)
        with lock_for(path):
            try:
                from .tasks import read_tasks

                md = path.read_text(encoding="utf-8")
                number = int(body.get("index", -1))
                if not body.get("key") and "expected_text" in body:
                    tasks = read_tasks(md)
                    if (not 0 <= number < len(tasks)
                            or tasks[number]["text"] != body["expected_text"]):
                        raise HTTPException(409, "Задачи изменились. Обновите запись")
                text = check_task(md, number, bool(body.get("done")), key=body.get("key"))
            except (ValueError, TypeError) as e:
                raise HTTPException(400, "Такой задачи нет — обновите запись") from e
            write_text(path, text, encoding="utf-8")
        return {"ok": True}

    @app.post("/api/transcript/share")
    def api_transcript_share(body: dict = Body(default={})):
        """text — вернуть текст; file / txt — файл Word или .txt в буфер обмена;
        reveal — показать файл Word; mail — открыть письмо."""
        path = _entry(body)
        md = path.read_text(encoding="utf-8")
        parts = [p for p in share.PARTS if p in (body.get("parts") or [])]
        action = body.get("action", "text")
        own = getattr(state.cfg, "share_words", "")
        hide = sensitive.pattern(own) if body.get("hide") is True else None
        # буфер помнит путь к файлу: другая версия не должна лечь на место скопированной
        some = "" if parts == list(share.PARTS) else " — " + ", ".join(map(i18n.label, parts)).lower() if parts else ""
        stem = path.stem + some + (i18n.tr(" (для отправки)") if hide else "")
        if action == "text":
            d = share.collect(md, parts)
            return {"text": share.as_text(md, parts, hide),
                    "warnings": sensitive.find([("Участники", d["people"].split(", ")), *d["sections"]], d["title"], own)}
        try:
            if action == "mail":
                title = share.collect(md, parts)["title"]
                winshell.open_url(f"mailto:?subject={quote(title)}")
                return {"ok": True}
            if action == "txt":
                doc = share.write_txt(md, parts, state.cfg.always_on.root / "export"
                                      / f"{stem}.txt", hide)
                winshell.copy_file(doc)
                return {"file": doc.name}
            if action in ("file", "reveal"):
                doc = share.write_docx(md, parts, state.cfg.always_on.root / "export"
                                       / f"{stem}.docx", hide)
                (winshell.copy_file if action == "file" else winshell.reveal)(doc)
                return {"file": doc.name}
        except PermissionError as e:
            raise HTTPException(409, "Документ открыт в Word. Закройте его и повторите") from e
        except (OSError, subprocess.SubprocessError) as e:
            raise HTTPException(500, f"Не получилось: {e}") from e
        raise HTTPException(400, "неизвестное действие")

    # --- словарь ---
    @app.get("/api/dictionary")
    def api_dictionary():
        return vocab.summary(state.cfg)

    def _save_dictionary(entries):
        try:
            vocab.save(entries)
        except vocab.VocabError as e:
            raise HTTPException(400, str(e)) from e
        except OSError as e:
            raise HTTPException(500, f"Не получилось сохранить словарь: {e}") from e
        return vocab.summary(state.cfg)

    @app.post("/api/dictionary")
    def api_dictionary_save(body: dict = Body(default={})):
        entries = (body or {}).get("entries")
        if not isinstance(entries, list):
            raise HTTPException(400, "нужен список entries")
        return _save_dictionary(entries)

    @app.post("/api/dictionary/import")
    def api_dictionary_import(body: dict = Body(default={})):
        new = vocab.parse_import(str((body or {}).get("text", "")))
        if not new:
            raise HTTPException(400, "В тексте нет ни одного слова")
        before = len(vocab.current(state.cfg))
        out = _save_dictionary(vocab.current(state.cfg) + new)
        out["added"] = len(out["entries"]) - before
        return out

    @app.post("/api/dictionary/corrections")
    def api_dictionary_corrections(body: dict = Body(default={})):
        old, new = body.get("old"), body.get("new")
        if not isinstance(old, str) or not isinstance(new, str) or max(len(old), len(new)) > 5000:
            raise HTTPException(400, "нужны два текста до 5000 знаков")
        return {"pairs": vocab.corrections(old, new)}

    @app.post("/api/open_folder")
    def api_open_folder():
        root = state.cfg.always_on.root
        root.mkdir(parents=True, exist_ok=True)
        winshell.open_path(root)
        return {"ok": True}

    @app.post("/api/import")
    def api_import(file: UploadFile = File(...), private: bool = Form(False)):
        """Готовый аудиофайл — в очередь на расшифровку."""
        import tempfile

        from .importer import import_file

        private = private or enabled(state.cfg)      # режим могли выключить, пока файл копировался
        name = Path(file.filename or "запись").name
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / ("audio" + Path(name).suffix)
            with src.open("wb") as f:
                while chunk := file.file.read(1 << 20):
                    f.write(chunk)
            try:
                session = import_file(src, state.cfg.always_on.pending_dir,
                                      title=Path(name).stem,
                                      private=private or enabled(state.cfg))
            except RuntimeError as e:
                print(f"Импорт: {e}")
                raise HTTPException(400, f"Не удалось прочитать звук из «{name}». Возможно, это не аудио или файл повреждён.") from e
        return {"ok": True, "session": session.dir.name}

    # --- приёмка ---
    @app.post("/api/record/cancel")
    def api_stop_without_transcription(body: dict = Body(default={})):
        if not state.cancel_recording(str((body or {}).get("name", ""))):
            raise HTTPException(409, "Запись уже завершена или недоступна")
        return {"ok": True}

    @app.post("/api/intake/cancel")
    def api_intake_cancel(body: dict = Body(default={})):
        if not state.cancel_intake(str((body or {}).get("name", ""))):
            raise HTTPException(409, "Расшифровка уже завершена или запись недоступна")
        return {"ok": True}

    @app.post("/api/intake/retry")
    def api_intake_retry(body: dict = Body(default={})):
        return {"ok": state.retry_intake(str((body or {}).get("name", "")))}

    @app.get("/api/transcript/translation")
    def api_translation(rel: str):
        """Перевод английских реплик на этом компьютере. Файл встречи не меняется."""
        from . import offline_mt
        from .ai.enhance import parse

        if not offline_mt.installed():
            raise HTTPException(400, "Сначала скачайте модель перевода: Настройки, «Доступы».")
        turns = parse(_entry({"rel": rel}).read_text(encoding="utf-8"))[1]
        english = [i for i, t in enumerate(turns) if offline_mt.is_english(t.text)]
        done = offline_mt.translate([turns[i].text for i in english],
                                    offline_mt.parse_terms(state.cfg.live_terms)) if english else []
        return {"turns": dict(zip(map(str, english), done))}

    @app.post("/api/intake/allow_cloud")
    def api_intake_allow(body: dict = Body(default={})):
        return {"ok": state.allow_intake(str((body or {}).get("name", "")))}

    @app.post("/api/transcript/allow_cloud")
    def api_transcript_allow(body: dict = Body(default={})):
        from .atomic import lock_for, write_text
        from .privacy import allow_cloud

        path = _entry(body)
        with lock_for(path):
            md = path.read_text(encoding="utf-8")
            session = parse_frontmatter(md).get("session", "")
            if not session or session != str(body.get("session", "")):
                raise HTTPException(409, "Файл уже занят другой встречей. Откройте её заново.")
            write_text(path, allow_cloud(md))
        threading.Thread(target=state.enhance, args=(path,), daemon=True).start()
        return {"ok": True}

    @app.post("/api/intake/delete")
    def api_intake_delete(body: dict = Body(default={})):
        return {"ok": state.delete_intake(str((body or {}).get("name", "")))}

    # --- настройки ---
    @app.get("/api/settings")
    def api_settings():
        return settings.read(state)

    @app.post("/api/settings")
    def api_settings_set(body: dict = Body(default={})):
        try:
            return settings.apply(state, body or {})
        except settings.SettingsError as e:
            raise HTTPException(400, str(e))
        except (OSError, FileNotFoundError, subprocess.CalledProcessError) as e:
            raise HTTPException(500, f"Не получилось: {e}")

    @app.post("/api/keys")
    def api_keys(body: dict = Body(default={})):
        try:
            out = keys.store(state.cfg, str(body.get("name", "")), str(body.get("value", "")))
            if body.get("value"):
                state.retry_all()               # записи, которым не хватало ключа
            return out
        except keys.KeyRejected as e:
            raise HTTPException(400, str(e)) from e

    # --- панелька ---
    @app.post("/api/toolbar/close")
    def api_toolbar_close():
        state.toolbar_close()
        return {"ok": True}

    @app.post("/api/toolbar/expand")
    def api_toolbar_expand():
        state.toolbar_expand()
        return {"ok": True}

    @app.post("/api/toolbar/drag")
    def api_toolbar_drag(body: dict = Body(default={})):
        """Мышь потянула кружок. Дальше окно само идёт за курсором, пока кнопка нажата."""
        dx, dy = body.get("dx"), body.get("dy")
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 500 for v in (dx, dy)):
            raise HTTPException(400, "Непонятное место")
        state.toolbar_drag = (float(dx), float(dy))
        return {"ok": True}

    @app.post("/api/toolbar/fold")
    def api_toolbar_fold():
        state.toolbar_fold()
        return {"ok": True}

    @app.post("/api/show_toolbar")
    def api_show_toolbar():
        state.show_toolbar()
        return {"ok": True}

    @app.get("/api/dictation/history")
    def dictation_history():
        d = state.dictation
        return {"on": state.cfg.dictation_history, "items": d.history.items() if d else [],
                "last": d.recent() if d else ""}

    def _forget_said(id):
        try:
            if state.dictation:
                state.dictation.forget_said(id)
        except OSError as e:
            raise HTTPException(409, "Файл истории занят. Повторите через несколько секунд") from e
        return {"ok": True}

    @app.post("/api/dictation/history/clear")
    def dictation_history_clear():
        return _forget_said(None)

    @app.post("/api/dictation/history/delete")
    def dictation_history_delete(body: dict = Body(default={})):
        return _forget_said(str(body.get("id", "")))

    # --- история живого перевода ---
    def _past(id) -> dict:
        got = history.read_live(state.cfg, id)
        if got is None:
            raise HTTPException(404, "Этого перевода уже нет в истории")
        return got

    @app.get("/api/live/history")
    def live_history():
        return {"on": state.cfg.live_history, "items": history.list_live(state.cfg)}

    @app.get("/api/live/history/{id}")
    def live_history_one(id: str):
        return _past(id)

    @app.post("/api/live/history/{id}/{action}")
    def live_history_do(id: str, action: str):
        got = _past(id)
        md = history.live_markdown(got)
        if action == "text":
            return {"text": share.as_text(md, ("Разговор",))}
        if action not in ("word", "delete"):
            raise HTTPException(404, "Нет такого действия")
        try:
            if action == "delete":
                return {"ok": history.delete_live(state.cfg, id)}
            doc = share.write_docx(md, ("Разговор",), state.cfg.always_on.root / "export"
                                   / i18n.tr(f"Живой перевод {id}.docx"))
            winshell.copy_file(doc)
            return {"file": doc.name}
        except PermissionError as e:
            raise HTTPException(409, "Файл занят другой программой. Закройте его и повторите") from e
        except (OSError, subprocess.SubprocessError) as e:
            raise HTTPException(500, f"Не получилось: {e}") from e

    # --- живой перевод ---
    @app.get("/live", response_class=HTMLResponse)
    def live_page(request: Request):
        return _page(request, "live.html", {})

    @app.get("/api/live")
    def live_status(after: int = 0):
        return {**i18n.deep(state.live_status(after), ("error", "notice")), "language": i18n.language()}

    @app.post("/api/cloud/check")
    def cloud_check():
        if enabled(state.cfg):
            raise HTTPException(400, "Включён режим «Ничего не отправлять в интернет»")
        return {"services": keys.reach(state.cfg), "proxy": bool(state.cfg.cloud_proxy), "relay": state.cfg.use_relay}

    # --- локальные инструменты ---
    @app.get("/api/tools")
    def tools_status():
        return i18n.deep(local_tools.status(state.cfg))

    @app.post("/api/tools/{action}")
    def tools_action(action: str, body: dict = Body(default={})):
        name, live = str(body.get("id", "")), state.live
        try:
            if action == "get":
                local_tools.get(name, state.cfg, ready=state.catch_up_voices if name == "voice" else None)
            elif action == "cancel":
                local_tools.cancel()
            elif action == "remove":
                local_tools.remove(name, state.cfg, live=live is not None and not live.stopped.is_set())
            else:
                raise HTTPException(404, "Нет такой команды")
        except local_tools.ToolError as e:
            raise HTTPException(409, str(e)) from e
        return i18n.deep(local_tools.status(state.cfg))

    @app.post("/api/support")
    def support():
        """Страница доната. Адрес только наш, из окна его не передают."""
        if not brand.SUPPORT_URL:
            raise HTTPException(404, "Ссылки для поддержки пока нет")
        winshell.open_url(brand.SUPPORT_URL)
        return {"ok": True}

    # --- обновления ---
    @app.get("/api/update")
    def update_status():
        return i18n.deep(updates.status(), ("error",))

    @app.post("/api/update/{action}")
    def update_action(action: str):
        try:
            if action == "check":
                return i18n.deep(updates.check(state.cfg), ("error",))
            if action == "get":
                updates.get(state.cfg)
            elif action == "cancel":
                updates.cancel()
            elif action == "install":
                updates.install(state)
            elif action == "page":
                winshell.open_url(updates.PAGE)
            else:
                raise HTTPException(404, "Нет такой команды")
        except updates.UpdateError as e:
            raise HTTPException(409, str(e)) from e
        return i18n.deep(updates.status(), ("error",))

    @app.post("/api/selfcheck")
    def self_check():
        from . import selfcheck

        return {"rows": i18n.deep(selfcheck.run(state))}

    @app.post("/api/live/reply")
    def live_reply(body: dict = Body(default={})):
        """Ответ собеседнику: русская фраза → английская. Уходит только она, без разговора."""
        from . import english
        from .ai.llm import LLMError
        from .privacy import CloudBlocked, enabled

        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            raise HTTPException(400, "Напишите ответ по-русски")
        if len(text) > english.MAX_CHARS:
            raise HTTPException(400, f"Слишком длинно, можно до {english.MAX_CHARS} знаков")
        if not state.cfg.groq_api_key or enabled(state.cfg):
            raise HTTPException(400, "Ответ переводит Groq: нужен ключ и выключенный приватный режим")
        try:
            ready = english.translate(text, state.cfg)
        except CloudBlocked as e:
            raise HTTPException(400, "Включён приватный режим") from e
        except (LLMError, ValueError) as e:
            raise HTTPException(503, "Groq не ответил или лимит исчерпан. Попробуйте ещё раз") from e
        return {"text": ready, "check": not english.numbers_kept(text, ready)}

    @app.post("/api/live/gist")
    def live_gist():
        """Что просит собеседник. Уходят его последние реплики, один запрос по кнопке."""
        from . import gist
        from .ai.llm import LLMError
        from .privacy import CloudBlocked, enabled

        live = state.live
        if live is None or not live.lines:
            raise HTTPException(400, "Собеседник ещё ничего не сказал")
        if not state.cfg.groq_api_key or enabled(state.cfg):
            raise HTTPException(400, "Нужен ключ Groq и выключенный приватный режим")
        with live.lock:
            lines = list(live.lines)
        try:
            return {"items": gist.wants(lines, state.cfg, live.clock() - live.started)}
        except CloudBlocked as e:
            raise HTTPException(400, "Включён приватный режим") from e
        except LLMError as e:
            raise HTTPException(503, "Groq не ответил или лимит исчерпан. Попробуйте ещё раз") from e

    @app.post("/api/live/{action}")
    def live_action(action: str):
        from .live import LiveError

        starts = {"open": state.on_open_live, "start": state.live_start}
        if starts.get(action) is not None:
            try:
                starts[action]()
            except LiveError as exc:
                raise HTTPException(400, str(exc))
        elif action == "stop":
            state.live_stop()
        else:
            raise HTTPException(404, "Нет такого действия")
        return {"ok": True}

    @app.post("/api/open_journal")
    def api_open_journal():
        state.open_journal()
        return {"ok": True}

    return app

"""FastAPI-приложение журнала: состояние, записи, чтение, команды управления."""
from __future__ import annotations

from pathlib import Path

import io
import json
import subprocess
import threading
from urllib.parse import quote, urlsplit

from fastapi import Body, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.templating import Jinja2Templates

from .atomic import lock_for, write_text
from .capture.recorder import KINDS
from . import library_api
from . import brand, keys, settings, share, vocab, voices, winshell
from .ai.enhance import raw_path
from .journal import (RenameError, check_task, clean_title, list_entries, parse_frontmatter, read_entry, rename_file,
                      rename_speaker, resolve_entry, set_title, speakers)

LOCAL_HOSTS = ("127.0.0.1", "localhost", "testserver")   # последний — тесты
TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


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

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request, glass: bool = False):
        # заставка — один раз за запуск программы, а не при каждом открытии окна
        intro, shown["intro"] = not shown["intro"], True
        return TEMPLATES.TemplateResponse(request, "panel.html",
                                          {"name": brand.NAME, "mark": brand.MARK,
                                           "glass": glass, "intro": intro})

    @app.get("/api/state")
    def api_state(full: bool = True):
        return state.snapshot(full=full)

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
        return TEMPLATES.TemplateResponse(request, "toolbar.html",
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
        winshell.to_recycle_bin(_entry(body))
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
                "voice": use and settings.local_models()}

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
        return {"series": entry and series.suggest(entry, entries)}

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
        if action == "text":
            return {"text": share.as_text(md, parts)}
        try:
            if action == "mail":
                title = share.collect(md, parts)["title"]
                winshell.open_url(f"mailto:?subject={quote(title)}")
                return {"ok": True}
            if action == "txt":
                doc = share.write_txt(md, parts, state.cfg.always_on.root / "export"
                                      / f"{path.stem}.txt")
                winshell.copy_file(doc)
                return {"file": doc.name}
            if action in ("file", "reveal"):
                doc = share.write_docx(md, parts, state.cfg.always_on.root / "export"
                                       / f"{path.stem}.docx")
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

    @app.post("/api/open_folder")
    def api_open_folder():
        root = state.cfg.always_on.root
        root.mkdir(parents=True, exist_ok=True)
        winshell.open_path(root)
        return {"ok": True}

    @app.post("/api/import")
    def api_import(file: UploadFile = File(...)):
        """Готовый аудиофайл — в очередь на расшифровку."""
        import tempfile

        from .importer import import_file

        name = Path(file.filename or "запись").name
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / ("audio" + Path(name).suffix)
            with src.open("wb") as f:
                while chunk := file.file.read(1 << 20):
                    f.write(chunk)
            try:
                session = import_file(src, state.cfg.always_on.pending_dir,
                                      title=Path(name).stem)
            except RuntimeError as e:
                raise HTTPException(400, str(e)) from e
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

    @app.post("/api/show_toolbar")
    def api_show_toolbar():
        state.show_toolbar()
        return {"ok": True}

    @app.post("/api/open_journal")
    def api_open_journal():
        state.open_journal()
        return {"ok": True}

    return app

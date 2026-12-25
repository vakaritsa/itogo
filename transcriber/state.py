"""Общее состояние приложения: живая запись, приёмка, подшитые транскрипты."""
from __future__ import annotations

import threading
from pathlib import Path

from . import updates
from .capture.session import META, Session
from .journal import list_entries
from .privacy import is_private


COLLAPSE_SEC = 12        # столько ждёт новое событие, пока его не заметили
FOLD_SEC = {"fast": 3, "slow": 12, "never": None}     # после мыши и ручного открытия
RETRY_AI_SEC = 1800       # лимит бесплатного Groq восстанавливается постепенно
RETRY_AI_MAX_SEC = 86400  # пауза удваивается: безнадёжный кусок не должен есть лимит вечно
DONE_SEC = 600           # столько висит «Итог готов», если его не тронули
HOVER_SEC = 0.15         # мышь задержалась на точке, а не пролетела мимо
HEARD_SEC = 30           # созвон живой: в эти секунды говорили обе стороны


class AppState:
    def __init__(self, cfg, recorder=None, watcher=None, detect_fn=None):
        self.cfg = cfg
        self.dictation = None
        self.recorder = recorder
        self.watcher = watcher            # MeetingWatcher или None
        self.detect_fn = detect_fn        # () -> название созвона или None
        self.on_open_journal = None       # ставит супервизор: открыть окно журнала
        self.on_language = None           # обновить меню в трее
        self.on_quit = None               # закрыть программу, как из меню
        self.on_open_live = None          # открыть окно живого перевода
        self.live = None                  # LiveTranslation, пока включён перевод
        self._live_run = 0
        self.on_show_toolbar = None       # показать панельку (повторный запуск)
        self.detect_enabled = True        # выключается в настройках на лету
        self._processing: str | None = None
        self._enhancing: set[str] = set()      # rel транскриптов в ИИ-обработке
        self._ai_errors: dict[str, str] = {}
        self._renamed: dict[str, str] = {}     # файл получил название: было → стало
        self._auto_named: dict[str, dict] = {}  # rel → {«Спикер 1»: «Михаил»}
        self._ai_next: dict[str, float] = {}    # rel → когда повторить ИИ
        self._ai_tries: dict[str, int] = {}     # rel → сколько повторов не помогли
        self._done: dict | None = None         # готовая встреча: rel, title, at
        self._focus: str | None = None         # что открыть в журнале
        self._meeting = {"app": None, "prompt": None}
        self._lock = threading.Lock()
        # панелька: закреплена кликом по трею / закрыта крестиком для события
        self._toolbar_pinned = False
        self._toolbar_closed = False
        self._toolbar_hidden_for: str | None = None
        self._toolbar_dot = False
        self._toolbar_event: str | None = None
        self._toolbar_touched: float | None = None
        self._toolbar_hover_since: float | None = None
        self._toolbar_fresh = True                    # программу только что запустили
        self.toolbar_drag: tuple[float, float] | None = None     # кружок потянули: где он под мышью
        self._toolbar_hand = False                    # открыли сами или уже заметили мышью
        self._toolbar_muted: str | None = None        # сбой звука, при котором панельку свернули сами
        self._toolbar_back: bool | None = None        # была ли точкой до диктовки или сбоя

    def set_processing(self, name: str | None) -> None:
        with self._lock:
            self._processing = name

    # --- живой перевод ---
    def live_start(self) -> None:
        """Включить перевод созвона. LiveError — чего не хватает."""
        from .live import LiveError, LiveTranslation

        if self.recorder is None:
            raise LiveError("Звук ещё не подключён. Попробуйте через несколько секунд.")
        if getattr(self.recorder, "recording_private", bool)():
            raise LiveError("Идёт приватная запись, её звук никуда не отправляется. "
                            "Живой перевод можно включить после неё.")
        with self._lock:
            if self.live is not None and not self.live.stopped.is_set():
                return
            log = None
            if self.cfg.live_history:
                from .history import LiveLog, folder

                log = LiveLog(folder(self.cfg) / "live")
            fresh = LiveTranslation(self.cfg, log=log)
            fresh.start()
            self.live, self._live_run = fresh, self._live_run + 1
            self.recorder.listener = fresh.feed
        if hasattr(self.recorder, "mark_foreign"):
            self.recorder.mark_foreign()

    def live_stop(self) -> None:
        with self._lock:
            if self.recorder is not None:
                self.recorder.listener = None
            if self.live is not None:
                self.live.stop()

    def live_close(self) -> None:
        """Окно закрыто или включён приватный режим. Текст остаётся только в «Истории»."""
        self.live_stop()
        with self._lock:
            closed, self.live = self.live, None
        if closed is not None and closed.local:
            from .offline_mt import release

            release()                    # модель занимает сотни мегабайт

    def live_status(self, after: int = 0) -> dict:
        with self._lock:
            live, run = self.live, self._live_run
        if live is None:
            return {"on": False, "run": run, "lines": [], "interim": "", "interim_ru": "",
                    "local": False, "error": "",
                    "notice": "", "minutes": 0}
        return {"on": not live.stopped.is_set(), "run": run, **live.snapshot(after)}

    # --- команды управления ---
    def pause(self) -> None:
        if self.recorder is not None:
            self.recorder.pause()

    def resume(self) -> None:
        if self.recorder is not None:
            self.recorder.resume()

    def keep_recording(self) -> None:
        """«Продолжить» в ответ на вопрос о долгой тишине."""
        if self.recorder is not None and hasattr(self.recorder, "keep_recording"):
            self.recorder.keep_recording()

    def end_current(self) -> None:
        if self.recorder is not None:
            self.recorder.end_current_segment()

    def start_recording(self, kind: str = "meeting",
                        source_app: str | None = None) -> bool:
        if self.recorder is None:
            return False
        if kind == "meeting" and source_app is None:
            # запись кнопкой посреди созвона — программу всё равно знаем
            with self._lock:
                source_app = self._meeting.get("app")
        return self.recorder.start_manual(kind, source_app=source_app)

    def stop_recording(self) -> None:
        if self.recorder is not None:
            self.recorder.stop_manual()
        # остановили посреди созвона — сами его больше не записываем
        if self.watcher is not None and self.watcher.meeting:
            self.watcher.dismiss()

    def cancel_recording(self, name: str) -> bool:
        if self.recorder is None or not name:
            return False
        if not self.recorder.stop_without_transcription(name):
            # Звонок мог завершиться сам между отрисовкой кнопки и нажатием.
            return self.cancel_intake(name)
        if self.watcher is not None and self.watcher.meeting:
            self.watcher.dismiss()
        return True

    def open_journal(self) -> None:
        if self.on_open_journal is not None:
            self.on_open_journal()

    def show_toolbar(self) -> None:
        self.toolbar_open()
        if self.on_show_toolbar is not None:
            self.on_show_toolbar()

    # --- ИИ-обработка ---
    def _ai_delay(self, rel: str) -> int:
        return min(RETRY_AI_SEC * 2 ** min(self._ai_tries.get(rel, 0), 10), RETRY_AI_MAX_SEC)

    def enhance(self, path: Path, enhance_fn=None, chat_fn=None) -> bool:
        """Грамотный текст и итоги для готового транскрипта. Ошибки — в журнал."""
        import logging
        import time

        from .ai.enhance import ai_allowed, enhance_file, make_chat

        path = Path(path)
        root = Path(self.cfg.always_on.root).resolve()
        rel = path.resolve().relative_to(root).as_posix()
        if enhance_fn is None and not ai_allowed(self.cfg):
            return False
        try:
            if is_private(path.read_text(encoding="utf-8")):
                return False
        except FileNotFoundError:            # удалили или переименовали, пока ждали очереди
            return False
        with self._lock:
            if rel in self._enhancing:
                return False
            self._enhancing.add(rel)
            self._ai_errors.pop(rel, None)
        try:
            fn = enhance_fn or enhance_file
            chat = chat_fn or make_chat(self.cfg)
            from . import vocab

            res = fn(path, chat, vocab.ai_glossary(self.cfg),
                     with_summary=getattr(self.cfg, "ai_summary", True))
            new = res.get("path")
            if new is not None and Path(new) != path:
                new_rel = Path(new).resolve().relative_to(root).as_posix()
                with self._lock:
                    self._renamed[rel] = new_rel
            else:
                new_rel = rel
            with self._lock:
                tries = self._ai_tries.pop(rel, 0)
                if res.get("failed_chunks"):
                    self._ai_tries[new_rel] = tries
                    delay = self._ai_delay(new_rel)
                    when = "полчаса" if delay < 3600 else f"{delay // 3600} ч"
                    self._ai_errors[new_rel] = f"ИИ обработал часть записи. Повторю через {when}."
                    self._ai_next[new_rel] = time.monotonic() + delay
            return True
        except FileNotFoundError:
            logging.info("ИИ-обработка остановлена: транскрипт удалён или перемещён")
            return False
        except Exception as e:
            logging.exception("ИИ-обработка %s", rel)
            with self._lock:
                self._ai_errors[rel] = f"{type(e).__name__}: {e}"
            return False
        finally:
            with self._lock:
                self._enhancing.discard(rel)

    # --- встреча готова ---
    def finish(self, path: Path, analyze_fn=None) -> None:
        """Транскрипт записан: голоса, ИИ-обработка, серия, сообщение на панельке."""
        import time

        from .work_queue import find_transcript

        from . import series
        from .journal import parse_frontmatter

        root = Path(self.cfg.always_on.root).resolve()
        path = Path(path)
        first = path.resolve().relative_to(root).as_posix()
        origin = parse_frontmatter(path.read_text(encoding="utf-8"))
        named = self.name_voices(path, analyze_fn)   # имена до ИИ: итоги пишутся по ним
        if not parse_frontmatter(path.read_text(encoding="utf-8")).get("ai"):
            self.enhance(path)
        with self._lock:
            rel = self._renamed.get(first, first)
        if not (root / rel).is_file():           # пока считали, переименовали или удалили
            found = origin.get("session") and find_transcript(
                path.parent, origin["session"], origin.get("queue_id"))
            if found:
                self.finish(found, analyze_fn)   # готовые этапы повторно не считаются
            return
        try:
            new = series.after_meeting(root / rel, root)
            new_rel = new.resolve().relative_to(root).as_posix()
            if new_rel != rel:
                with self._lock:
                    self._renamed[first] = self._renamed[rel] = new_rel
                rel = new_rel
        except OSError:
            pass
        md = (root / rel).read_text(encoding="utf-8")
        title = parse_frontmatter(md).get("title", "")
        if named:
            with self._lock:
                self._auto_named[rel] = named
        if title:                                # обрывки без темы не беспокоят
            with self._lock:
                self._done = {"rel": rel, "title": title, "at": time.monotonic()}

    def name_voices(self, path: Path, analyze_fn=None) -> dict[str, str]:
        """Посчитать голоса и подписать тех, кого программа уверенно узнала."""
        import logging

        from . import voices
        from .journal import rename_everywhere, speakers
        from .local_tools import can_voice

        if not getattr(self.cfg, "voice_names", True) or not (analyze_fn or can_voice()):
            return {}
        md = Path(path).read_text(encoding="utf-8")
        session = voices.session_dir(self.cfg.always_on.archive_dir, md)
        if session is None and "\nsession: " in md:
            session = voices.session_dir(self.cfg.always_on.pending_dir, md)
        if session is None:
            return {}
        ok = (analyze_fn(session, Path(path)) if analyze_fn else
              voices.analyze(session, Path(path), cfg=self.cfg))
        if not ok:
            logging.info("голоса не посчитаны: нет локальных моделей или сбой")
            return {}
        here, prints = speakers(md), voices.prints(session)
        named: dict[str, str] = {}
        for who in filter(voices.is_unnamed, here):
            if who not in prints:
                continue
            name = voices.guess(prints[who], exclude=set(here) | set(named.values()), sure=True)
            if name:
                named[who] = name
        for old, new in named.items():
            voices.remember(session, md, old, new)
            rename_everywhere(path, old, new)
        if named:
            logging.info("узнал по голосу: %s", ", ".join(named.values()))
        return named

    def catch_up_voices(self, days: int = 31, analyze_fn=None) -> int:
        """Модель голосов только что поставили: узнать собеседников в недавних встречах."""
        import logging
        from datetime import datetime, timedelta

        from .journal import parse_frontmatter, speakers
        from .voices import learn, prints, session_dir

        since, done = f"{datetime.now() - timedelta(days=days):%Y-%m-%d}", 0
        root = Path(self.cfg.always_on.root)
        for e in reversed(list_entries(root)):       # с ранних: кого запомнили, узнаем в следующих
            path = root / e["rel"]
            try:
                md = path.read_text(encoding="utf-8")
                if parse_frontmatter(md).get("date", "") < since:
                    continue
                session = session_dir(self.cfg.always_on.archive_dir, md)
                if session is None or prints(session):
                    continue
                done += bool(self.name_voices(path, analyze_fn))
                learn(session, speakers(path.read_text(encoding="utf-8")))
            except Exception:
                logging.exception("голоса в прошлой встрече")
        return done

    def retry_ai(self, now: float, enhance_fn=None) -> int:
        """Доделать ИИ-обработку, которую прервал лимит. Не чаще раза в RETRY_AI_SEC."""
        from .ai.enhance import ai_allowed
        from .index import ai_pending

        if enhance_fn is None and not ai_allowed(self.cfg):
            return 0
        root = Path(self.cfg.always_on.root)
        done = 0
        for e in ai_pending(root):
            if not e.get("ai_todo") or now < self._ai_next.get(e["rel"], 0):
                continue
            with self._lock:
                self._ai_next[e["rel"]] = now + self._ai_delay(e["rel"])
                self._ai_tries[e["rel"]] = self._ai_tries.get(e["rel"], 0) + 1
            if self.enhance(root / e["rel"], enhance_fn=enhance_fn):
                done += 1
        return done

    def done(self) -> dict | None:
        import time

        with self._lock:
            if self._done and time.monotonic() - self._done["at"] > DONE_SEC:
                self._done = None
            return dict(self._done) if self._done else None

    def close_done(self, show: bool) -> None:
        with self._lock:
            done, self._done = self._done, None
            if show and done:
                self._focus = done["rel"]
        if show and done:
            self.open_journal()

    def take_focus(self) -> str | None:
        with self._lock:
            rel, self._focus = self._focus, None
            return self._renamed.get(rel, rel)

    # --- приёмка: сбойные записи ---
    def _pending_session(self, name: str) -> Session | None:
        pending = Path(self.cfg.always_on.pending_dir).resolve()
        d = (pending / name).resolve()
        if not name or name != d.name or d.parent != pending or not (d / META).exists():
            return None
        return Session(dir=d)

    def allow_intake(self, name: str) -> bool:
        """Владелец разрешил отправить в облако именно эту запись."""
        s = self._pending_session(name)
        if s is None or not s.read_meta().get("private"):
            return False
        s.update_meta(private=False)
        self.retry_intake(name)
        return True

    def cancel_intake(self, name: str) -> bool:
        from .cancellation import MARKER
        from .work_queue import RESULT, queue_lock, read_queue_meta

        s = self._pending_session(name)
        if s is None:
            return False
        with queue_lock(s.dir) as locked:
            if not locked or (s.dir / RESULT).exists():
                return False
            meta = read_queue_meta(s)
            if not meta or meta["state"] not in ("ready", "failed"):
                return False
            (s.dir / MARKER).touch()
            return True

    def retry_intake(self, name: str, *, allow_cancelled: bool = True) -> bool:
        """Вернуть запись в очередь. Общая команда не снимает отмену."""
        from .cancellation import MARKER, cancelled
        from .work_queue import queue_lock

        s = self._pending_session(name)
        if s is None:
            return False
        with queue_lock(s.dir) as locked:
            if not locked:
                return False
            held = cancelled(s.dir)
            if held and not allow_cancelled:
                return False
            if not held and s.read_meta().get("state") != "failed":
                return False
            with self._lock:
                if self._processing == name:
                    return False
            s.update_meta(state="ready", attempts=0, offline=0, error=None, retry_at=None)
            if held:
                (s.dir / MARKER).unlink()
            return True

    def retry_all(self) -> int:
        return sum(self.retry_intake(i["name"], allow_cancelled=False) for i in self._intake()
                   if i["state"] in ("failed", "waiting"))

    def delete_intake(self, name: str, recycle_fn=None) -> bool:
        """Запись из приёмки — в Корзину (кроме той, что пишется или считается)."""
        from .winshell import to_recycle_bin

        s = self._pending_session(name)
        if s is None:
            return False
        with self._lock:
            busy = name == self._processing
        if busy or s.read_meta().get("state") == "recording":
            return False
        (recycle_fn or to_recycle_bin)(s.dir)
        return True

    # --- видимость панельки ---
    def _toolbar_reason(self) -> str | None:
        """Событие, ради которого панелька показывается сама."""
        if self.dictation:
            phase = self.dictation.status()["phase"]
            if phase != "idle":
                return "dictation:" + phase
        rec = self._recorder_status()
        if rec.get("ask_stop"):
            return f"quiet:{rec.get('session')}"
        if rec.get("session") and rec.get("state") in ("recording", "paused"):
            return f"rec:{rec.get('session')}"
        with self._lock:
            prompt = self._meeting.get("prompt")
        if prompt:
            return f"prompt:{prompt}"
        done = self.done()
        return f"done:{done['rel']}" if done else None

    def toolbar_open(self) -> None:
        """Клик по иконке трея или повторный запуск: показать и держать."""
        self._toolbar_pinned = True
        self._toolbar_closed = False
        self._toolbar_hidden_for = None
        self._toolbar_dot = False
        self._toolbar_touched = None          # отсчёт до точки — заново

    def toolbar_close(self) -> None:
        """Крестик: спрятать до следующего события (новая запись, новый созвон)."""
        self._toolbar_pinned = False
        self._toolbar_closed = True
        self._toolbar_hidden_for = self._toolbar_reason()

    def toolbar_visible(self) -> bool:
        if self._toolbar_pinned:
            return True
        reason = self._toolbar_reason()
        if reason is not None and reason != self._toolbar_hidden_for:
            return True
        mode = getattr(self.cfg.always_on, "toolbar_mode", "auto")
        return mode == "always" and not self._toolbar_closed

    def toolbar_expand(self) -> None:
        """Нажали на точку."""
        self._toolbar_fresh = False
        self._toolbar_dot, self._toolbar_touched, self._toolbar_back = False, None, None

    def toolbar_fold(self) -> None:
        """Стрелка на панельке: свернуть сразу."""
        self._toolbar_dot, self._toolbar_hover_since, self._toolbar_back = True, None, None
        self._toolbar_muted = self._sound_fault()     # об этом сбое уже знают

    def _sound_fault(self) -> str | None:
        rec = self._recorder_status()
        return rec.get("device_error") or rec.get("audio_warning") or None

    def toolbar_view(self, hover: bool, now: float) -> str:
        """full — панелька, dot — точка, peek — точка со стрелкой под мышью, hidden — не видна.

        Мышь точку не разворачивает, только показывает стрелку: раскрывает нажатие.
        Сама панелька раскрывается от нового события, диктовки и пропавшего звука.
        Диктовка кончилась — вид возвращается к тому, каким был.
        """
        if not self.toolbar_visible():
            self._toolbar_dot, self._toolbar_event, self._toolbar_back = False, None, None
            return "hidden"
        event = self._toolbar_reason()
        fault = self._sound_fault()
        if fault is None:
            self._toolbar_muted = None
        if (fault and fault != self._toolbar_muted) or (event or "").startswith("dictation:"):
            if self._toolbar_back is None:
                self._toolbar_back = self._toolbar_dot
            self._toolbar_dot, self._toolbar_hover_since = False, None
            return "full"
        if self._toolbar_back is not None:
            self._toolbar_dot, self._toolbar_back = self._toolbar_back, None
            if self._toolbar_touched is not None:
                self._toolbar_touched = now
        old, self._toolbar_event = self._toolbar_event, event
        fresh, self._toolbar_fresh = self._toolbar_fresh, False
        if fresh and event is None and not self._toolbar_pinned:
            self._toolbar_dot, self._toolbar_touched = True, now     # после запуска — сразу кружком
        if self._toolbar_touched is None:                     # открыли сами
            self._toolbar_dot, self._toolbar_touched, self._toolbar_hand = False, now, event == old
        elif event is not None and event != old and not (
                old and event == old.replace("quiet:", "rec:", 1)):       # та же запись, вопрос снят
            self._toolbar_dot, self._toolbar_touched, self._toolbar_hand = False, now, False
        if self._toolbar_dot:
            if not hover:
                self._toolbar_hover_since = None
            elif self._toolbar_hover_since is None:
                self._toolbar_hover_since = now
            elif now - self._toolbar_hover_since >= HOVER_SEC:
                return "peek"
            return "dot"
        fold = FOLD_SEC.get(getattr(self.cfg.always_on, "toolbar_fold", "fast"), 3)
        if hover:
            self._toolbar_touched, self._toolbar_hand = now, True
        elif fold is not None and now - self._toolbar_touched >= (fold if self._toolbar_hand else COLLAPSE_SEC):
            self._toolbar_dot, self._toolbar_hover_since = True, None
            return "dot"
        return "full"

    @property
    def toolbar_is_dot(self) -> bool:
        return self._toolbar_dot

    # --- созвоны ---
    def _recording(self) -> bool:
        """Идёт запись, в том числе стоящая на паузе."""
        rec = self._recorder_status()
        return rec.get("state") == "recording" or (
            rec.get("state") == "paused" and bool(rec.get("session")))

    def meeting_tick(self, now: float) -> None:
        """Опрос детектора: обновить предложение, закончить запись после созвона."""
        if self.watcher is None or self.detect_fn is None:
            return
        if not self.detect_enabled:
            self.watcher.release()
        meeting = self.detect_fn() if self.detect_enabled else None
        recording = self._recording()
        if meeting and recording and hasattr(self.recorder, "name_source"):
            self.recorder.name_source(meeting)    # созвон начался позже записи
        st = self.watcher.tick(meeting, recording=recording, now=now)
        if st["should_stop"]:
            if self.recorder is not None:
                self.recorder.stop_manual()
        elif st["prompt"] and self._call_is_live():
            with self._lock:
                self._meeting = {"app": st["meeting"], "prompt": st["prompt"]}
            if self.accept_prompt():           # созвон идёт — пишем без вопроса
                return
        with self._lock:
            if st["meeting"] != self._meeting["app"] and (
                    self._toolbar_hidden_for or "").startswith("prompt:"):
                self._toolbar_hidden_for = None
            self._meeting = {"app": st["meeting"], "prompt": st["prompt"]}

    def _call_is_live(self) -> bool:
        """Автозапись включена, и недавно звучали и микрофон, и собеседники."""
        if not getattr(self.cfg.always_on, "auto_record_calls", False):
            return False
        heard = self._recorder_status().get("heard") or {}
        return all(heard.get(k) is not None and heard[k] <= HEARD_SEC
                   for k in ("mic", "sys"))

    def accept_prompt(self) -> bool:
        with self._lock:
            app = self._meeting.get("prompt") or self._meeting.get("app")
        ok = self.start_recording("meeting", source_app=app)
        if ok and self.watcher is not None and app:
            self.watcher.accepted(app)
        with self._lock:
            self._meeting["prompt"] = None
        return ok

    def dismiss_prompt(self) -> None:
        if self.watcher is not None:
            self.watcher.dismiss()
        with self._lock:
            self._meeting["prompt"] = None

    # --- снимок состояния ---
    def _recorder_status(self) -> dict:
        if self.recorder is None:
            return {"state": "idle", "session": None, "elapsed": 0.0,
                    "source_app": None, "started": None, "paused": False}
        return self.recorder.status()

    def _intake(self) -> list[dict]:
        from .cancellation import cancelled
        from .work_queue import read_queue_meta

        pending = self.cfg.always_on.pending_dir
        with self._lock:
            processing = self._processing
        out: list[dict] = []
        if not Path(pending).exists():
            return out
        for d in sorted(Path(pending).iterdir()):
            if not d.is_dir() or not (d / META).exists():
                continue
            meta = read_queue_meta(Session(dir=d), warn=False)
            if meta is None:
                continue
            state = meta.get("state")
            if state in ("recording", "done"):
                continue                      # ещё пишется или уже расшифровано
            if cancelled(d):
                state = "cancelling" if d.name == processing else "cancelled"
                meta["error"] = meta["retry_at"] = None
            elif d.name == processing:
                state = "processing"
            elif state == "failed":
                # ещё будет повтор (лимит, нет сети) — это ожидание, а не сбой
                from .worker import MAX_ATTEMPTS
                if int(meta.get("attempts", 0)) < MAX_ATTEMPTS:
                    state = "waiting"
            out.append({
                "name": d.name,
                "state": state,
                "source_app": meta.get("source_app"),
                "duration_sec": meta.get("duration_sec", 0.0),
                "attempts": meta.get("attempts", 0),
                "error": meta.get("error"),
                "retry_at": meta.get("retry_at"),
                "private": bool(meta.get("private")),
            })
        return out

    def _ai_status(self) -> dict:
        with self._lock:
            return {"working": sorted(self._enhancing), "errors": dict(self._ai_errors),
                    "renamed": dict(self._renamed),
                    "auto_named": dict(self._auto_named)}

    def snapshot(self, full: bool = True) -> dict:
        """full=False — без списка подшитых: панелька опрашивает каждую секунду."""
        with self._lock:
            meeting = dict(self._meeting)
        return {
            "dictation": self.dictation.status() if self.dictation else None,
            "toolbar_visible": self.toolbar_visible(),
            "ai": self._ai_status(),
            "meeting": meeting,
            "done": self.done(),
            "focus": self._focus,
            "recorder": self._recorder_status(),
            "intake": self._intake(),
            "filed": list_entries(self.cfg.always_on.root) if full else [],
            "output_dir": str(self.cfg.always_on.root),
            "update": updates.status()["latest"] if updates.newer() else "",
        }

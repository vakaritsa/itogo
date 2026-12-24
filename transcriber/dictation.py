"""Короткая диктовка в текущее приложение. Аудио не попадает в очередь встреч."""
from __future__ import annotations

import copy
import logging
import threading
import time

from .history import Said, folder
from .hotkeys import chosen

MAX_SECONDS = 120
KEEP_SECONDS = 300
HOLD_SECONDS = 0.35          # дольше — клавишу держат, пока говорят; короче — нажали и отпустили
INSERT_SECONDS = 15


class _Privacy:
    """Запрет, включённый во время диктовки, сохраняется до её конца."""
    def __init__(self, source):
        self.source = source
        self.blocked = threading.Event()

    @property
    def privacy_mode(self):
        return self.blocked.is_set() or self.source.privacy_mode

    def __getattr__(self, name):
        return getattr(self.source, name)


class Dictation:
    def __init__(self, state, stop, desktop, transcribe, notify, clock=time.monotonic):
        self.state, self.stop, self.desktop = state, stop, desktop
        self.transcribe, self.notify, self.clock = transcribe, notify, clock
        self.lock = threading.RLock()
        self.phase = "idle"
        self.last, self.last_id = "", ""
        self.expires = 0
        self.started = 0
        self.job = None
        self.timer = None
        self.recorder = None
        self.target = None
        self.running = False
        self.pressed = None          # диктовка, начатая ещё не отпущенной клавишей
        self.closing = False
        self.audio = None            # звук неудавшейся диктовки, только в памяти
        self.forget = None
        self.history = Said(folder(state.cfg) / "dictations.jsonl")
        self.selection = None        # чтение выделенного, если диктуют команду правки
        self.edit = None
        self.english = False         # эту диктовку перевести на английский
        self.to_english = None
        self.field = None

    def status(self):
        with self.lock:
            if self.clock() >= self.expires:
                self.last, self.audio = "", None
            return {"phase": self.phase, "available": bool(self.last),
                    "editing": self.selection is not None,
                    "english": self.english and self.phase != "idle",
                    "in_meeting": self.phase == "listen" and self.recorder.status()["session"] is not None,
                    "retry": self.audio is not None,
                    "hotkey": chosen(self.hotkey()).label,
                    "elapsed": int(self.clock() - self.started) if self.phase == "listen" else 0}

    def recent(self) -> str:
        """Последняя фраза, пока она хранится: её можно поправить и научить словарь."""
        with self.lock:
            return self.last if self.status()["available"] else ""

    def hotkey(self):
        return self.state.cfg.dictation_hotkey

    def press(self, combo=None):
        """combo — какое сочетание нажали: закончить диктовку можно любым из трёх."""
        with self.lock:
            combo = combo or self.hotkey()
            if self.phase == "listen" and chosen(combo).key is None:
                # Ctrl+Win может оказаться началом Ctrl+Win+стрелки: ждём отпускания
                self.closing = True
                return
            started = self.clock()
            if self.phase != "listen":
                self.selection = None
            self.toggle()
            self.pressed = (self.job, started) if self.phase == "listen" else None

    def press_edit(self):
        """Клавиша правки: запомнить выделенное и слушать, что с ним сделать."""
        with self.lock:
            if self.phase == "listen":
                self.press(self.edit_hotkey())
                return
            if self.running:
                self.notify("Предыдущая диктовка ещё обрабатывается.")
                return
            if self.state.cfg.always_on.privacy_mode or not self.state.cfg.groq_api_key:
                self.notify("Правка выделенного идёт через Groq: нужен ключ и выключенный приватный режим.")
                return
            reader = self.desktop.selected_text()
            started = self.clock()
            self.toggle()
            if self.phase == "listen":
                self.selection = reader
                self.pressed = (self.job, started)

    def press_english(self):
        """Говорят по-русски, вводится по-английски."""
        with self.lock:
            if self.phase == "listen" or self.running:
                self.press(self.english_hotkey())
                return
            if self.state.cfg.always_on.privacy_mode or not self.state.cfg.groq_api_key:
                self.notify("Перевод диктовки идёт через Groq: нужен ключ и выключенный приватный режим.")
                return
            self.press()
            self.english = self.phase == "listen"

    def english_hotkey(self):
        return self.state.cfg.dictation_english_hotkey

    def edit_hotkey(self):
        return self.state.cfg.dictation_edit_hotkey

    def release(self):
        """Отпустили после удержания — закончить. После короткого нажатия — слушать дальше."""
        with self.lock:
            pressed, self.pressed = self.pressed, None
            closing, self.closing = self.closing, False
            if closing and self.phase == "listen":
                self._finish()
            elif (pressed and self.phase == "listen" and pressed[0] is self.job
                    and self.clock() - pressed[1] >= HOLD_SECONDS):
                self._finish()

    def abort(self):
        """Нажали не диктовку, а Ctrl+Win+стрелку: забыть начатое, прошлую фразу не трогать."""
        with self.lock:
            if self.pressed and self.phase == "listen" and self.pressed[0] is self.job:
                self.timer.cancel()
                self.recorder.take_dictation()
                self.phase, self.job = "idle", None
            self.pressed, self.closing = None, False

    def _keep(self, text="", audio=None):
        """Последняя фраза или звук неудачи: в памяти, пять минут."""
        if self.forget:
            self.forget.cancel()
        self.last, self.audio, self.expires = text, audio, self.clock() + KEEP_SECONDS
        if text or audio:
            self.forget = threading.Timer(KEEP_SECONDS, self.status)
            self.forget.daemon = True
            self.forget.start()

    def _log(self, text, job) -> str:
        """В историю — до вставки. Сказанное в приватном режиме не храним."""
        keep = self.state.cfg.dictation_history and not job.privacy_mode
        self.last_id = self.history.add(text) if keep else ""
        return self.last_id

    def forget_said(self, id=None) -> None:
        """Удалить из истории одну диктовку или все — и ту же фразу из памяти."""
        with self.lock:
            if id is None:
                self.history.clear()
            else:
                self.history.delete(id)
            if id is None or id and id == self.last_id:
                self.last = ""

    def _landed(self, kept) -> None:
        if kept:
            self.history.inserted(kept)

    @staticmethod
    def _where(kept) -> str:
        return ("Скопируйте его в Itogo: «История», вкладка «Диктовки»." if kept else
                "В течение 5 минут его можно взять в меню Itogo: «Скопировать диктовку».")

    def protect(self):
        with self.lock:
            if self.job:
                self.job.blocked.set()

    def toggle(self):
        with self.lock:
            if self.stop.is_set():
                return
            if self.phase == "listen":
                self._finish()
                return
            if self.running:
                self.notify("Предыдущая диктовка ещё обрабатывается.")
                return
            job = _Privacy(self.state.cfg.always_on)     # до начала записи: режим могут тут же выключить
            if job.privacy_mode:
                job.blocked.set()
            rec = self.state.recorder
            target = self.desktop.foreground()
            if rec is None or not rec.start_dictation():
                self.notify("Диктовка недоступна. Проверьте микрофон, запись встречи и паузу.")
                return
            self.target, self.recorder, self.english = target, rec, False
            find = getattr(self.desktop, "field", None)
            self.field = find(target) if find else None
            self.job = job
            self.started = self.clock()
            self.phase = "listen"
            self.timer = threading.Timer(MAX_SECONDS, self._timeout, (self.job,))
            self.timer.daemon = True
            self.timer.start()

    def _timeout(self, job):
        with self.lock:
            if self.job is job and self.phase == "listen":
                # Без явной команды завершения ничего не печатаем.
                self.target = None
                self._finish()

    def _finish(self):
        self.timer.cancel()
        pcm = self.recorder.take_dictation()
        if not pcm:
            self.phase, self.job = "idle", None
            self.notify("Нет звука с микрофона.")
            return
        self._keep()
        reader, self.selection = self.selection, None
        self._start(pcm, self.target, reader, self.english)

    def _start(self, pcm, target, reader=None, english=False):
        cfg = copy.copy(self.state.cfg)
        cfg.always_on = self.job
        if target and self.desktop.is_terminal(target):
            # в командной строке любая «красивая» правка портит команду
            cfg.dictation_cleanup = cfg.dictation_format = False
        if english:
            cfg.dictation_cleanup = False    # переводчик сам уберёт «ну» и повторы
            cfg.dictation_phrases = ""       # быстрые фразы в облако не уходят
        self.insert_before = self.clock() + INSERT_SECONDS
        self.phase, self.running, self.english = "work", True, english
        threading.Thread(target=self._process, args=(pcm, cfg, target, reader, english),
                         name="dictation-stt", daemon=True).start()

    def _change_selection(self, pcm, cfg, target, reader):
        """Команда голосом → новая версия выделенного. При любом сомнении текст в поле не трогаем."""
        from .selection import MAX_CHARS

        job, field = cfg.always_on, self.field
        old = reader.text()
        if not old or not old.strip():
            self.notify("Не вижу выделенного текста. Выделите его и повторите. "
                        "Некоторые программы не отдают выделение.")
            return
        if len(old) > MAX_CHARS:
            self.notify(f"Выделено слишком много. Можно до {MAX_CHARS} знаков.")
            return
        cfg.dictation_cleanup = cfg.dictation_format = False
        cfg.dictation_phrases = ""
        command = self.transcribe(pcm, cfg, private=job.privacy_mode).strip()
        if not command:
            self.notify("Команда не распознана. Попробуйте ещё раз.")
            return
        if job is not self.job or self.stop.is_set():
            return
        new = self.edit(old, command, cfg)
        with self.lock:
            if job is not self.job or self.stop.is_set():
                return
            self._keep(new)
            kept = self._log(new, job)
        self.insert_before = self.clock() + INSERT_SECONDS
        allowed = lambda: (job is self.job and not self.stop.is_set()   # noqa: E731
                           and self.clock() < self.insert_before)
        whole = "\n" not in old + new or self.desktop.keeps_lines(target)
        if target and whole and self.state.cfg.dictation_auto_insert:
            # за это время могли выделить другое: печатать поверх него нельзя
            same = lambda: (allowed() and self.desktop.selected_text().text() == old   # noqa: E731
                            and (field is None or field.same())
                            and allowed())       # чтение могло занять секунду
            try:
                if self.desktop.insert(new, target, same):
                    self._landed(kept)
                    return
            except OSError:
                pass
        if job is self.job:
            self.notify("Правка готова, но в поле не вставлена. " + self._where(kept))

    def _process(self, pcm, cfg, target, reader=None, english=False):
        job, field, sure = cfg.always_on, self.field if target else None, True
        try:
            if job is not self.job or self.stop.is_set():
                return
            if reader is not None:
                self._change_selection(pcm, cfg, target, reader)
                return
            text = self.transcribe(pcm, cfg, private=job.privacy_mode).strip()
            if text and english:
                if job is not self.job or self.stop.is_set():
                    return
                from .english import numbers_kept

                spoken, text = text, self.to_english(text, cfg)
                sure = numbers_kept(spoken, text)
                self.insert_before = self.clock() + INSERT_SECONDS
            with self.lock:
                if job is not self.job or self.stop.is_set():
                    return
                if not text:
                    self.notify("Речь не распознана. Попробуйте ещё раз.")
                    return
                self._keep(text)
                kept = self._log(text, job)
            # Без блокировки: пока ждём отпускания клавиш, отмена должна сработать.
            # Поле проверяем первым: это до полусекунды, и отменить могли за это время.
            allowed = lambda: ((field is None or field.same()) and job is self.job   # noqa: E731
                               and not self.stop.is_set() and self.clock() < self.insert_before)
            if not sure:
                self.notify("Проверьте числа в переводе. В поле он не вставлен. " + self._where(kept))
                return
            if target and allowed() and self.state.cfg.dictation_auto_insert:
                try:
                    if self.desktop.insert(text, target, allowed):
                        self._landed(kept)
                        return
                except OSError:
                    pass
            if job is self.job:
                self.notify("Текст не вставлен в поле. " + self._where(kept))
        except Exception as exc:
            # Ответы провайдера и текст не должны попадать в журнал ошибок.
            logging.warning("Диктовка: %s", type(exc).__name__)
            with self.lock:
                if job is not self.job or self.stop.is_set():
                    return
                if reader is None:
                    self._keep(audio=(pcm, job.privacy_mode, english))
            if reader is not None:
                self.notify("Правка не удалась, текст в поле не изменён. Проверьте связь и лимит Groq.")
                return
            self.notify("Не удалось распознать речь. Звук хранится 5 минут: "
                        "в меню Itogo выберите «Распознать ещё раз».")
        finally:
            with self.lock:
                self.running = False
                if self.job is job:
                    self.phase, self.job = "idle", None

    def cancel(self):
        with self.lock:
            self.protect()
            if self.phase == "listen":
                self.timer.cancel()
                self.recorder.take_dictation()
            self.phase, self.job, self.selection = "idle", None, None
            self._keep()

    def retry(self):
        """Ещё раз распознать звук после сбоя. Текст не вводится: поле уже другое."""
        with self.lock:
            if not self.status()["retry"] or self.running or self.phase != "idle":
                self.notify("Нечего распознавать повторно.")
                return
            pcm, private, english = self.audio
            self.job = _Privacy(self.state.cfg.always_on)
            if private:                  # сказано в приватном режиме — в облако не уйдёт и потом
                self.protect()
            self._start(pcm, None, english=english and not private)

    def copy_last(self):
        with self.lock:
            if not self.status()["available"]:
                self.notify("Нет недавней диктовки.")
                return
            try:
                if not self.desktop.copy_text(self.last):
                    raise OSError("clipboard")
            except OSError:
                self.notify("Буфер обмена занят. Повторите копирование.")

    def run(self):
        try:
            self.desktop.run_hotkeys(self.stop, self.press, self.release, self.cancel,
                                     self.notify, self.hotkey, self.abort,
                                     ((self.edit_hotkey, self.press_edit, self.release, self.abort),
                                      (self.english_hotkey, self.press_english, self.release, self.abort)))
        finally:
            self.cancel()

"""Короткая диктовка в текущее приложение. Аудио не попадает в очередь встреч."""
from __future__ import annotations

import copy
import logging
import threading
import time

MAX_SECONDS = 120
KEEP_SECONDS = 300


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
        self.last = ""
        self.expires = 0
        self.started = 0
        self.job = None
        self.timer = None
        self.recorder = None
        self.target = None
        self.running = False

    def status(self):
        with self.lock:
            if self.clock() >= self.expires:
                self.last = ""
            return {"phase": self.phase, "available": bool(self.last),
                    "elapsed": int(self.clock() - self.started) if self.phase == "listen" else 0}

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
            rec = self.state.recorder
            target = self.desktop.foreground()
            if rec is None or not rec.start_dictation():
                self.notify("Диктовка недоступна. Проверьте микрофон, запись встречи и паузу.")
                return
            self.target, self.recorder = target, rec
            self.job = _Privacy(self.state.cfg.always_on)
            if self.job.privacy_mode:
                self.protect()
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
        cfg = copy.copy(self.state.cfg)
        cfg.always_on = self.job
        self.insert_before = self.clock() + 15
        self.phase, self.running = "work", True
        threading.Thread(target=self._process, args=(pcm, cfg, self.target),
                         name="dictation-stt", daemon=True).start()

    def _process(self, pcm, cfg, target):
        job = cfg.always_on
        try:
            if job is not self.job or self.stop.is_set():
                return
            text = self.transcribe(pcm, cfg, private=job.privacy_mode).strip()
            with self.lock:
                if job is not self.job or self.stop.is_set():
                    return
                if not text:
                    self.notify("Речь не распознана. Попробуйте ещё раз.")
                    return
                self.last, self.expires = text, self.clock() + KEEP_SECONDS
                if (target and self.clock() < self.insert_before
                        and self.state.cfg.dictation_auto_insert):
                    try:
                        if self.desktop.insert(text, target):
                            return
                    except OSError:
                        pass
                self.notify("Текст доступен 5 минут. В меню Itogo выберите «Скопировать диктовку».")
        except Exception as exc:
            # Ответы провайдера и текст не должны попадать в журнал ошибок.
            logging.warning("Диктовка: %s", type(exc).__name__)
            if job is self.job and not self.stop.is_set():
                self.notify("Не удалось распознать речь. Проверьте ключ, подключение или локальную модель.")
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
            self.phase, self.job, self.last = "idle", None, ""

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
            self.desktop.run_hotkeys(self.stop, self.toggle, self.cancel, self.notify)
        finally:
            self.cancel()

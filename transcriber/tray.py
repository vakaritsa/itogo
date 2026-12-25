"""Супервизор: рекордер, воркер, детектор созвонов, иконка трея, панелька и журнал.

pywebview обязан жить в главном потоке, поэтому главный поток отдан окнам
(панелька записи в углу экрана и окно журнала), а иконка трея крутится в
своём потоке через run_detached().
"""
from __future__ import annotations

import socket
import threading
import time

import pystray

from . import brand, glass, i18n
from .i18n import tr
from .config import ROOT, load_config, seed_access, seed_language
from .state import AppState
from .tray_icons import icon_for

PORT = 8077
URL = f"http://127.0.0.1:{PORT}"
TOOLBAR_W, BAR_H, PROMPT_H = 430, 52, 52


def _asks(snap: dict) -> bool:
    """Есть ли над панелькой вопрос: тишина, созвон или готовый итог."""
    if (snap.get("dictation") or {}).get("phase") in ("listen", "work"):
        return False
    rec = snap["recorder"]
    if rec.get("ask_stop") and rec.get("state") == "recording":
        return True
    held = rec.get("state") == "recording" or (
        rec.get("state") == "paused" and rec.get("session"))
    return bool(snap["meeting"]["prompt"] or (snap["done"] and not held))
MARGIN = 12

_TITLES = {
    "recording": "Идёт запись",
    "paused": "Пауза",
    "idle": "Жду команды",
    "working": "Обработка",
    "fault": "Есть сбой",
}


class _NoSource:
    """Заглушка до первого открытия устройств."""

    def read(self):
        return None

    def close(self):
        pass


def _recorder_thread(state: AppState, stop: threading.Event) -> None:
    """Запись не умирает молча: пропал звук — переподключаемся, упали — перезапуск."""
    import logging

    from .capture.live_source import LiveSource
    from .capture.recorder import Recorder

    cfg = state.cfg.always_on
    cfg.pending_dir.mkdir(parents=True, exist_ok=True)
    rec = Recorder(source=_NoSource(), pending_dir=cfg.pending_dir,
                   silence_timeout_sec=cfg.silence_timeout_sec,
                   min_segment_sec=cfg.min_segment_sec, noise_floor=cfg.noise_floor,
                   auto=cfg.auto_record,
                   manual_silence_stop_sec=cfg.manual_silence_stop_min * 60,
                   silence_ask_sec=cfg.silence_ask_min * 60)
    rec.private_fn = lambda: cfg.privacy_mode
    state.recorder = rec

    def open_source():
        delay = 1.0
        while not stop.is_set():
            try:
                src = LiveSource()
                logging.info("звук: выход «%s», микрофон «%s»", src.sys_dev.name,
                             src.mic_dev.name if src.mic_dev else "нет")
                rec.device_error = None
                return src
            except Exception as e:
                rec.device_error = f"нет звука: {e}"
                logging.warning("не удалось открыть звук: %s", e)
                stop.wait(delay)
                delay = min(delay * 2, 15.0)
        return None

    while not stop.is_set():
        src = open_source()
        if src is None:
            break
        rec.source = src
        try:
            rec.run(reopen=open_source, stop=stop)
            break                              # штатный выход: программа закрывается
        except Exception:
            logging.exception("запись упала — перезапускаю")
            rec.device_error = "сбой записи — перезапускаю"
            stop.wait(2)


def _worker_thread(state: AppState, stop: threading.Event) -> None:
    import logging

    from .worker import finish_completed, sessions_to_work, process_session, prune_audio_archive

    while not stop.is_set():
        try:
            if state.recorder is not None:
                state.recorder.finish_unsaved()
            prune_audio_archive(state.cfg)
            finish_completed(state.cfg, state.finish)
            for s in sessions_to_work(state.cfg.always_on.pending_dir):
                if stop.is_set():
                    return
                state.set_processing(s.dir.name)
                try:
                    out = process_session(s, state.cfg, scheduled=True)
                except Exception:
                    logging.exception("обработка %s", s.dir.name)
                    continue
                finally:
                    state.set_processing(None)
                if out is not None and not stop.is_set():
                    finish_completed(state.cfg, state.finish)
            state.retry_ai(time.monotonic())
        except Exception:
            logging.exception("обработка записи")
            state.set_processing(None)
        stop.wait(10)


def _meeting_thread(state: AppState, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            state.meeting_tick(time.monotonic())
        except Exception:
            pass
        stop.wait(3)


def _serve_web(state: AppState, stop: threading.Event) -> None:
    import uvicorn
    from .webapi import build_app

    config = uvicorn.Config(build_app(state), host="127.0.0.1", port=PORT,
                            log_level="warning")
    server = uvicorn.Server(config)
    # обработчики сигналов ставятся только в главном потоке; здесь мы в фоновом
    server.install_signal_handlers = False

    def watch():
        stop.wait()
        server.should_exit = True
    threading.Thread(target=watch, daemon=True).start()
    server.run()


def _wait_for_server(slow_fn=None, timeout: float = 300.0, slow_after: float = 4.0) -> None:
    """Окна открываем только к готовому серверу, иначе они останутся пустыми.

    Первый запуск из скачанного архива идёт до минуты: антивирус проверяет файлы.
    """
    start, told = time.monotonic(), False
    while time.monotonic() - start < timeout:
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=0.5):
                return
        except OSError:
            time.sleep(0.2)
        if slow_fn and not told and time.monotonic() - start > slow_after:
            told = True
            slow_fn()


def _corner() -> tuple[int, int]:
    """Левый верхний угол панельки у правого нижнего края рабочей области.

    Рабочая область — экран без панели задач. pywebview считает в логических
    пикселях, а Windows отдаёт физические, поэтому делим на масштаб.
    """
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.SetProcessDPIAware()
    rect = wintypes.RECT()
    user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)  # SPI_GETWORKAREA
    try:
        scale = user32.GetDpiForSystem() / 96.0
    except AttributeError:
        scale = 1.0
    right, bottom = rect.right / scale, rect.bottom / scale
    return int(right - TOOLBAR_W - MARGIN), int(bottom - BAR_H - MARGIN)


def _status(snap: dict) -> str:
    phase = (snap.get("dictation") or {}).get("phase")
    if phase == "listen":
        return "recording"
    if phase == "work":
        return "working"
    s = snap["recorder"]["state"]
    intake = snap["intake"]
    if snap["recorder"].get("device_error"):
        return "fault"
    if s == "recording":
        return s
    if any(i["state"] == "failed" for i in intake):
        return "fault"
    if any(i["state"] != "cancelled" for i in intake):
        return "working"
    return s


def _updater(state: AppState, icon: pystray.Icon, ui: dict,
             stop: threading.Event) -> None:
    """Иконка трея по состоянию и высота панельки под предложение записи."""
    from webview.window import FixPoint

    import logging

    from .toolbar_window import ToolbarWindow

    def keep_place(text: str) -> None:
        from .config import save_config

        state.cfg.always_on.toolbar_place = text
        save_config(state.cfg)

    last_icon, last_h, view, frame = None, BAR_H, None, None
    while not stop.is_set():
        try:
            snap = state.snapshot(full=False)
            s = _status(snap)
            if s != last_icon:
                icon.icon = icon_for(s)
                icon.title = f"{brand.NAME} — {tr(_TITLES.get(s, s))}"
                last_icon = s
            bar = ui.get("toolbar")
            if bar is not None:
                ask = _asks(snap)
                h = BAR_H + (PROMPT_H if ask else 0)
                if h != last_h:
                    # растём вверх: нижний правый угол остаётся на месте
                    bar.resize(TOOLBAR_W, h, fix_point=FixPoint.SOUTH | FixPoint.EAST)
                    last_h = h
                    if frame is not None:
                        frame.place()
                        frame.mask()             # маска считается от размера окна
                if frame is None and bar.native is not None:
                    frame = ToolbarWindow(bar, state.cfg.always_on.toolbar_place, keep_place)
                if frame is not None:
                    grip, state.toolbar_drag = state.toolbar_drag, None
                    if grip and view in ("dot", "peek"):
                        frame.drag(grip, stop)
                        view = frame.view
                    if view == "full":
                        frame.follow()
                    new = state.toolbar_view(view != "hidden" and frame.hovered(),
                                             time.monotonic())
                    if new != view:
                        frame.change(view, new)
                        view = new
                    elif view == "full":
                        frame.glass()
        except Exception:
            logging.exception("обновление иконки/панельки")
        # пока панелька на экране, следим за мышью чаще
        stop.wait(0.5 if view in (None, "hidden") else 0.1)


_MUTEX_NAME = "Local\\AgentTranscribator.Tray"
_mutex_handle = None          # держим до выхода, иначе Windows его закроет


def says(text: str):
    """Пункт меню на языке, который выбран сейчас."""
    return lambda item: tr(text)


def _already_running() -> bool:
    """Именованный мьютекс: вторая копия видит, что первая уже в трее."""
    import ctypes

    global _mutex_handle
    kernel32 = ctypes.windll.kernel32
    _mutex_handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    return kernel32.GetLastError() == 183          # ERROR_ALREADY_EXISTS


def _wake_running_copy() -> None:
    import urllib.request

    try:
        req = urllib.request.Request(f"{URL}/api/show_toolbar", data=b"{}",
                                     method="POST",
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=3).read()
    except OSError:
        pass


def _setup_logging() -> None:
    """У pythonw нет консоли: всё, что упало, пишем в logs/tray.log."""
    import faulthandler
    import logging
    import sys
    from logging.handlers import RotatingFileHandler

    log_dir = ROOT / "logs"
    log_dir.mkdir(exist_ok=True)
    handler = RotatingFileHandler(log_dir / "tray.log", maxBytes=1_000_000,
                                  backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(threadName)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)

    def hook(args):
        logging.getLogger("thread").error(
            "поток упал", exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
    threading.excepthook = hook
    # падение внутри библиотек (звук, окна) иначе не оставляет следа
    faulthandler.enable(open(log_dir / "crash.log", "a", encoding="utf-8"))
    if sys.stderr is None:                  # pythonw: печать в никуда роняет программу
        sys.stderr = sys.stdout = open(log_dir / "stdout.log", "a", encoding="utf-8")


def main() -> None:
    import logging

    _setup_logging()
    if _already_running():
        logging.info("уже запущено — показываю панельку работающей копии")
        _wake_running_copy()
        return
    logging.info("запуск")

    import webview

    from .capture.session import recover_orphans

    try:
        cfg = seed_access(seed_language(load_config()))
        i18n.use(cfg.ui_language)
    except (OSError, ValueError, TypeError, AttributeError):
        import ctypes

        logging.exception("Не удалось открыть профиль Itogo")
        ctypes.windll.user32.MessageBoxW(
            None, "Не удалось открыть настройки Itogo. Проверьте файлы JSON в старой папке "
            "и в %LOCALAPPDATA%\\Itogo\\profile. Запись не запущена.", "Itogo", 0x10)
        return
    recover_orphans(cfg.always_on.pending_dir, cfg.always_on.min_segment_sec)
    from .capture.meetings import MeetingDetector, MeetingWatcher

    state = AppState(cfg, recorder=None, watcher=MeetingWatcher(), detect_fn=MeetingDetector())
    state.detect_enabled = cfg.always_on.detect_meetings
    stop = threading.Event()
    ui: dict = {"toolbar": None, "journal": None, "live": None}

    threading.Thread(target=_recorder_thread, args=(state, stop), daemon=True,
                     name="recorder").start()
    threading.Thread(target=_worker_thread, args=(state, stop), daemon=True).start()
    threading.Thread(target=_meeting_thread, args=(state, stop), daemon=True).start()
    threading.Thread(target=_serve_web, args=(state, stop), daemon=True).start()

    def open_journal(*_):
        win = ui.get("journal")
        if win is not None:
            try:
                win.restore()
                win.show()
                return
            except Exception:
                ui["journal"] = None
        clear = glass.supported()
        win = webview.create_window(brand.NAME, f"{URL}/?glass={int(clear)}", transparent=clear,
                                    width=1200, height=780, min_size=(420, 480),
                                    background_color="#202020")
        win.events.closed += lambda: ui.update(journal=None)
        if clear:
            win.events.shown += lambda: glass.apply(win)
            win.events.loaded += lambda: glass.apply(win)
        ui["journal"] = win

    state.on_open_journal = open_journal

    def open_live(*_):
        """Окно поверх созвона. Закрыли — перевод выключен, звук больше не уходит."""
        state.live_start()
        try:
            show_live()
        except Exception:
            state.live_close()               # окна нет — звук никуда не уходит
            raise

    def show_live():
        if ui.get("live") is not None:
            ui["live"].restore()
            ui["live"].show()
            return
        win = webview.create_window(tr("Itogo · Живой перевод"), f"{URL}/live", width=820, height=420,
                                    min_size=(360, 200), on_top=True, background_color="#1E1E1E")

        def closed():
            ui["live"] = None
            state.live_close()

        def shown():
            # свои субтитры не должны попасть на демонстрацию экрана (WDA_EXCLUDEFROMCAPTURE)
            import ctypes

            ctypes.windll.user32.SetWindowDisplayAffinity(
                ctypes.c_void_p(win.native.Handle.ToInt64()), 0x11)
        win.events.closed += closed
        win.events.shown += shown
        ui["live"] = win

    state.on_open_live = open_live

    def open_live_from_tray(*_):
        from .live import LiveError

        try:
            open_live()
        except LiveError as exc:
            icon.notify(tr(str(exc)), tr("Itogo · Живой перевод"))
        except Exception:
            logging.exception("окно живого перевода")

    def toggle_toolbar(*_):
        # видимость решает AppState, окно подтянется в _updater
        if state.toolbar_visible() and not state.toolbar_is_dot:
            state.toolbar_close()
        else:
            state.toolbar_open()


    from . import dictation_windows
    from .dictation import Dictation
    from .dictation_stt import edit as edit_selection, transcribe as dictate

    def notify_dictation(message):
        try:
            icon.notify(tr(message), tr("Itogo · Диктовка"))
        except Exception:
            logging.warning("Не удалось показать уведомление диктовки")

    state.dictation = Dictation(state, stop, dictation_windows, dictate, notify_dictation)
    state.dictation.edit = edit_selection
    from .english import translate as to_english
    state.dictation.to_english = to_english

    def quit_app(icon, item):
        logging.info("выход из меню")
        stop.set()
        state.dictation.cancel()
        state.live_close()
        if state.recorder is not None:
            state.recorder.stop()            # сохраняем открытую запись
        icon.stop()
        for win in list(webview.windows):
            win.destroy()

    state.on_quit = lambda: quit_app(icon, None)

    recording = lambda item: state._recording()          # noqa: E731
    idle = lambda item: not state._recording()          # noqa: E731
    paused = lambda: state._recorder_status().get("state") == "paused"  # noqa: E731

    def pause_or_resume(icon, item):
        state.resume() if paused() else state.pause()
    icon = pystray.Icon("transcribator", icon_for("idle"), brand.NAME,
                        menu=pystray.Menu(
                            pystray.MenuItem(says("Записать встречу"),
                                             lambda i, it: state.start_recording("meeting"),
                                             visible=idle),
                            pystray.MenuItem(says("Записать микрофон"),
                                             lambda i, it: state.start_recording("mic"),
                                             visible=idle),
                            pystray.MenuItem(lambda item: tr("Продолжить запись") if paused()
                                             else tr("Пауза"), pause_or_resume,
                                             visible=recording),
                            pystray.MenuItem(says("Остановить запись"),
                                             lambda i, it: state.stop_recording(),
                                             visible=recording),
                            pystray.MenuItem(says("Завершить без расшифровки"),
                                             lambda i, it: state.cancel_recording(
                                                 state._recorder_status().get("session")),
                                             visible=recording),
                            pystray.Menu.SEPARATOR,
                            pystray.MenuItem(says("Живой перевод с английского"), open_live_from_tray),
                            pystray.Menu.SEPARATOR,
                            pystray.MenuItem(lambda item: tr("Диктовка") + " · "
                                             + tr(state.dictation.status()["hotkey"]), None, enabled=False),
                            pystray.MenuItem(says("Скопировать диктовку"),
                                             lambda i, it: state.dictation.copy_last()),
                            pystray.MenuItem(says("Распознать ещё раз"),
                                             lambda i, it: state.dictation.retry(),
                                             visible=lambda item: state.dictation.status()["retry"]),
                            pystray.MenuItem(says("Отменить и очистить · Ctrl+Alt+F10"),
                                             lambda i, it: state.dictation.cancel()),
                            pystray.Menu.SEPARATOR,
                            pystray.MenuItem(says("Панелька записи"), toggle_toolbar, default=True,
                                             checked=lambda item: state.toolbar_visible()),
                            pystray.MenuItem(says("Журнал и настройки"), open_journal),
                            pystray.MenuItem(says("Выход"), quit_app)))
    state.on_language = icon.update_menu
    icon.run_detached()

    def slow_start():
        try:
            icon.notify(tr("Первый запуск может занять минуту"), brand.NAME)
        except Exception:                    # уведомления выключены — не беда
            logging.info("уведомление о запуске не показано")
    _wait_for_server(slow_start)
    x, y = _corner()
    ui["toolbar"] = webview.create_window(
        brand.NAME, f"{URL}/toolbar", width=TOOLBAR_W, height=BAR_H, x=x, y=y,
        # по умолчанию pywebview не даёт окну быть ниже 100px
        min_size=(TOOLBAR_W, BAR_H), frameless=True, easy_drag=False, on_top=True,
        shadow=False,                        # тень рисует пустую рамку вокруг точки
        resizable=False, hidden=True, focus=False, transparent=True)

    def keep_toolbar():
        """Alt+F4 на панельке прячет её, а не завершает программу."""
        if not stop.is_set():
            state.toolbar_close()
            return False
    ui["toolbar"].events.closing += keep_toolbar
    if not (cfg.deepgram_api_key or cfg.groq_api_key or cfg.always_on.privacy_mode):
        open_journal()                       # первый запуск: там экран ключей
    from . import updates
    threading.Thread(target=updates.watch, args=(state, stop), daemon=True, name="updates").start()
    threading.Thread(target=state.dictation.run, daemon=True, name="dictation-keys").start()
    threading.Thread(target=_updater, args=(state, icon, ui, stop), daemon=True).start()
    webview.start(icon=str(ROOT / "tools/launcher/app.ico"))                          # главный поток: окна до выхода
    logging.info("окна закрыты — завершение")
    stop.set()
    icon.stop()


if __name__ == "__main__":
    main()

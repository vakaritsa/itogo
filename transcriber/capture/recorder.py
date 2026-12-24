"""Цикл захвата: две дорожки, ручная запись и (по желанию) нарезка по речи.

Управляющие команды приходят из других потоков (панелька, трей, веб-API),
а кадры пишет поток рекордера, поэтому всё, что трогает открытую сессию,
делается под одной блокировкой.
"""
from __future__ import annotations

import logging
import math
import shutil
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

from .session import MANUAL_MIN_SEC, Session
from .vad import NOISE_FLOOR, SegmentCutter, frame_rms, is_speech, make_vad
from .writer import TrackWriter

FRAME_MS = 30
PAD_MS = 300
AUDIO_STALL_SEC = 3.0
DISK_CHECK_SEC = 15.0
DISK_WARNING_MIB = 100

KINDS = ("meeting", "mic")   # встреча: микрофон + звук компьютера; mic: только микрофон


def _norm_level(rms: float) -> float:
    """RMS PCM16 → 0..1 по логарифмической шкале: тихая речь уже заметна."""
    if rms < 30:
        return 0.0
    return round(min(1.0, math.log10(rms / 30) / math.log10(8000 / 30)), 2)


class Recorder:
    def __init__(self, source, pending_dir: Path, vad=None,
                 silence_timeout_sec: float = 30.0,
                 min_segment_sec: float = 20.0,
                 source_app_fn=None, noise_floor: float = NOISE_FLOOR,
                 auto: bool = True, manual_silence_stop_sec: float = 600.0,
                 silence_ask_sec: float = 180.0):
        self.source = source
        self.pending_dir = Path(pending_dir)
        self.vad = vad or make_vad()
        self.noise_floor = noise_floor
        self.auto = auto                     # открывать запись по речи
        self._skip_until_silence = None
        self.manual_silence_stop_sec = manual_silence_stop_sec
        self.silence_ask_sec = silence_ask_sec   # спросить «остановить?»
        self.cutter = SegmentCutter(
            vad=self.vad, rate=16000, frame_ms=FRAME_MS,
            silence_timeout_sec=silence_timeout_sec,
            min_segment_sec=min_segment_sec, pad_ms=PAD_MS)
        self.source_app_fn = source_app_fn
        self.state = "idle"          # idle | recording | paused
        self._paused = False
        self._session: Session | None = None
        self._mic: TrackWriter | None = None
        self._sys: TrackWriter | None = None
        self._elapsed = 0.0
        self._unsaved: list[tuple[Session, float]] = []   # закрыты, но ещё не в очереди
        self._manual_kind: str | None = None
        self._manual_silence = 0.0
        self._quiet_since_ask = 0.0      # тишина после ответа «продолжить»
        # когда последний раз звучала речь на дорожке — для автозаписи созвона
        self._heard = {"mic": None, "sys": None}
        self._lock = threading.RLock()
        self._dictation: bytearray | None = None
        self._private = False                # открытая запись личная
        self.private_fn = lambda: False      # включён ли приватный режим сейчас
        self.listener = None                 # кому отдавать звук собеседников на лету
        self.device_error: str | None = None   # звук пропал, идёт переподключение
        self._last_frame_at = self._last_mic_frame_at = time.monotonic()
        self._disk_check_at = float("-inf")
        self._low_disk_space = False
        # уровни для индикатора: пик с плавным спадом, в единицах RMS
        self._level_mic = 0.0
        self._level_sys = 0.0
        # пары кадров до начала речи, чтобы не срезать первое слово
        self._pad_pairs: deque = deque(maxlen=max(1, PAD_MS // FRAME_MS))

    # --- управление ---
    def start_dictation(self) -> bool:
        """Отдельный микрофонный буфер, вне журнала и очереди встреч.

        Во время встречи собеседники пишутся как обычно, а в дорожку микрофона
        идёт тишина: личная диктовка не должна попасть в расшифровку и итоги.
        """
        with self._lock:
            if ((self._paused and self._session is None) or self._dictation is not None
                    or self.device_error or getattr(self.source, "mic_dev", True) is None):
                return False
            if self._session is None:
                self.cutter.reset()
                self._pad_pairs.clear()
                self._heard = {"mic": None, "sys": None}
            self._dictation = bytearray()
            return True

    def take_dictation(self) -> bytes:
        with self._lock:
            data, self._dictation = self._dictation, None
            return bytes(data or b"")

    def pause(self) -> None:
        """Приостановить запись.

        Ручная запись остаётся открытой: после «Продолжить» разговор пишется
        в тот же файл, а время паузы в него не попадает. Автозапись по речи
        закрывается и сохраняется — уже записанное не выбрасывается.
        """
        with self._lock:
            if self._session is None or self._manual_kind is None:
                self._dictation = None       # общая пауза: микрофон не слушаем совсем
            self._paused = True
            if self._manual_kind is None:
                self._finish_open_segment()
            self.state = "paused"

    def resume(self) -> None:
        with self._lock:
            if self._paused:
                self._last_frame_at = self._last_mic_frame_at = time.monotonic()
            self._paused = False
            self._manual_silence = self._quiet_since_ask = 0.0
            self.state = "recording" if self._session is not None else "idle"

    def mark_foreign(self) -> None:
        """Включили живой перевод: в этой встрече говорят и по-английски."""
        with self._lock:
            if self._session is not None:
                self._session.update_meta(language="multi")

    def mark_private(self) -> None:
        """Приватный режим включили посреди записи: вся она остаётся на компьютере."""
        with self._lock:
            if self._session is not None:
                self._private = True
                self._session.update_meta(private=True)

    def recording_private(self) -> bool:
        with self._lock:
            return self._session is not None and self._private

    def forget_padding(self) -> None:
        """Приватный режим выключили: услышанное до этого в новую запись не попадёт."""
        with self._lock:
            self._pad_pairs.clear()

    def set_auto(self, enabled: bool) -> None:
        """Переключить запись по речи, завершив уже начатый автосегмент."""
        with self._lock:
            was_enabled = self.auto
            self.auto = enabled
            if not enabled:
                self._skip_until_silence = None
            if was_enabled and not enabled and self._manual_kind is None:
                self._finish_open_segment()

    def keep_recording(self) -> None:
        """Ответ «Продолжить» на вопрос о тишине: спросить снова не скоро."""
        with self._lock:
            self._quiet_since_ask = 0.0
            self._manual_silence = min(self._manual_silence,
                                       max(0.0, self.manual_silence_stop_sec
                                           - self.silence_ask_sec))

    def name_source(self, app: str) -> None:
        """Подписать идущую запись встречи программой, если подписи ещё нет."""
        with self._lock:
            if self._session is None:
                return
            meta = self._session.read_meta()
            if meta.get("kind") == "meeting" and not meta.get("source_app"):
                self._session.update_meta(source_app=app)

    def start_manual(self, kind: str = "meeting",
                     source_app: str | None = None) -> bool:
        """Начать запись по команде. False — запись уже идёт."""
        if kind not in KINDS:
            raise ValueError(f"неизвестный вид записи: {kind}")
        with self._lock:
            if self._dictation is not None:
                return False
            if self._session is not None:
                if self._manual_kind is not None:
                    return False
                # шла автозапись по речи — сохраняем её и начинаем ручную
                self._finish_open_segment()
            self._paused = False
            self._open(source_app=source_app, kind=kind, capture_mode="manual")
            self._manual_kind = kind
            self._skip_until_silence = None
            self._manual_silence = self._quiet_since_ask = 0.0
            return True

    def stop_manual(self) -> None:
        """Остановить запись, сохранив её."""
        with self._lock:
            self._finish_open_segment()

    def stop_without_transcription(self, name: str) -> bool:
        from ..cancellation import MARKER

        with self._lock:
            if self._session is None or self._session.dir.name != name:
                return False
            # Сначала запретить отправку, затем закрыть WAV и опубликовать ready.
            (self._session.dir / MARKER).touch()
            if self.auto:
                self._skip_until_silence = 0.0
            self.cutter.reset()
            self._pad_pairs.clear()
            self._close_segment(keep=True)
            return True

    def end_current_segment(self) -> None:
        """Завершить текущую запись вручную, сохранив её и продолжив слушать."""
        self.stop_manual()

    def status(self) -> dict:
        """Снимок состояния для интерфейса."""
        with self._lock:
            session_name = None
            source_app = None
            started = None
            if self._session is not None:
                session_name = self._session.dir.name
                try:
                    meta = self._session.read_meta()
                    source_app = meta.get("source_app")
                    started = meta.get("started")
                except (ValueError, OSError):
                    pass
            active = self._session is not None and not self._paused
            snapshot = {
                "state": self.state,
                "session": session_name,
                "started": started,
                "source_app": source_app,
                "elapsed": round(self._elapsed, 1),
                "paused": self._paused,
                "quiet": round(self._manual_silence) if self._manual_kind else 0,
                "ask_stop": bool(self._manual_kind and not self._paused
                                 and self._ask_due()),
                "kind": self._manual_kind or ("auto" if self._session else None),
                "manual": self._manual_kind is not None,
                "auto": self.auto,
                "device_error": self.device_error,
                "audio_warning": self._audio_warning(),
                "level_mic": _norm_level(self._level_mic),
                "level_sys": _norm_level(self._level_sys),
                "heard": self.heard_ago(),
            }
        if active and snapshot["audio_warning"] is None:
            snapshot["audio_warning"] = self._disk_warning()
        return snapshot

    def _disk_warning(self) -> str | None:
        now = time.monotonic()
        with self._lock:
            due = now >= self._disk_check_at
            if due:
                self._disk_check_at = now + DISK_CHECK_SEC
        if due:
            try:
                free = shutil.disk_usage(self.pending_dir).free
            except OSError:
                pass
            else:
                self._low_disk_space = free < DISK_WARNING_MIB * 1024 ** 2
        if self._low_disk_space:
            return f"На диске осталось меньше {DISK_WARNING_MIB} МиБ"
        return None

    def _audio_warning(self) -> str | None:
        if self._session is None or self._paused:
            return None
        if self.device_error:
            return self.device_error
        now = time.monotonic()
        if now - self._last_frame_at >= AUDIO_STALL_SEC:
            return "Звук не поступает"
        if now - self._last_mic_frame_at >= AUDIO_STALL_SEC:
            return "Звук с микрофона не поступает"
        return None

    def heard_ago(self, now: float | None = None) -> dict:
        """Сколько секунд назад звучала речь в микрофоне и в звуке компьютера."""
        now = time.monotonic() if now is None else now
        return {k: None if t is None else round(now - t, 1)
                for k, t in self._heard.items()}

    def stop(self) -> None:
        """Остановка программы. Открытая запись дописывается на диск."""
        with self._lock:
            self._finish_open_segment()
            self._paused = False
            self.state = "idle"

    def _ask_due(self) -> bool:
        return (self.silence_ask_sec > 0
                and self._manual_silence >= self.silence_ask_sec
                and self._quiet_since_ask >= self.silence_ask_sec)

    def _finish_open_segment(self) -> None:
        """Закрыть текущую запись, сохранив её, если она не случайный обрывок."""
        self.cutter.reset()
        self._pad_pairs.clear()
        threshold = (MANUAL_MIN_SEC if self._manual_kind is not None
                     else self.cutter.min_segment_sec)
        self._close_segment(keep=self._elapsed >= threshold)

    # --- цикл ---
    def run(self, reopen=None, stop=None) -> None:
        """Цикл записи.

        reopen() — открыть звук заново, когда устройство пропало или сменилось
        (наушники, Bluetooth). Открытая запись при этом не закрывается, а
        продолжается на новом устройстве. None от reopen — пора заканчивать.
        """
        try:
            while stop is None or not stop.is_set():
                pair = self.source.read()
                if stop is not None and stop.is_set():
                    break
                if pair is None:
                    if reopen is None:
                        break
                    self.device_error = "звук пропал — переподключаю устройства"
                    try:
                        self.source.close()
                    except Exception:
                        pass
                    new = reopen()
                    if new is None:
                        break
                    self.source = new
                    self.device_error = None
                    continue
                self._handle(*pair)
            with self._lock:
                if self._manual_kind is not None:
                    self._finish_open_segment()
                for ev in self.cutter.flush():
                    self._apply(ev)
                self._pad_pairs.clear()
        finally:
            self.source.close()

    def _speech(self, mic_frame: bytes, sys_frame: bytes) -> bool:
        return (is_speech(self.vad, sys_frame, 16000, self.noise_floor)
                or is_speech(self.vad, mic_frame, 16000, self.noise_floor)
                or self._dictation is not None)      # диктовка — не тишина: встречу не закрывать

    def _handle(self, mic_frame: bytes, sys_frame: bytes) -> None:
        with self._lock:
            dictating = self._dictation is not None
            if dictating:
                self._level_mic = max(frame_rms(mic_frame), self._level_mic * 0.85)
                if len(self._dictation) < 120 * 32000:
                    self._dictation.extend(mic_frame)
            if self._paused:
                return
            listener = self.listener         # другой поток может снять его в любой момент
            if listener is not None and not (self._session is not None and self._private):
                listener(sys_frame)          # живой перевод; только складывает в очередь
            now = time.monotonic()
            self._last_frame_at = now
            if getattr(self.source, "mic_frame_received", True):
                self._last_mic_frame_at = now
            if dictating:
                if self._session is None:
                    return
                mic_frame = bytes(len(mic_frame))
            else:
                self._level_mic = max(frame_rms(mic_frame), self._level_mic * 0.85)
            self._level_sys = max(frame_rms(sys_frame), self._level_sys * 0.85)
            if self._session is None:          # пока не пишем — просто слушаем
                if is_speech(self.vad, mic_frame, 16000, self.noise_floor):
                    self._heard["mic"] = now
                if is_speech(self.vad, sys_frame, 16000, self.noise_floor):
                    self._heard["sys"] = now
            if self._manual_kind is not None:
                self._handle_manual(mic_frame, sys_frame)
            elif self.auto:
                self._handle_auto(mic_frame, sys_frame)

    def _handle_manual(self, mic_frame: bytes, sys_frame: bytes) -> None:
        self._write(mic_frame, sys_frame)
        if self._speech(mic_frame, sys_frame):
            self._manual_silence = self._quiet_since_ask = 0.0
        else:
            self._manual_silence += FRAME_MS / 1000.0
            self._quiet_since_ask += FRAME_MS / 1000.0
            if self._manual_silence >= self.manual_silence_stop_sec:
                self._finish_open_segment()      # забыли нажать «Стоп»

    def _handle_auto(self, mic_frame: bytes, sys_frame: bytes) -> None:
        # речь на ЛЮБОЙ дорожке открывает сегмент: и когда говорят вам,
        # и когда говорите вы в тишине с той стороны
        speech = self._speech(mic_frame, sys_frame)
        if self._skip_until_silence is not None:
            # Не открыть новую запись тут же на следующем слове той же беседы.
            self._skip_until_silence = 0.0 if speech else self._skip_until_silence + FRAME_MS / 1000
            if self._skip_until_silence >= self.cutter.silence_timeout_sec:
                self._skip_until_silence = None
            return
        was_open = self._session is not None

        for ev in self.cutter.feed(sys_frame, speech=speech):
            self._apply(ev)

        if self._session is not None:
            if not was_open:                       # сегмент только что открылся
                for pad_mic, pad_sys, private in self._pad_pairs:
                    if self._private or not private:     # личное не попадёт в обычную запись
                        self._write(pad_mic, pad_sys)
                self._pad_pairs.clear()
            self._write(mic_frame, sys_frame)
        else:
            self._pad_pairs.append((mic_frame, sys_frame, bool(self.private_fn())))

    def _write(self, mic_frame: bytes, sys_frame: bytes) -> None:
        self._mic.write(mic_frame)
        if self._sys is not None:
            self._sys.write(sys_frame)
        self._elapsed += FRAME_MS / 1000.0

    def _open(self, source_app: str | None, kind: str, capture_mode: str) -> None:
        self._private = bool(self.private_fn())
        self._session = Session.create(self.pending_dir, datetime.now(),
                                       source_app, kind=kind, capture_mode=capture_mode,
                                       private=self._private)
        if self.listener is not None:
            self.mark_foreign()
        self._mic = TrackWriter(self._session.mic_wav)
        self._sys = TrackWriter(self._session.sys_wav) if kind != "mic" else None
        self._elapsed = 0.0
        self._last_frame_at = self._last_mic_frame_at = time.monotonic()
        self.state = "recording"

    def _apply(self, ev) -> None:
        if ev.kind == "open":
            try:
                app = self.source_app_fn() if self.source_app_fn else None
                self._open(source_app=app, kind="meeting", capture_mode="auto")
            except Exception:
                self.cutter.reset()
                self._pad_pairs.clear()
                raise
        elif ev.kind in ("close", "discard"):
            self._close_segment(keep=ev.kind == "close")

    def _close_segment(self, keep: bool) -> None:
        if self._session is None:
            return
        session, elapsed = self._session, self._elapsed
        mic, sys = self._mic, self._sys
        self._session = None
        self._mic = self._sys = None
        self._elapsed = 0.0
        if self._manual_kind is not None:
            self._manual_kind = None
            self._paused = False           # пауза была внутри этой записи
        if self.state in ("recording", "paused"):
            self.state = "paused" if self._paused else "idle"
        for track in filter(None, (mic, sys)):
            try:
                track.close()
            except OSError:                # диск полон: записанное до этого уже в файле
                logging.exception("дорожка %s закрыта с ошибкой", track.path)
        if keep:
            self._unsaved.append((session, elapsed))
            self.finish_unsaved()
        else:
            session.discard()

    def finish_unsaved(self) -> None:
        """Поставить закрытые записи в очередь. Диск был полон или занят — повторим позже."""
        with self._lock:
            waiting, self._unsaved = self._unsaved, []
            for session, elapsed in waiting:
                try:
                    session.update_meta(
                        state="ready", duration_sec=elapsed,
                        retry_at=(datetime.now() + timedelta(seconds=15)).isoformat())
                except (OSError, ValueError) as exc:
                    if session.dir.is_dir():
                        self._unsaved.append((session, elapsed))
                        logging.warning("запись %s пока не в очереди: %s", session.dir.name, exc)

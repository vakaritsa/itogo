"""Цикл захвата: две дорожки, ручная запись и (по желанию) нарезка по речи.

Управляющие команды приходят из других потоков (панелька, трей, веб-API),
а кадры пишет поток рекордера, поэтому всё, что трогает открытую сессию,
делается под одной блокировкой.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from .session import Session
import math

from .vad import NOISE_FLOOR, SegmentCutter, frame_rms, is_speech, make_vad
from .writer import TrackWriter

FRAME_MS = 30
PAD_MS = 300
# Ручную запись человек начал сам, поэтому сохраняем почти всё — кроме
# случайного нажатия «Запись» и тут же «Стоп».
MANUAL_MIN_SEC = 2.0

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
        self._manual_kind: str | None = None
        self._manual_silence = 0.0
        self._quiet_since_ask = 0.0      # тишина после ответа «продолжить»
        # когда последний раз звучала речь на дорожке — для автозаписи созвона
        self._heard = {"mic": None, "sys": None}
        self._lock = threading.RLock()
        self.device_error: str | None = None   # звук пропал, идёт переподключение
        # уровни для индикатора: пик с плавным спадом, в единицах RMS
        self._level_mic = 0.0
        self._level_sys = 0.0
        # пары кадров до начала речи, чтобы не срезать первое слово
        self._pad_pairs: deque = deque(maxlen=max(1, PAD_MS // FRAME_MS))

    # --- управление ---
    def pause(self) -> None:
        """Приостановить запись.

        Ручная запись остаётся открытой: после «Продолжить» разговор пишется
        в тот же файл, а время паузы в него не попадает. Автозапись по речи
        закрывается и сохраняется — уже записанное не выбрасывается.
        """
        with self._lock:
            self._paused = True
            if self._manual_kind is None:
                self._finish_open_segment()
            self.state = "paused"

    def resume(self) -> None:
        with self._lock:
            self._paused = False
            self._manual_silence = self._quiet_since_ask = 0.0
            self.state = "recording" if self._session is not None else "idle"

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
            if self._session is not None:
                if self._manual_kind is not None:
                    return False
                # шла автозапись по речи — сохраняем её и начинаем ручную
                self._finish_open_segment()
            self._paused = False
            self._open(source_app=source_app, kind=kind)
            self._manual_kind = kind
            self._manual_silence = self._quiet_since_ask = 0.0
            return True

    def stop_manual(self) -> None:
        """Остановить запись, сохранив её."""
        with self._lock:
            self._finish_open_segment()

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
                except OSError:
                    pass
            return {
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
                "level_mic": _norm_level(self._level_mic),
                "level_sys": _norm_level(self._level_sys),
                "heard": self.heard_ago(),
            }

    def heard_ago(self, now: float | None = None) -> dict:
        """Сколько секунд назад звучала речь в микрофоне и в звуке компьютера."""
        now = time.monotonic() if now is None else now
        return {k: None if t is None else round(now - t, 1)
                for k, t in self._heard.items()}

    def stop(self) -> None:
        """Остановка программы. Открытая запись дописывается на диск."""
        with self._lock:
            self._finish_open_segment()
            self.state = "idle"

    def _ask_due(self) -> bool:
        return (self.silence_ask_sec > 0
                and self._manual_silence >= self.silence_ask_sec
                and self._quiet_since_ask >= self.silence_ask_sec)

    def _finish_open_segment(self) -> None:
        """Закрыть текущую запись, сохранив её, если она не случайный обрывок."""
        if self._session is None:
            return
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
            while True:
                pair = self.source.read()
                if pair is None:
                    if reopen is None or (stop is not None and stop.is_set()):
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
                if self._paused:
                    continue
                self._handle(*pair)
            with self._lock:
                if self._manual_kind is not None:
                    self._finish_open_segment()
                for ev in self.cutter.flush():
                    self._apply(ev)
        finally:
            self.source.close()

    def _speech(self, mic_frame: bytes, sys_frame: bytes) -> bool:
        return (is_speech(self.vad, sys_frame, 16000, self.noise_floor)
                or is_speech(self.vad, mic_frame, 16000, self.noise_floor))

    def _handle(self, mic_frame: bytes, sys_frame: bytes) -> None:
        with self._lock:
            self._level_mic = max(frame_rms(mic_frame), self._level_mic * 0.85)
            self._level_sys = max(frame_rms(sys_frame), self._level_sys * 0.85)
            if self._session is None:          # пока не пишем — просто слушаем
                now = time.monotonic()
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
        was_open = self._session is not None

        for ev in self.cutter.feed(sys_frame, speech=speech):
            self._apply(ev)

        if self._session is not None:
            if not was_open:                       # сегмент только что открылся
                for pad_mic, pad_sys in self._pad_pairs:
                    self._write(pad_mic, pad_sys)
                self._pad_pairs.clear()
            self._write(mic_frame, sys_frame)
        else:
            self._pad_pairs.append((mic_frame, sys_frame))

    def _write(self, mic_frame: bytes, sys_frame: bytes) -> None:
        self._mic.write(mic_frame)
        if self._sys is not None:
            self._sys.write(sys_frame)
        self._elapsed += FRAME_MS / 1000.0

    def _open(self, source_app: str | None, kind: str) -> None:
        self._session = Session.create(self.pending_dir, datetime.now(),
                                       source_app, kind=kind)
        self._mic = TrackWriter(self._session.mic_wav)
        self._sys = TrackWriter(self._session.sys_wav) if kind != "mic" else None
        self._elapsed = 0.0
        self.state = "recording"

    def _apply(self, ev) -> None:
        if ev.kind == "open":
            app = self.source_app_fn() if self.source_app_fn else None
            self._open(source_app=app, kind="meeting")
        elif ev.kind in ("close", "discard"):
            self._close_segment(keep=ev.kind == "close")

    def _close_segment(self, keep: bool) -> None:
        if self._session is None:
            return
        self._mic.close()
        if self._sys is not None:
            self._sys.close()
        if keep:
            self._session.finish(duration_sec=self._elapsed)
        else:
            self._session.discard()
        self._session = None
        self._mic = self._sys = None
        self._elapsed = 0.0
        if self._manual_kind is not None:
            self._manual_kind = None
            self._paused = False           # пауза была внутри этой записи
            # нарезчик мог успеть открыть свой сегмент — сбрасываем его
            self.cutter.flush()
        if self.state in ("recording", "paused"):
            self.state = "paused" if self._paused else "idle"

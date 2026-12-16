"""Живой источник кадров: читает микрофон и loopback, отдаёт пары кадров 30 мс."""
from __future__ import annotations

import threading
import time

from .devices import DeviceSpec, open_pyaudio, pick_devices
from .writer import TARGET_RATE, downmix_to_mono16k

FRAME_MS = 30
FRAME_BYTES = int(TARGET_RATE * FRAME_MS / 1000) * 2   # 960 байт = 480 сэмплов
SILENT_FRAME = b"\x00" * FRAME_BYTES


class LiveSource:
    """Пара потоков WASAPI. read() отдаёт (кадр микрофона, кадр системы).

    Важная особенность loopback: когда на компьютере ничего не звучит, устройство
    не отдаёт буферы вообще, и блокирующее чтение зависает навсегда. Поэтому
    доступность данных проверяется заранее, а вместо отсутствующих кадров
    подставляется тишина — иначе сегмент никогда не закроется по таймауту.
    """

    def __init__(self, ids_fn=None, watch_every: float = 3.0):
        import pyaudiowpatch as pyaudio

        # Устройства по умолчанию на момент открытия: сменятся (наушники,
        # Bluetooth) — read() вернёт None, и рекордер откроет звук заново.
        if ids_fn is None:
            from .endpoints import default_ids as ids_fn
        self._ids_fn = ids_fn
        try:
            self._ids = ids_fn()
        except Exception:
            self._ids = None
        self._changed = threading.Event()
        self._closing = threading.Event()
        self._closed = False
        self.pa = open_pyaudio()
        self.sys_dev, self.mic_dev = pick_devices(self.pa)
        self._pyaudio = pyaudio
        self._chunk_sys = self._chunk_for(self.sys_dev)
        self._chunk_mic = self._chunk_for(self.mic_dev) if self.mic_dev else 0
        self._sys = self._open(self.sys_dev)
        self._mic = self._open(self.mic_dev) if self.mic_dev else None
        self.mic_frame_received = False
        self._next_frame_at = time.monotonic()
        if self._ids is not None:
            threading.Thread(target=self._watch, args=(watch_every,), daemon=True,
                             name="audio-devices").start()

    def _watch(self, every: float) -> None:
        while not self._closing.wait(every):
            try:
                ids = self._ids_fn()
            except Exception:
                continue
            if ids != self._ids:
                self._changed.set()
                return

    def _chunk_for(self, dev: DeviceSpec) -> int:
        return int(dev.rate * FRAME_MS / 1000)

    def _open(self, dev: DeviceSpec):
        return self.pa.open(format=self._pyaudio.paInt16, channels=dev.channels,
                            rate=dev.rate, input=True, input_device_index=dev.index,
                            frames_per_buffer=self._chunk_for(dev))

    def _read_one(self, stream, dev: DeviceSpec, chunk: int
                  ) -> tuple[bytes, bool] | None:
        """Кадр и признак «данные были». None — поток умер."""
        if stream is None:
            return SILENT_FRAME, False
        try:
            if stream.get_read_available() < chunk:
                return SILENT_FRAME, False
            raw = stream.read(chunk, exception_on_overflow=False)
        except OSError:
            return None
        frame = downmix_to_mono16k(raw, dev.rate, dev.channels)
        return frame[:FRAME_BYTES].ljust(FRAME_BYTES, b"\x00"), True

    def read(self) -> tuple[bytes, bytes] | None:
        if self._changed.is_set():
            return None                          # сменилось устройство по умолчанию
        # Один кадр = 30 мс реального времени, что бы ни творилось с буферами
        # устройств. Без этого цикл разгоняется на накопленных данных, и
        # длительность записи вместе с таймером тишины уезжают в разы.
        now = time.monotonic()
        if self._next_frame_at > now:
            time.sleep(self._next_frame_at - now)
        self._next_frame_at = max(self._next_frame_at + FRAME_MS / 1000.0,
                                  time.monotonic())

        got_sys = self._read_one(self._sys, self.sys_dev, self._chunk_sys)
        if got_sys is None:
            return None
        sys_frame, _ = got_sys

        if self._mic is not None:
            got_mic = self._read_one(self._mic, self.mic_dev, self._chunk_mic)
            if got_mic is None:
                return None
            mic_frame, self.mic_frame_received = got_mic
        else:
            mic_frame = SILENT_FRAME

        return mic_frame, sys_frame

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._closing.set()
        for s in (self._sys, self._mic):
            if s is not None:
                try:
                    s.stop_stream()
                    s.close()
                except Exception:
                    pass
        self.pa.terminate()

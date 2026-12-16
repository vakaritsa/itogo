"""Детекция речи и нарезка непрерывного потока на сегменты разговоров."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field


@dataclass
class Event:
    """Что произошло с сегментом.

    kind: "open" — начался разговор, "close" — закончился и годится,
          "discard" — закончился, но слишком короткий.
    padding: кадры, накопленные до начала речи (чтобы не срезать первое слово).
    """
    kind: str
    padding: list[bytes] = field(default_factory=list)
    duration_sec: float = 0.0


class SegmentCutter:
    def __init__(self, vad, rate: int, frame_ms: int = 30,
                 silence_timeout_sec: float = 30.0,
                 min_segment_sec: float = 20.0,
                 pad_ms: int = 300):
        self.vad = vad
        self.rate = rate
        self.frame_sec = frame_ms / 1000.0
        self.silence_timeout_sec = silence_timeout_sec
        self.min_segment_sec = min_segment_sec
        self._pad = deque(maxlen=max(1, int(pad_ms / frame_ms)))
        self._open = False
        self._silence_run = 0.0
        self._voiced_sec = 0.0
        self._segment_sec = 0.0

    def feed(self, frame: bytes, speech: bool | None = None) -> list[Event]:
        """Принять один кадр. Вернуть список произошедших событий.

        speech можно передать снаружи, когда решение принимается по нескольким
        дорожкам сразу (речь на любой из них открывает сегмент).
        """
        if speech is None:
            speech = self.vad.is_speech(frame, self.rate)
        events: list[Event] = []

        if not self._open:
            if speech:
                self._open = True
                self._silence_run = 0.0
                self._voiced_sec = self.frame_sec
                self._segment_sec = self.frame_sec
                events.append(Event(kind="open", padding=list(self._pad)))
                self._pad.clear()
            else:
                self._pad.append(frame)
            return events

        self._segment_sec += self.frame_sec
        if speech:
            self._voiced_sec += self.frame_sec
            self._silence_run = 0.0
        else:
            self._silence_run += self.frame_sec
            if self._silence_run >= self.silence_timeout_sec:
                kind = "close" if self._voiced_sec >= self.min_segment_sec else "discard"
                events.append(Event(kind=kind, duration_sec=self._segment_sec))
                self._open = False
                self._silence_run = 0.0
                self._voiced_sec = 0.0
                self._segment_sec = 0.0
        return events

    def flush(self) -> list[Event]:
        """Закрыть открытый сегмент при остановке программы."""
        if not self._open:
            self.reset()
            return []
        kind = "close" if self._voiced_sec >= self.min_segment_sec else "discard"
        ev = Event(kind=kind, duration_sec=self._segment_sec)
        self.reset()
        return [ev]

    def reset(self) -> None:
        """Начать слушать заново после принудительного закрытия записи."""
        self._open = False
        self._silence_run = self._voiced_sec = self._segment_sec = 0.0
        self._pad.clear()


def make_vad(aggressiveness: int = 2):
    """webrtcvad: 0 — мягко, 3 — жёстко. 2 отсекает шум, но держит тихую речь."""
    import webrtcvad

    return webrtcvad.Vad(aggressiveness)


# Замерено на реальной записи: на молчащем микрофоне webrtcvad давал ложную
# «речь» при RMS около 67, тогда как настоящая речь идёт при RMS больше 1500.
# Без этого порога сегмент никогда не закрывался — тишина не наступала.
NOISE_FLOOR = 150.0


def frame_rms(frame: bytes) -> float:
    """Громкость кадра PCM16."""
    import numpy as np

    if not frame:
        return 0.0
    d = np.frombuffer(frame, dtype=np.int16).astype(np.float32)
    if d.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(d * d)))


def is_speech(vad, frame: bytes, rate: int = 16000,
              noise_floor: float = NOISE_FLOOR) -> bool:
    """Речь — это когда и VAD согласен, и кадр достаточно громкий."""
    if not vad.is_speech(frame, rate):
        return False
    return frame_rms(frame) >= noise_floor


def voiced_seconds(wav_path, frame_ms: int = 30, vad=None) -> float:
    """Сколько секунд речи в готовом WAV 16 кГц моно.

    Нужно, чтобы не отправлять в распознавание молчащую дорожку: Whisper на
    тишине выдумывает текст («Реклама», «Субтитры сделал…»), и этот мусор
    попадает в транскрипт.
    """
    frames = voiced_frames(wav_path, frame_ms, vad)
    return float("inf") if frames is None else len(frames) * frame_ms / 1000.0


def voiced_frames(wav_path, frame_ms: int = 30, vad=None,
                  noise_floor: float = NOISE_FLOOR) -> list[float] | None:
    """Начала речевых кадров в секундах. None, если WAV нельзя проверить."""
    import wave

    vad = vad or make_vad()
    voiced = []
    try:
        with wave.open(str(wav_path), "rb") as f:
            if (f.getframerate(), f.getnchannels(), f.getsampwidth()) != (16000, 1, 2):
                return None
            samples = 16000 * frame_ms // 1000
            for i, frame in enumerate(iter(lambda: f.readframes(samples), b"")):
                if len(frame) == samples * 2 and is_speech(vad, frame, 16000, noise_floor):
                    voiced.append(i * frame_ms / 1000.0)
    except (wave.Error, OSError):
        return None
    return voiced

import json
import threading

import numpy as np

from transcriber.capture.recorder import Recorder

SPEECH = (np.ones(480, dtype=np.int16) * 3000).tobytes()


class FakeVad:
    def is_speech(self, frame, rate):
        return any(frame)


class Source:
    def __init__(self, n):
        self.n, self.closed = n, False

    def read(self):
        if self.n <= 0:
            return None                     # устройство пропало
        self.n -= 1
        return SPEECH, SPEECH

    def close(self):
        self.closed = True


def _rec(tmp_path, src):
    return Recorder(source=src, pending_dir=tmp_path, vad=FakeVad(), noise_floor=0,
                    silence_timeout_sec=99, min_segment_sec=0.1, auto=False)


def test_recording_survives_device_change(tmp_path):
    """Подключили наушники посреди звонка — запись та же, звук продолжает писаться."""
    first, second = Source(100), Source(100)
    reopened = iter([second])
    stop = threading.Event()

    def reopen():
        try:
            return next(reopened)
        except StopIteration:
            stop.set()
            return None

    r = _rec(tmp_path, first)
    r.start_manual("meeting")
    r.run(reopen=reopen, stop=stop)
    assert first.closed and second.closed
    [d] = [p for p in tmp_path.iterdir() if p.is_dir()]
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    assert meta["state"] == "ready"
    assert abs(meta["duration_sec"] - 6.0) < 0.1          # 200 кадров по 30 мс из обоих


def test_device_error_reported_while_reopening(tmp_path):
    stop = threading.Event()
    seen = []
    r = _rec(tmp_path, Source(0))

    def reopen():
        seen.append(r.status()["device_error"])
        stop.set()
        return None

    r.run(reopen=reopen, stop=stop)
    assert seen and "звук" in seen[0]


def test_without_reopen_run_ends_like_before(tmp_path):
    r = _rec(tmp_path, Source(5))
    r.run()
    assert r.state == "idle"

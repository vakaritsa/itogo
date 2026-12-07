import json
import wave

import numpy as np

from transcriber.capture.recorder import Recorder

SPEECH = (np.ones(480, dtype=np.int16) * 3000).tobytes()   # 30 мс, 16 кГц моно
SILENCE = np.zeros(480, dtype=np.int16).tobytes()


class FakeVad:
    def is_speech(self, frame, rate):
        return any(frame)


class FakeSource:
    """Отдаёт заранее заданные пары кадров (микрофон, система)."""

    def __init__(self, frames):
        self.frames = list(frames)
        self.rate = 16000
        self.channels = 1
        self.closed = False

    def read(self):
        if not self.frames:
            return None
        return self.frames.pop(0)

    def close(self):
        self.closed = True


def test_records_segment_and_marks_ready(tmp_path):
    frames = [(SPEECH, SILENCE)] * 6 + [(SILENCE, SILENCE)] * 20
    r = Recorder(source=FakeSource(frames), pending_dir=tmp_path,
                 vad=FakeVad(), silence_timeout_sec=0.3, min_segment_sec=0.1)
    r.run()
    sessions = sorted(p for p in tmp_path.iterdir() if p.is_dir())
    assert len(sessions) == 1
    meta = json.loads((sessions[0] / "meta.json").read_text(encoding="utf-8"))
    assert meta["state"] == "ready"
    assert (sessions[0] / "mic.wav").exists()
    assert (sessions[0] / "sys.wav").exists()


def test_discards_too_short_segment(tmp_path):
    frames = [(SPEECH, SILENCE)] * 2 + [(SILENCE, SILENCE)] * 20
    r = Recorder(source=FakeSource(frames), pending_dir=tmp_path,
                 vad=FakeVad(), silence_timeout_sec=0.3, min_segment_sec=5.0)
    r.run()
    assert [p for p in tmp_path.iterdir() if p.is_dir()] == []


def test_pause_before_start_records_nothing(tmp_path):
    frames = [(SPEECH, SILENCE)] * 10
    r = Recorder(source=FakeSource(frames), pending_dir=tmp_path,
                 vad=FakeVad(), silence_timeout_sec=0.3, min_segment_sec=0.1)
    r.pause()
    r.run()
    assert [p for p in tmp_path.iterdir() if p.is_dir()] == []
    assert r.state == "paused"


def test_pause_mid_meeting_saves_what_was_recorded(tmp_path):
    """Пауза ради приватности не должна стирать уже записанный разговор."""
    r = Recorder(source=FakeSource([]), pending_dir=tmp_path, vad=FakeVad(),
                 silence_timeout_sec=99, min_segment_sec=0.1)
    for _ in range(10):
        r._handle(SPEECH, SILENCE)
    r.pause()
    sessions = [p for p in tmp_path.iterdir() if p.is_dir()]
    assert len(sessions) == 1
    meta = json.loads((sessions[0] / "meta.json").read_text(encoding="utf-8"))
    assert meta["state"] == "ready"
    assert meta["duration_sec"] > 0


def test_stop_saves_open_segment(tmp_path):
    """Ctrl+C посреди встречи обязан дописать разговор, а не выбросить."""
    r = Recorder(source=FakeSource([]), pending_dir=tmp_path, vad=FakeVad(),
                 silence_timeout_sec=99, min_segment_sec=0.1)
    for _ in range(10):
        r._handle(SPEECH, SILENCE)
    r.stop()
    sessions = [p for p in tmp_path.iterdir() if p.is_dir()]
    assert len(sessions) == 1
    meta = json.loads((sessions[0] / "meta.json").read_text(encoding="utf-8"))
    assert meta["state"] == "ready"


def test_stop_discards_noise_burst(tmp_path):
    """Слишком короткий обрывок — всё ещё шум, его сохранять не надо."""
    r = Recorder(source=FakeSource([]), pending_dir=tmp_path, vad=FakeVad(),
                 silence_timeout_sec=99, min_segment_sec=5.0)
    for _ in range(3):
        r._handle(SPEECH, SILENCE)
    r.stop()
    assert [p for p in tmp_path.iterdir() if p.is_dir()] == []


def test_state_is_recording_while_speech_flows(tmp_path):
    """Во время разговора состояние должно быть recording — это читает трей."""
    r = Recorder(source=FakeSource([]), pending_dir=tmp_path, vad=FakeVad(),
                 silence_timeout_sec=99, min_segment_sec=0.1)
    assert r.state == "idle"
    for _ in range(4):
        r._handle(SPEECH, SILENCE)
    assert r.state == "recording"


def test_state_returns_to_idle_after_run(tmp_path):
    """Поток кончился — запись закрыта, ничего не пишется."""
    src = FakeSource([(SPEECH, SILENCE)] * 4)
    r = Recorder(source=src, pending_dir=tmp_path, vad=FakeVad(),
                 silence_timeout_sec=99, min_segment_sec=0.1)
    r.run()
    assert r.state == "idle"
    assert src.closed is True
    # сегмент всё-таки сохранён, а не потерян
    assert len([p for p in tmp_path.iterdir() if p.is_dir()]) == 1


def test_padding_before_speech_is_written(tmp_path):
    """Тишина до первого слова попадает в файл, иначе слово срезается."""
    frames = [(SILENCE, SILENCE)] * 5 + [(SPEECH, SILENCE)] * 6 \
        + [(SILENCE, SILENCE)] * 20
    r = Recorder(source=FakeSource(frames), pending_dir=tmp_path,
                 vad=FakeVad(), silence_timeout_sec=0.3, min_segment_sec=0.1)
    r.run()
    session = next(p for p in tmp_path.iterdir() if p.is_dir())
    with wave.open(str(session / "mic.wav"), "rb") as f:
        frames_written = f.getnframes()
    # 6 кадров речи + добор (до 10 кадров при PAD_MS=300, FRAME_MS=30)
    assert frames_written > 6 * 480


def test_speech_only_on_mic_starts_recording(tmp_path):
    """Вы говорите, с той стороны тишина — запись всё равно должна начаться."""
    frames = [(SPEECH, SILENCE)] * 6 + [(SILENCE, SILENCE)] * 20
    r = Recorder(source=FakeSource(frames), pending_dir=tmp_path,
                 vad=FakeVad(), silence_timeout_sec=0.3, min_segment_sec=0.1)
    r.run()
    assert len([p for p in tmp_path.iterdir() if p.is_dir()]) == 1

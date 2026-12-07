import json
import wave

import numpy as np

from transcriber.capture.recorder import Recorder

SPEECH = (np.ones(480, dtype=np.int16) * 3000).tobytes()
SILENCE = np.zeros(480, dtype=np.int16).tobytes()


class FakeVad:
    def is_speech(self, frame, rate):
        return any(frame)


class NoSource:
    def read(self):
        return None

    def close(self):
        pass


def manual(tmp_path, **kw):
    return Recorder(source=NoSource(), pending_dir=tmp_path, vad=FakeVad(),
                    silence_timeout_sec=0.3, min_segment_sec=20, noise_floor=0,
                    auto=False, **kw)


def sessions(tmp_path):
    return sorted(p for p in tmp_path.iterdir() if p.is_dir())


def meta(d):
    return json.loads((d / "meta.json").read_text(encoding="utf-8"))


def test_speech_alone_does_not_start_recording_when_auto_off(tmp_path):
    r = manual(tmp_path)
    for _ in range(50):
        r._handle(SPEECH, SPEECH)
    assert sessions(tmp_path) == []
    assert r.state == "idle"


def test_manual_meeting_records_both_tracks_until_stopped(tmp_path):
    r = manual(tmp_path)
    r.start_manual("meeting", source_app="Zoom")
    assert r.state == "recording"
    for _ in range(40):                       # тишина не закрывает ручную запись
        r._handle(SILENCE, SILENCE)
    for _ in range(40):
        r._handle(SPEECH, SPEECH)
    r.stop_manual()
    [d] = sessions(tmp_path)
    m = meta(d)
    assert m["state"] == "ready"
    assert m["kind"] == "meeting"
    assert m["source_app"] == "Zoom"
    assert (d / "mic.wav").exists() and (d / "sys.wav").exists()
    assert r.state == "idle"


def test_manual_mic_records_only_microphone(tmp_path):
    r = manual(tmp_path)
    r.start_manual("mic")
    for _ in range(100):
        r._handle(SPEECH, SPEECH)
    r.stop_manual()
    [d] = sessions(tmp_path)
    assert meta(d)["kind"] == "mic"
    assert (d / "mic.wav").exists()
    assert not (d / "sys.wav").exists()


def test_short_manual_recording_kept_despite_min_segment(tmp_path):
    """Ручную запись человек начал сам — 20-секундный порог шума к ней неприменим."""
    r = manual(tmp_path)
    r.start_manual("mic")
    for _ in range(150):                      # 4.5 с
        r._handle(SPEECH, SILENCE)
    r.stop_manual()
    assert len(sessions(tmp_path)) == 1


def test_accidental_tap_discarded(tmp_path):
    r = manual(tmp_path)
    r.start_manual("meeting")
    for _ in range(10):                       # 0.3 с
        r._handle(SPEECH, SPEECH)
    r.stop_manual()
    assert sessions(tmp_path) == []


def test_long_silence_stops_manual_recording(tmp_path):
    """Забыли нажать «Стоп» — запись закрывается сама после долгой тишины."""
    r = manual(tmp_path, manual_silence_stop_sec=3.0)
    r.start_manual("meeting")
    for _ in range(200):
        r._handle(SPEECH, SILENCE)
    for _ in range(110):                      # 3.3 с тишины
        r._handle(SILENCE, SILENCE)
    assert r.state == "idle"
    [d] = sessions(tmp_path)
    assert meta(d)["state"] == "ready"


def test_starting_again_while_recording_is_noop(tmp_path):
    r = manual(tmp_path)
    r.start_manual("meeting")
    first = r.status()["session"]
    r.start_manual("mic")
    assert r.status()["session"] == first
    assert r.status()["kind"] == "meeting"


def test_manual_start_overrides_pause(tmp_path):
    r = manual(tmp_path)
    r.pause()
    r.start_manual("mic")
    assert r.state == "recording"
    for _ in range(200):
        r._handle(SPEECH, SILENCE)
    with wave.open(str(next(iter(sessions(tmp_path))) / "mic.wav"), "rb") as f:
        assert f.getnframes() == 200 * 480


def test_status_reports_sound_levels(tmp_path):
    r = manual(tmp_path)
    assert r.status()["level_mic"] == 0.0
    r._handle(SPEECH, SILENCE)
    st = r.status()
    assert 0.5 < st["level_mic"] <= 1.0
    assert st["level_sys"] == 0.0

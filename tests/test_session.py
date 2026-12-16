import json
from datetime import datetime

from transcriber.capture.session import Session, recover_orphans


def test_creates_folder_and_meta(tmp_path):
    s = Session.create(tmp_path, started=datetime(2026, 7, 22, 14, 32), source_app="Zoom")
    assert s.dir.exists()
    assert s.dir.name == "2026-07-22_14-32-00"
    meta = json.loads((s.dir / "meta.json").read_text(encoding="utf-8"))
    assert meta["source_app"] == "Zoom"
    assert meta["state"] == "recording"


def test_finish_records_duration_and_state(tmp_path):
    s = Session.create(tmp_path, started=datetime(2026, 7, 22, 14, 32))
    s.finish(duration_sec=1832.5)
    meta = json.loads((s.dir / "meta.json").read_text(encoding="utf-8"))
    assert meta["state"] == "ready"
    assert meta["duration_sec"] == 1832.5


def test_discard_removes_folder(tmp_path):
    s = Session.create(tmp_path, started=datetime(2026, 7, 22, 14, 32))
    (s.dir / "mic.wav").write_bytes(b"x")
    s.discard()
    assert not s.dir.exists()


def test_track_paths(tmp_path):
    s = Session.create(tmp_path, started=datetime(2026, 7, 22, 14, 32))
    assert s.mic_wav.name == "mic.wav"
    assert s.sys_wav.name == "sys.wav"


def _write_wav(path, seconds):
    import wave
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))


def test_recover_orphan_keeps_long_recording(tmp_path):
    """Программу убили посреди встречи — разговор обязан уцелеть."""
    s = Session.create(tmp_path, started=datetime(2026, 7, 22, 14, 32))
    _write_wav(s.sys_wav, 40)
    _write_wav(s.mic_wav, 40)
    saved = recover_orphans(tmp_path, min_segment_sec=20)
    assert len(saved) == 1
    meta = json.loads((s.dir / "meta.json").read_text(encoding="utf-8"))
    assert meta["state"] == "ready"
    assert meta["duration_sec"] == 40.0


def test_recover_orphan_preserves_ambiguous_scrap(tmp_path):
    s = Session.create(tmp_path, started=datetime(2026, 7, 22, 14, 32))
    _write_wav(s.sys_wav, 2)
    original = s.sys_wav.read_bytes()
    assert recover_orphans(tmp_path, min_segment_sec=20) == []
    assert not s.dir.exists()
    assert (tmp_path / "_recovery" / s.dir.name / "sys.wav").read_bytes() == original


def test_recover_leaves_ready_sessions_alone(tmp_path):
    s = Session.create(tmp_path, started=datetime(2026, 7, 22, 14, 32))
    _write_wav(s.sys_wav, 40)
    s.finish(duration_sec=40)
    assert recover_orphans(tmp_path, min_segment_sec=20) == []
    assert s.dir.exists()

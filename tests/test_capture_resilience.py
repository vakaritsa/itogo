import threading
import wave
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace

import pytest

from transcriber import settings
from transcriber.capture import recorder
from transcriber.capture.session import META, Session, recover_orphans, session_started
from transcriber.config import Config
from transcriber.importer import import_file
from tests.test_recorder import FakeSource, FakeVad, SILENCE, SPEECH
from tests.test_session import _write_wav


STARTED = datetime(2026, 12, 12, 15, 20, 10)


@pytest.fixture
def rec(tmp_path, monkeypatch):
    class FixedTime(datetime):
        @classmethod
        def now(cls):
            return STARTED

    monkeypatch.setattr(recorder, "datetime", FixedTime)
    return recorder.Recorder(FakeSource([]), tmp_path, vad=FakeVad(), min_segment_sec=0.1)


@pytest.mark.parametrize("stop", ["pause", "end_current_segment", "settings"])
def test_auto_segment_reopens_on_next_speech(tmp_path, rec, stop, monkeypatch):
    for _ in range(5):
        rec._handle(SPEECH, SILENCE)
    first = Session(tmp_path / rec.status()["session"])

    if stop == "settings":
        state = SimpleNamespace(cfg=Config(), recorder=rec)
        monkeypatch.setattr(settings, "read", lambda *args: {})
        settings.apply(state, {"auto_record": False}, save_fn=lambda cfg: None)
        rec._handle(SPEECH, SILENCE)
        assert rec.status()["session"] is None
        settings.apply(state, {"auto_record": True}, save_fn=lambda cfg: None)
    else:
        getattr(rec, stop)()
        if stop == "pause":
            rec._handle(SPEECH, SILENCE)
            assert rec.status()["session"] is None
            rec.resume()

    assert first.read_meta()["state"] == "ready"
    rec._handle(SPEECH, SILENCE)
    second = Session(tmp_path / rec.status()["session"])
    assert second.dir != first.dir
    for _ in range(4):
        rec._handle(SPEECH, SILENCE)
    rec.stop()
    with wave.open(str(second.mic_wav), "rb") as wav:
        assert wav.readframes(wav.getnframes()) == SPEECH * 5


def test_pause_discards_pending_padding(tmp_path, rec):
    for _ in range(5):
        rec._handle(SILENCE, SILENCE)
    rec.pause()
    rec.resume()
    for _ in range(5):
        rec._handle(SPEECH, SILENCE)
    mic = tmp_path / rec.status()["session"] / "mic.wav"
    rec.stop()
    with wave.open(str(mic), "rb") as wav:
        assert wav.readframes(wav.getnframes()) == SPEECH * 5


def test_auto_setting_does_not_close_manual_recording(rec):
    rec.start_manual("mic")
    name = rec.status()["session"]
    rec.set_auto(False)
    assert rec.status()["session"] == name
    rec.stop()


def test_auto_can_retry_opening_after_transient_error(rec):
    def failing_source_name():
        raise OSError("временный сбой")

    rec.source_app_fn = failing_source_name
    with pytest.raises(OSError):
        rec._handle(SPEECH, SILENCE)
    assert rec.status()["session"] is None

    rec.source_app_fn = lambda: "Zoom"
    rec._handle(SPEECH, SILENCE)
    assert rec.status()["source_app"] == "Zoom"
    rec.stop()


def test_concurrent_import_and_recording_reserve_distinct_names(tmp_path):
    archive = tmp_path / "archive"
    archived = Session.create(archive, STARTED, source_app="Архив")
    pending = tmp_path / "pending"
    barrier = threading.Barrier(2)

    def convert(src, dst):
        _write_wav(dst, 3)

    def import_audio():
        barrier.wait(timeout=5)
        return import_file(tmp_path / "audio.wav", pending, now=STARTED, convert=convert)

    def capture():
        barrier.wait(timeout=5)
        return Session.create(pending, STARTED, source_app="Запись", capture_mode="manual")

    with ThreadPoolExecutor(max_workers=2) as pool:
        imported = pool.submit(import_audio)
        recorded = pool.submit(capture)
        a = imported.result(timeout=5)
        b = recorded.result(timeout=5)

    assert len({archived.dir.name, a.dir.name, b.dir.name}) == 3
    assert all(session_started(s.dir.name) == STARTED for s in (archived, a, b))
    assert all(s.read_meta()["started"] == STARTED.isoformat() for s in (archived, a, b))
    assert len({s.read_meta()["queue_id"] for s in (archived, a, b)}) == 3
    assert a.read_meta()["capture_mode"] == "import"
    assert b.read_meta()["source_app"] == "Запись"


@pytest.mark.parametrize("kind", ["mic", "meeting"])
def test_recovery_keeps_short_manual_recording(tmp_path, kind):
    s = Session.create(tmp_path, STARTED, kind=kind, capture_mode="manual")
    _write_wav(s.mic_wav, 3.2)
    assert recover_orphans(tmp_path, min_segment_sec=20) == [s]
    assert s.read_meta()["duration_sec"] == 3.2
    assert s.read_meta()["state"] == "ready"


def test_recovery_preserves_corrupted_metadata_and_continues(tmp_path):
    bad = Session.create(tmp_path, STARTED)
    _write_wav(bad.mic_wav, 7)
    (bad.dir / META).write_text("[]", encoding="utf-8")
    good = Session.create(tmp_path, STARTED, capture_mode="manual")
    _write_wav(good.mic_wav, 3)

    assert recover_orphans(tmp_path, min_segment_sec=20) == [good]
    saved = tmp_path / "_recovery" / bad.dir.name
    assert (saved / META).read_text(encoding="utf-8") == "[]"
    assert (saved / "mic.wav").is_file()
    assert recover_orphans(tmp_path, min_segment_sec=20) == []


@pytest.mark.parametrize("damage", ["header", "tail", "sample_rate"])
def test_recovery_isolates_broken_wav_without_altering_it(tmp_path, damage):
    s = Session.create(tmp_path, STARTED, capture_mode="manual")
    if damage == "header":
        damaged = b"RIFF"
    else:
        _write_wav(s.mic_wav, 3)
        original = s.mic_wav.read_bytes()
        if damage == "tail":
            damaged = original[:-960]
        else:
            damaged = original[:24] + b"\x00" * 4 + original[28:]
    s.mic_wav.write_bytes(damaged)
    _write_wav(s.sys_wav, 3)

    assert recover_orphans(tmp_path, min_segment_sec=20) == []
    saved = tmp_path / "_recovery" / s.dir.name
    assert (saved / "mic.wav").read_bytes() == damaged
    assert (saved / "sys.wav").is_file()


def test_audio_warning_for_missing_frames_clears_after_recovery(rec, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(recorder, "time", SimpleNamespace(monotonic=lambda: now[0]))
    rec.start_manual("meeting")
    now[0] = 4.0
    assert rec.status()["audio_warning"] == "Звук не поступает"

    rec.source.mic_frame_received = False
    rec._handle(SILENCE, SILENCE)
    assert rec.status()["audio_warning"] == "Звук с микрофона не поступает"
    rec.source.mic_frame_received = True
    rec._handle(SILENCE, SILENCE)
    assert rec.status()["audio_warning"] is None

    rec.pause()
    now[0] = 10.0
    assert rec.status()["audio_warning"] is None
    rec.resume()
    assert rec.status()["audio_warning"] is None
    rec.stop()


def test_low_disk_warning_does_not_stop_recording(rec, monkeypatch):
    observed = []
    now = [0.0]
    monkeypatch.setattr(recorder, "time", SimpleNamespace(monotonic=lambda: now[0]))

    def disk_usage(path):
        observed.append(path)
        return SimpleNamespace(free=0 if len(observed) == 1 else 2 ** 30)

    monkeypatch.setattr(recorder.shutil, "disk_usage", disk_usage)
    rec.start_manual("mic")
    assert "На диске" in rec.status()["audio_warning"]
    assert rec.status()["state"] == "recording"
    assert observed == [rec.pending_dir]

    now[0] += recorder.DISK_CHECK_SEC
    rec._handle(SPEECH, SILENCE)
    assert rec.status()["audio_warning"] is None
    rec.stop()

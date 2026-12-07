import json
import shutil
import wave
from datetime import datetime
from pathlib import Path

import pytest

from transcriber.importer import import_file
from transcriber.worker import sessions_to_work

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "test_ru.wav"


def fake_convert(src, dst):
    with wave.open(str(dst), "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        w.writeframes(b"\0\0" * 16000 * 3)
    return dst


def test_file_queued_as_microphone_recording(tmp_path):
    src = tmp_path / "голосовое.m4a"
    src.write_bytes(b"x")
    s = import_file(src, tmp_path / "pending", now=datetime(2026, 12, 4, 10, 0),
                    convert=fake_convert)
    meta = json.loads((s.dir / "meta.json").read_text(encoding="utf-8"))
    assert meta["state"] == "ready"
    assert meta["kind"] == "mic"              # делится на спикеров, без «Вы»
    assert meta["source_app"] == "голосовое"
    assert meta["duration_sec"] == 3.0
    assert sessions_to_work(tmp_path / "pending") == [s]


def test_two_files_in_one_second_do_not_collide(tmp_path):
    now = datetime(2026, 12, 4, 10, 0)
    a = import_file(tmp_path / "a.ogg", tmp_path / "p", now=now, convert=fake_convert)
    b = import_file(tmp_path / "b.ogg", tmp_path / "p", now=now, convert=fake_convert)
    assert a.dir != b.dir
    assert a.read_meta()["source_app"] == "a"


def test_unreadable_file_leaves_nothing_in_queue(tmp_path):
    def broken(src, dst):
        raise RuntimeError("Invalid data found")

    with pytest.raises(RuntimeError, match="кривой.mp3"):
        import_file(tmp_path / "кривой.mp3", tmp_path / "p", convert=broken)
    assert list((tmp_path / "p").iterdir()) == []


@pytest.mark.skipif(not SAMPLE.exists(), reason="нет образца")
def test_real_ffmpeg_conversion(tmp_path):
    from transcriber.capture.writer import find_ffmpeg
    try:
        find_ffmpeg()
    except RuntimeError:
        pytest.skip("ffmpeg не установлен")
    src = tmp_path / "образец.wav"
    shutil.copy(SAMPLE, src)
    s = import_file(src, tmp_path / "p")
    with wave.open(str(s.mic_wav), "rb") as f:
        assert (f.getframerate(), f.getnchannels()) == (16000, 1)
    assert s.read_meta()["duration_sec"] > 0

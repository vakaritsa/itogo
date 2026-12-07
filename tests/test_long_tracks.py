import wave
from datetime import datetime

import pytest

import transcriber.worker as worker
from transcriber.capture.session import Session
from transcriber.stt.groq_client import GroqRateLimited
from transcriber.transcribe import Segment, Word


def _wav(path, seconds):
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(16000)
        f.writeframes(b"\x01\x00" * int(16000 * seconds))


@pytest.fixture
def small_parts(monkeypatch):
    monkeypatch.setattr(worker, "SPLIT_OVER_SEC", 3)
    monkeypatch.setattr(worker, "PART_SEC", 2)


def test_long_track_split_and_timestamps_shifted(tmp_path, small_parts):
    s = Session.create(tmp_path / "p", datetime(2026, 12, 4, 10, 0), None)
    _wav(s.mic_wav, 5)
    seen = []

    def stt(path, cfg):
        seen.append(path.name)
        return [Segment(0.5, 1.0, f"часть {len(seen)}", words=[Word(0.5, 1.0, "часть")])], "groq"

    segs, eng = worker._transcribe_track(s.mic_wav, "mic", s, tmp_path, None, stt,
                                         lambda src, dst: dst)
    assert len(seen) == 3
    assert [x.start for x in segs] == [0.5, 2.5, 4.5]
    assert segs[2].words[0].start == 4.5


def test_parts_done_before_rate_limit_are_not_redone(tmp_path, small_parts):
    s = Session.create(tmp_path / "p", datetime(2026, 12, 4, 10, 0), None)
    _wav(s.mic_wav, 5)
    calls = []

    def stt_limited(path, cfg):
        calls.append(path.name)
        if len(calls) == 3:
            raise GroqRateLimited("лимит", 600)
        return [Segment(0, 1, "ок")], "groq"

    with pytest.raises(GroqRateLimited):
        worker._transcribe_track(s.mic_wav, "mic", s, tmp_path, None, stt_limited,
                                 lambda src, dst: dst)
    again = []
    segs, _ = worker._transcribe_track(
        s.mic_wav, "mic", s, tmp_path, None,
        lambda p, c: (again.append(p.name), ([Segment(0, 1, "ок")], "groq"))[1],
        lambda src, dst: dst)
    assert again == ["mic.part2.ogg"]            # квоту тратим только на недоделанное
    assert len(segs) == 3

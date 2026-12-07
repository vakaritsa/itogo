"""Юнит-тесты merge — чистая логика сопоставления спикеров и таймкоды."""
from transcriber.transcribe import Segment
from transcriber.diarize import SpeakerTurn
from transcriber import merge


def test_assign_by_overlap():
    seg = Segment(start=1.0, end=3.0, text="привет")
    turns = [
        SpeakerTurn(0.0, 1.2, "SPEAKER_00"),
        SpeakerTurn(1.2, 5.0, "SPEAKER_01"),
    ]
    assert merge.assign_speaker(seg, turns) == "SPEAKER_01"


def test_assign_no_turns_defaults():
    seg = Segment(0.0, 2.0, "текст")
    assert merge.assign_speaker(seg, []) == "SPEAKER_00"


def test_assign_no_overlap_uses_nearest():
    seg = Segment(10.0, 11.0, "текст")
    turns = [SpeakerTurn(0.0, 1.0, "SPEAKER_00"), SpeakerTurn(9.0, 9.5, "SPEAKER_01")]
    assert merge.assign_speaker(seg, turns) == "SPEAKER_01"


def test_timecodes_short_and_long():
    assert merge.fmt_ts(65) == "1:05"
    assert merge.fmt_ts(3725) == "1:02:05"
    assert merge.fmt_ts(-3) == "0:00"

from transcriber.diarize import SpeakerTurn
from transcriber.merge import merge_tracks
from transcriber.transcribe import Segment


def test_mic_segments_marked_and_ordered():
    mic = [Segment(0.0, 2.0, "мой вопрос"), Segment(8.0, 9.0, "понял")]
    sys_ = [Segment(3.0, 6.0, "их ответ")]
    lines = merge_tracks(mic_segments=mic, sys_segments=sys_, sys_turns=[])
    assert [l.speaker for l in lines] == ["MIC", "SPEAKER_00", "MIC"]
    assert [l.start for l in lines] == [0.0, 3.0, 8.0]


def test_system_speakers_come_from_diarization():
    sys_ = [Segment(0.0, 2.0, "первый"), Segment(3.0, 5.0, "второй")]
    turns = [SpeakerTurn(0.0, 2.0, "SPEAKER_00"),
             SpeakerTurn(3.0, 5.0, "SPEAKER_01")]
    lines = merge_tracks(mic_segments=[], sys_segments=sys_, sys_turns=turns)
    assert [l.speaker for l in lines] == ["SPEAKER_00", "SPEAKER_01"]


def test_adjacent_same_speaker_joined():
    mic = [Segment(0.0, 1.0, "раз"), Segment(1.0, 2.0, "два")]
    lines = merge_tracks(mic_segments=mic, sys_segments=[], sys_turns=[])
    assert len(lines) == 1
    assert lines[0].text == "раз два"


def test_empty_inputs_give_no_lines():
    assert merge_tracks(mic_segments=[], sys_segments=[], sys_turns=[]) == []


def test_long_segment_split_between_speakers_by_words():
    from transcriber.transcribe import Word
    seg = Segment(0.0, 6.0, "Привет, как дела? Хорошо, спасибо.",
                  words=[Word(0.0, 0.5, "Привет"), Word(0.6, 1.0, "как"),
                         Word(1.1, 1.6, "дела"), Word(3.5, 4.0, "Хорошо"),
                         Word(4.2, 5.0, "спасибо")])
    turns = [SpeakerTurn(0.0, 2.0, "SPEAKER_00"), SpeakerTurn(3.0, 6.0, "SPEAKER_01")]
    lines = merge_tracks(mic_segments=[], sys_segments=[seg], sys_turns=turns)
    assert [l.speaker for l in lines] == ["SPEAKER_00", "SPEAKER_01"]
    # пунктуация берётся из текста сегмента, а не теряется со словами
    assert lines[0].text == "Привет, как дела?"
    assert lines[1].text == "Хорошо, спасибо."
    assert lines[1].start == 3.5

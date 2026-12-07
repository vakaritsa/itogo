import pytest

from transcriber.stt.deepgram_client import (
    DeepgramError, build_url, parse_response,
)


def _word(text, start, end, speaker, punct=None):
    return {"word": text.lower().strip(".,?!"), "start": start, "end": end,
            "confidence": 0.98, "speaker": speaker,
            "punctuated_word": punct or text}


RAW = {"results": {
    "channels": [{"alternatives": [{"transcript": "...", "words": [
        _word("Привет,", 0.0, 0.5, 0), _word("Анна.", 0.6, 1.0, 0),
        _word("Добрый", 1.5, 1.9, 1), _word("день.", 2.0, 2.4, 1),
    ]}]}],
    "utterances": [
        {"start": 0.0, "end": 1.0, "transcript": "Привет, Анна.", "speaker": 0,
         "words": [_word("Привет,", 0.0, 0.5, 0), _word("Анна.", 0.6, 1.0, 0)]},
        {"start": 1.5, "end": 2.4, "transcript": "Добрый день.", "speaker": 1,
         "words": [_word("Добрый", 1.5, 1.9, 1), _word("день.", 2.0, 2.4, 1)]},
    ],
}}


def test_url_asks_for_diarization_and_language():
    url = build_url(model="nova-3", language="ru", keyterms=["АБК", "СНТ"])
    assert url.startswith("https://api.deepgram.com/v1/listen?")
    assert "diarize_model=latest" in url
    assert "diarize=true" not in url
    assert "language=ru" in url
    assert "model=nova-3" in url
    assert url.count("keyterm=") == 2


def test_parse_gives_segments_with_punctuated_words():
    segs, turns = parse_response(RAW)
    assert [s.text for s in segs] == ["Привет, Анна.", "Добрый день."]
    assert [w.text for w in segs[0].words] == ["Привет,", "Анна."]


def test_parse_gives_turns_per_speaker():
    _, turns = parse_response(RAW)
    assert [(t.start, t.end, t.speaker) for t in turns] == [
        (0.0, 1.0, "SPEAKER_00"), (1.5, 2.4, "SPEAKER_01")]


def test_parse_without_utterances_groups_words_by_speaker():
    raw = {"results": {"channels": RAW["results"]["channels"]}}
    segs, turns = parse_response(raw)
    assert [s.text for s in segs] == ["Привет, Анна.", "Добрый день."]
    assert len(turns) == 2


def test_parse_silence_gives_nothing():
    raw = {"results": {"channels": [{"alternatives": [{"transcript": "",
                                                       "words": []}]}]}}
    assert parse_response(raw) == ([], [])


def test_parse_rejects_garbage():
    with pytest.raises(DeepgramError):
        parse_response({"err": "x"})

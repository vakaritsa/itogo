import pytest

from transcriber.stt.groq_client import (
    GroqError, build_multipart, parse_response, needs_split,
)


def test_multipart_has_useragent_and_fields():
    body, headers = build_multipart(b"AUDIO", "rec.ogg",
                                    {"model": "whisper-large-v3", "language": "ru"},
                                    api_key="gsk_x")
    assert headers["Authorization"] == "Bearer gsk_x"
    # без User-Agent Cloudflare отвечает 403 (error 1010)
    assert headers["User-Agent"]
    assert b"AUDIO" in body
    assert b'name="model"' in body
    assert b"whisper-large-v3" in body


def test_parse_response_returns_segments():
    raw = {"text": "привет мир",
           "segments": [{"start": 0.0, "end": 1.5, "text": " привет"},
                        {"start": 1.5, "end": 2.5, "text": " мир"}]}
    segs = parse_response(raw)
    assert [s.text for s in segs] == ["привет", "мир"]
    assert segs[0].start == 0.0
    assert segs[1].end == 2.5


def test_parse_response_without_segments_uses_text():
    segs = parse_response({"text": " только текст "})
    assert len(segs) == 1
    assert segs[0].text == "только текст"


def test_needs_split_at_limit():
    assert needs_split(26 * 1024 * 1024) is True
    assert needs_split(10 * 1024 * 1024) is False


def test_parse_response_rejects_garbage():
    with pytest.raises(GroqError):
        parse_response({"unexpected": 1})


def test_multipart_repeats_list_fields():
    body, _ = build_multipart(b"A", "r.ogg",
                              {"timestamp_granularities[]": ["word", "segment"]},
                              api_key="k")
    assert body.count(b'name="timestamp_granularities[]"') == 2
    assert b"word" in body and b"segment" in body


def test_parse_response_keeps_quality_metrics():
    raw = {"segments": [{"start": 0.0, "end": 2.0, "text": " Продолжение следует...",
                         "no_speech_prob": 0.9, "avg_logprob": -1.4,
                         "compression_ratio": 1.1}]}
    seg = parse_response(raw)[0]
    assert seg.no_speech_prob == 0.9
    assert seg.avg_logprob == -1.4
    assert seg.compression_ratio == 1.1


def test_parse_response_distributes_words_into_segments():
    raw = {"segments": [{"start": 0.0, "end": 2.0, "text": " Привет, Анна."},
                        {"start": 2.0, "end": 4.0, "text": " Как дела?"}],
           "words": [{"word": "Привет", "start": 0.1, "end": 0.6},
                     {"word": "Анна", "start": 0.7, "end": 1.2},
                     {"word": "Как", "start": 2.1, "end": 2.4},
                     {"word": "дела", "start": 2.5, "end": 3.0}]}
    segs = parse_response(raw)
    assert [w.text for w in segs[0].words] == ["Привет", "Анна"]
    assert [w.text for w in segs[1].words] == ["Как", "дела"]


def test_truncated_segment_text_restored_from_words():
    from transcriber.stt.groq_client import parse_response

    phrase = "и оплата на АБК уже 25 декабря стоит, до конца".split()
    raw = {"segments": [{"start": 0, "end": 10, "text": "25"}],
           "words": [{"word": w, "start": i, "end": i + 0.5} for i, w in enumerate(phrase)]}
    assert parse_response(raw)[0].text == " ".join(phrase)

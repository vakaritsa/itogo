from transcriber.capture.vad import SegmentCutter, Event


class FakeVad:
    """Подделка webrtcvad: речь там, где кадр не нулевой."""

    def is_speech(self, frame: bytes, rate: int) -> bool:
        return any(frame)


SPEECH = b"\x01\x00" * 480   # 30 мс при 16 кГц
SILENCE = b"\x00\x00" * 480


def make(**kw):
    return SegmentCutter(vad=FakeVad(), rate=16000, frame_ms=30,
                         silence_timeout_sec=0.3, min_segment_sec=0.06,
                         pad_ms=60, **kw)


def test_silence_produces_nothing():
    c = make()
    events = [e for _ in range(10) for e in c.feed(SILENCE)]
    assert events == []


def test_speech_opens_segment_and_replays_padding():
    c = make()
    events = []
    for _ in range(2):
        events += c.feed(SILENCE)
    for _ in range(3):
        events += c.feed(SPEECH)
    kinds = [e.kind for e in events]
    assert kinds[0] == "open"
    # накопленная тишина до речи попадает в сегмент, чтобы не срезать первое слово
    assert len(events[0].padding) == 2


def test_segment_closes_after_silence_timeout():
    c = make()
    events = []
    for _ in range(4):
        events += c.feed(SPEECH)
    for _ in range(12):
        events += c.feed(SILENCE)
    kinds = [e.kind for e in events]
    assert "open" in kinds
    assert kinds[-1] == "close"


def test_short_segment_is_discarded():
    """Чих или уведомление не должны плодить мусорные сессии."""
    c = SegmentCutter(vad=FakeVad(), rate=16000, frame_ms=30,
                      silence_timeout_sec=0.3, min_segment_sec=5.0, pad_ms=0)
    events = []
    for _ in range(2):
        events += c.feed(SPEECH)
    for _ in range(12):
        events += c.feed(SILENCE)
    assert [e.kind for e in events][-1] == "discard"


def test_brief_pause_does_not_split_segment():
    c = make()
    events = []
    for _ in range(4):
        events += c.feed(SPEECH)
    for _ in range(3):          # короткая пауза, меньше таймаута
        events += c.feed(SILENCE)
    for _ in range(4):
        events += c.feed(SPEECH)
    assert [e.kind for e in events].count("open") == 1
    assert "close" not in [e.kind for e in events]


def test_external_speech_decision_overrides_vad():
    """Речь на любой дорожке открывает сегмент, даже если кадр выглядит тихим."""
    c = make()
    events = [e for _ in range(3) for e in c.feed(SILENCE, speech=True)]
    assert events[0].kind == "open"

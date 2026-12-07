import pytest

from transcriber.stt.router import transcribe_segments
from transcriber.stt.groq_client import GroqUnavailable
from transcriber.transcribe import Segment


class AlwaysOnStub:
    privacy_mode = False


class Cfg:
    def __init__(self):
        self.groq_api_key = "gsk_x"
        self.groq_model = "whisper-large-v3"
        self.language = "ru"
        self.offline_fallback = True
        self.offline_model = "small"
        self.always_on = AlwaysOnStub()


def test_uses_groq_when_available(tmp_path):
    def groq(path, **kw):
        return [Segment(0.0, 1.0, "из облака")]

    segs, engine = transcribe_segments(tmp_path / "a.ogg", Cfg(),
                                       groq_fn=groq, local_fn=None)
    assert engine == "groq"
    assert segs[0].text == "из облака"


def test_falls_back_to_local_on_network_error(tmp_path):
    def groq(path, **kw):
        raise GroqUnavailable("нет сети")

    def local(path, model):
        return [Segment(0.0, 1.0, "локально")]

    segs, engine = transcribe_segments(tmp_path / "a.ogg", Cfg(),
                                       groq_fn=groq, local_fn=local)
    assert engine == "local"
    assert segs[0].text == "локально"


def test_privacy_mode_never_calls_groq(tmp_path):
    cfg = Cfg()
    cfg.always_on.privacy_mode = True

    def groq(path, **kw):
        raise AssertionError("Groq не должен вызываться в приватном режиме")

    segs, engine = transcribe_segments(tmp_path / "a.ogg", cfg, groq_fn=groq,
                                       local_fn=lambda p, m: [Segment(0, 1, "тихо")])
    assert engine == "local"


def test_no_key_means_local(tmp_path):
    cfg = Cfg()
    cfg.groq_api_key = ""

    def groq(path, **kw):
        raise AssertionError("без ключа Groq вызывать нечем")

    segs, engine = transcribe_segments(tmp_path / "a.ogg", cfg, groq_fn=groq,
                                       local_fn=lambda p, m: [Segment(0, 1, "тихо")])
    assert engine == "local"


def test_reraises_when_fallback_disabled(tmp_path):
    cfg = Cfg()
    cfg.offline_fallback = False

    def groq(path, **kw):
        raise GroqUnavailable("нет сети")

    with pytest.raises(GroqUnavailable):
        transcribe_segments(tmp_path / "a.ogg", cfg, groq_fn=groq, local_fn=None)


from transcriber.diarize import SpeakerTurn
from transcriber.stt.deepgram_client import DeepgramError, DeepgramUnavailable
from transcriber.stt.router import transcribe_diarized


def _dg_cfg():
    cfg = Cfg()
    cfg.diarization_engine = "deepgram"
    cfg.deepgram_api_key = "dg_x"
    cfg.deepgram_model = "nova-3"
    cfg.keyterms = ["АБК"]
    return cfg


def test_diarized_uses_deepgram_when_key_set(tmp_path):
    def dg(path, **kw):
        assert kw["keyterms"] == ["АБК"]
        return [Segment(0, 1, "привет")], [SpeakerTurn(0, 1, "SPEAKER_00")]

    segs, turns, engine = transcribe_diarized(tmp_path / "s.ogg", _dg_cfg(), dg_fn=dg)
    assert engine == "deepgram"
    assert turns[0].speaker == "SPEAKER_00"


def test_diarized_none_without_key(tmp_path):
    cfg = Cfg()
    cfg.deepgram_api_key = ""
    assert transcribe_diarized(tmp_path / "s.ogg", cfg,
                               dg_fn=lambda p, **kw: 1 / 0) is None


def test_diarized_none_in_privacy_mode(tmp_path):
    cfg = _dg_cfg()
    cfg.always_on.privacy_mode = True
    assert transcribe_diarized(tmp_path / "s.ogg", cfg,
                               dg_fn=lambda p, **kw: 1 / 0) is None
    cfg.always_on.privacy_mode = False


@pytest.mark.parametrize("exc", [DeepgramUnavailable("сеть"), DeepgramError("401")])
def test_diarized_falls_back_on_failure(tmp_path, exc):
    def dg(path, **kw):
        raise exc

    assert transcribe_diarized(tmp_path / "s.ogg", _dg_cfg(), dg_fn=dg) is None


def test_missing_local_model_reraises_network_error(tmp_path):
    def groq(path, **kw):
        raise GroqUnavailable("нет сети")

    def local(path, model):
        raise ImportError("No module named 'faster_whisper'")

    with pytest.raises(GroqUnavailable):
        transcribe_segments(tmp_path / "a.ogg", Cfg(), groq_fn=groq, local_fn=local)


def test_deepgram_not_used_unless_chosen_even_with_key(tmp_path):
    cfg = _dg_cfg()
    cfg.diarization_engine = "pyannote"
    assert transcribe_diarized(tmp_path / "s.ogg", cfg,
                               dg_fn=lambda p, **kw: 1 / 0) is None

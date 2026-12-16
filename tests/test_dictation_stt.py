import pytest

from transcriber import dictation_stt as stt
from transcriber.config import Config
from transcriber.transcribe import Segment


def test_silence_never_sent(monkeypatch):
    monkeypatch.setattr(stt, "transcribe_segments", lambda *a, **k: pytest.fail("network"))
    assert not stt.transcribe(bytes(32000), Config(groq_api_key="test"), private=False)


def test_turbo_and_cleanup_failure(monkeypatch):
    cfg = Config(groq_api_key="test", deepgram_api_key="other")
    monkeypatch.setattr(stt, "voiced_frames", lambda *a, **k: list(range(8)))
    paths = []
    def recognize(path, settings, **kw):
        assert settings.groq_model == "whisper-large-v3-turbo"
        assert settings.diarization_engine == "pyannote"
        paths.append(path)
        return [Segment(0, 1, "Отгрузить 18 станций")], "groq"
    monkeypatch.setattr(stt, "transcribe_segments", recognize)
    def unavailable(cfg):
        raise RuntimeError("quota")
    monkeypatch.setattr(stt, "make_chat", unavailable)
    assert stt.transcribe(bytes(32000), cfg, private=False) == "Отгрузить 18 станций"
    assert not paths[0].exists()
    assert cfg.groq_model == "whisper-large-v3" and cfg.diarization_engine == "deepgram"


def test_private_local_fallback(monkeypatch):
    cfg = Config(groq_api_key="test", deepgram_api_key="other")
    monkeypatch.setattr(stt, "voiced_frames", lambda *a, **k: list(range(5)))
    calls = []
    def local(path, settings):
        assert settings.always_on.privacy_mode
        calls.append(settings.model_size)
        if settings.model_size == "small":
            raise RuntimeError("Модель отсутствует в локальном кэше")
        return [Segment(0, 1, "Согласовано")]
    monkeypatch.setattr("transcriber.transcribe.transcribe", local)
    monkeypatch.setattr(stt, "make_chat", lambda cfg: pytest.fail("network"))
    assert stt.transcribe(bytes(32000), cfg, private=True) == "Согласовано"
    assert calls == ["small", "large-v3"]
    assert not cfg.always_on.privacy_mode


@pytest.mark.parametrize("bad", [
    "Поставить 8 станций ИРЗ, цены не менять.",
    "Поставить 18 станций ИРЗ, цены менять.",
    "Поставить 18 станций АБВ, цены не менять.",
    "Вот письмо заказчику со сроками поставки.",
    None,
])
def test_cleanup_rejects_rewrites(bad):
    original = "Поставить 18 станций ИРЗ цены не менять"
    assert stt._safe_edit(original, bad) == original


def test_cleanup_can_punctuate():
    assert stt._safe_edit("привет как дела", "Привет, как дела?") == "Привет, как дела?"

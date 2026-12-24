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
    def unavailable(*a, **k):
        raise RuntimeError("quota")
    monkeypatch.setattr(stt, "chat_json", unavailable)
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
    monkeypatch.setattr(stt, "chat_json", lambda *a, **k: pytest.fail("network"))
    assert stt.transcribe(bytes(32000), cfg, private=True) == "Согласовано"
    assert calls == ["small", "large-v3"]
    assert not cfg.always_on.privacy_mode


@pytest.mark.parametrize("bad", [
    "Поставить 8 станций АБК, цены не менять.",
    "Поставить 18 станций АБК, цены менять.",
    "Поставить 18 станций АБВ, цены не менять.",
    "Вот письмо заказчику со сроками поставки.",
    None,
])
def test_cleanup_rejects_rewrites(bad):
    original = "Поставить 18 станций АБК цены не менять"
    assert stt.safe_edit(original, bad) == original


def test_cleanup_can_punctuate():
    assert stt.safe_edit("привет как дела", "Привет, как дела?") == "Привет, как дела?"


@pytest.fixture
def heard(monkeypatch):
    """Распознаватель «слышит» заданный текст."""
    said = []
    monkeypatch.setattr(stt, "voiced_frames", lambda *a, **k: list(range(8)))
    monkeypatch.setattr(stt, "transcribe_segments", lambda *a, **k: ([Segment(0, 1, said[0])], "groq"))
    monkeypatch.setattr(stt.vocab, "current", lambda cfg: [])
    return said


def test_slow_model_does_not_hold_the_text(heard, monkeypatch):
    import threading
    import time
    heard.append("Ну, встретимся в среду, нет, извини, в четверг")
    release = threading.Event()
    monkeypatch.setattr(stt, "AI_SECONDS", 0.1)
    monkeypatch.setattr(stt, "chat_json", lambda *a, **k: release.wait(5) and {"text": "поздно"})
    began = time.monotonic()
    assert stt.transcribe(bytes(32000), Config(groq_api_key="t"), private=False) == "Ну, встретимся в четверг"
    assert time.monotonic() - began < 2
    release.set()


def test_one_attempt_on_own_model_and_privacy_before_send(heard, monkeypatch):
    from transcriber.privacy import CloudBlocked
    heard.append("вот, отгрузить 18 станций")
    cfg = Config(groq_api_key="t")
    calls = []

    def chat(messages, key, model, **kw):
        calls.append((model, kw["retries"]))
        cfg.always_on.privacy_mode = True          # включили между распознаванием и правкой
        with pytest.raises(CloudBlocked):
            kw["before_send"]()
        raise CloudBlocked
    monkeypatch.setattr(stt, "chat_json", chat)
    assert stt.transcribe(bytes(32000), cfg, private=False) == "Вот, отгрузить 18 станций"
    assert calls == [("openai/gpt-oss-20b", 1)]


def test_formatting_can_be_switched_off(heard):
    heard.append("Раз. Новый абзац. Два.")
    cfg = Config(groq_api_key="", dictation_format=False)
    assert stt.transcribe(bytes(32000), cfg, private=False) == heard[0]
    cfg.dictation_format = True
    assert stt.transcribe(bytes(32000), cfg, private=False) == "Раз.\n\nДва."


def test_rate_limit_moves_to_the_second_model(heard, monkeypatch):
    models = []

    def recognize(path, cfg, **kw):
        models.append(cfg.groq_model)
        if len(models) == 1:
            raise stt.GroqRateLimited("лимит", 60)
        return [Segment(0, 1, "Готово.")], "groq"
    monkeypatch.setattr(stt, "transcribe_segments", recognize)
    cfg = Config(groq_api_key="t", dictation_cleanup=False)
    assert stt.transcribe(bytes(32000), cfg, private=False) == "Готово."
    assert models == ["whisper-large-v3-turbo", "whisper-large-v3"]


def test_deepgram_is_the_last_resort_and_only_if_chosen(heard, monkeypatch):
    seen = []

    def recognize(path, cfg, **kw):
        seen.append(cfg.diarization_engine)
        if cfg.diarization_engine != "deepgram":
            raise stt.GroqRateLimited("сутки", 3600)
        return [Segment(0, 1, "Готово.")], "deepgram"
    monkeypatch.setattr(stt, "transcribe_segments", recognize)
    cfg = Config(groq_api_key="t", deepgram_api_key="d")
    assert stt.transcribe(bytes(32000), cfg, private=False) == "Готово."
    assert seen == ["pyannote", "pyannote", "deepgram"]
    cfg.diarization_engine = "pyannote"
    with pytest.raises(stt.GroqRateLimited):
        stt.transcribe(bytes(32000), cfg, private=False)


@pytest.mark.parametrize("text, needed", [
    ("Не отправляйте оборудование без предоплаты, это запрещено.", False),
    ("Готово.", False), ("Ну, в общем, готово.", True), ("Нужно, нужно отправить счёт.", True),
    ("Отправьте счёт клиенту потом позвоните ему и напишите мне.", True),
])
def test_request_is_spent_only_when_there_is_something_to_fix(text, needed):
    assert stt._needs_ai(text) is needed


def test_quick_phrase_is_exact_and_never_leaves_the_computer(heard, monkeypatch):
    monkeypatch.setattr(stt, "chat_json", lambda *a, **k: pytest.fail("фраза ушла в облако"))
    cfg = Config(groq_api_key="t", dictation_phrases="моя подпись = С уважением,\\nАнна, ну, вот\nмусор")
    heard.append("Моя подпись.")
    assert stt.transcribe(bytes(32000), cfg, private=False) == "С уважением,\nАнна, ну, вот"
    heard[0] = "Моя подпись стоит на договоре."
    assert stt.transcribe(bytes(32000), cfg, private=False) == heard[0]


@pytest.mark.parametrize("answer", [{}, {"text": " "}, {"text": 5}, []])
def test_useless_edit_is_an_error_not_an_empty_field(monkeypatch, answer):
    monkeypatch.setattr(stt, "chat_json", lambda *a, **k: answer)
    with pytest.raises(ValueError):
        stt.edit("Текст", "короче", Config(groq_api_key="t"))

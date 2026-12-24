"""1.8: ответ по-английски, диктовка с переводом, защита от смены поля, одна сторона записи."""
import time

import pytest

from tests.test_dictation import setup, speak, wait  # noqa: F401
from tests.test_webapi import client
from transcriber import english, webfield
from transcriber.config import Config


@pytest.mark.parametrize("ru, en, ok", [
    ("Скидка 15 процентов, предоплата 50 %", "15% discount, 50% prepayment", True),
    ("Цена 20 000 долларов", "The price is $20,000", True),
    ("Поставим 18 станций", "We will deliver 80 stations", False),
    ("Поставим станции", "We will deliver 18 stations", False),
    ("Пять миллионов тенге", "5 million tenge", True),
    ("Созвонимся в 15:30", "Let's talk at 3:30 pm", True),
    ("Двадцать пять насосов", "25 pumps", True),
    ("Поставим 5 насосов", "We will deliver 9 pumps", False),
    ("Цена 25.50", "Price 85.50", False),
    ("Цена 25,50", "Price 25.50", True),
    ("Аванс 20%, остаток 20%, штраф 3%", "Advance 20%, balance, penalty 3%", False),
    ("Созвон в 15 часов", "Call at 3 pm", True),
    ("Пара недель, 5 млн рублей", "2 weeks, 5 million rubles", True),
    ("5 млн рублей", "5 thousand rubles", False),
    ("Поставка через 3 дня", "Delivery in 3 days", True),
    ("Поставка через 3 дня", "Delivery in 8 days", False),
    ("Созвон в 3 дня", "Call at 3 pm", True),
    ("Поставка за 3 часа", "Delivery in 8 hours", False),
    ("Поставка 5 декабря, 18 станций", "Delivery on December 5, 18 stations", True),
])
def test_numbers_are_compared(ru, en, ok):
    assert english.numbers_kept(ru, en) is ok


def test_translation_sends_only_the_phrase_and_refuses_russian_back():
    sent = []

    def chat(messages, key, model, **kw):
        sent.append((messages, model))
        return {"text": "We agree."}
    cfg = Config(groq_api_key="k", live_terms="ESP = УЭЦН")
    assert english.translate(" Мы согласны ", cfg, chat) == "We agree."
    assert sent[0][1] == cfg.dictation_ai_model and "УЭЦН = ESP" in sent[0][0][0]["content"]
    with pytest.raises(Exception):
        english.translate("Мы согласны", cfg, lambda *a, **k: {"text": "Мы согласны"})


def _speak_english(d, rec):
    from tests.test_recorder_manual import SILENCE, SPEECH

    d.state.cfg.groq_api_key = "k"
    d.press_english()
    for _ in range(10):
        rec._handle(SPEECH, SILENCE)
    d.toggle()
    wait(d)


def test_dictation_in_english_and_wrong_numbers_stay_out_of_the_field(setup):  # noqa: F811
    d, rec, actions = setup
    d.to_english = lambda text, cfg: "Dictation test"
    _speak_english(d, rec)
    assert actions == [("Dictation test", (1, 2))]
    d.to_english = lambda text, cfg: "Dictation test 45"
    _speak_english(d, rec)
    assert "Проверьте числа" in actions[-1] and len(actions) == 2 and d.last == "Dictation test 45"
    speak(d, rec)
    d.toggle()
    wait(d)
    assert actions[-1] == ("Тест диктовки", (1, 2))          # обычная клавиша снова по-русски


def test_failed_translation_can_be_repeated_as_translation(setup):  # noqa: F811
    d, rec, actions = setup
    d.to_english = lambda text, cfg: 1 / 0
    _speak_english(d, rec)
    d.to_english = lambda text, cfg: "Ready"
    d.retry()
    wait(d)
    assert d.last == "Ready"


def test_private_mode_never_translates(setup):  # noqa: F811
    d, rec, actions = setup
    d.state.cfg.groq_api_key, d.state.cfg.always_on.privacy_mode = "k", True
    d.press_english()
    assert d.phase == "idle" and "Groq" in actions[-1]


def test_text_does_not_go_to_another_field_of_the_page(setup):  # noqa: F811
    d, rec, actions = setup
    ids = [(1, 2)]
    d.desktop.field = lambda target: webfield.Field(lambda: ids[0])
    speak(d, rec)
    time.sleep(.05)
    ids[0] = (1, 3)
    d.toggle()
    wait(d)
    assert len(actions) == 1 and "Скопировать" in actions[0]


def test_unknown_field_is_not_a_reason_to_refuse():
    broken = webfield.Field(lambda: 1 / 0)
    time.sleep(.05)
    assert broken.same()


def test_reply_api(tmp_path, monkeypatch):
    c, state = client(tmp_path)
    state.cfg.groq_api_key, state.cfg.always_on.privacy_mode = "k", False
    monkeypatch.setattr(english, "translate", lambda text, cfg: "We can give 40%.")
    assert c.post("/api/live/reply", json={"text": "Дадим 14 %"}).json() == {"text": "We can give 40%.", "check": True}
    assert c.post("/api/live/reply", json={"text": " "}).status_code == 400
    state.cfg.always_on.privacy_mode = True
    assert c.post("/api/live/reply", json={"text": "Да"}).status_code == 400


def test_unconfirmed_field_is_refused_and_phrases_stay_local(setup):  # noqa: F811
    ids = [lambda: (1, 2)]
    known = webfield.Field(lambda: ids[0]())
    time.sleep(.05)
    ids[0] = lambda: time.sleep(1)
    assert not known.same(timeout=.05)
    d, rec, _ = setup
    seen = []
    d.transcribe = lambda pcm, cfg, *, private: seen.append(cfg.dictation_phrases) or "Да"
    d.to_english = lambda text, cfg: "Yes"
    d.state.cfg.dictation_phrases = "моя подпись = Анна"
    _speak_english(d, rec)
    assert seen == [""]


def test_the_pressed_shortcut_decides_when_dictation_ends(setup):  # noqa: F811
    d, rec, _ = setup
    d.state.cfg.groq_api_key = "k"
    d.state.cfg.dictation_hotkey, d.state.cfg.dictation_english_hotkey = "f9", "ctrl+win"
    speak(d, rec)
    d.press_english()                    # может быть началом Ctrl+Win+стрелки
    assert d.phase == "listen" and d.closing
    d.abort()
    assert d.phase == "listen"
    d.press()
    wait(d)
    assert d.phase == "idle"

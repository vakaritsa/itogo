"""1.9: вопрос по встречам, «чего он хочет», словарь из правок диктовки."""
import json

import pytest

from tests.test_webapi import client
from transcriber import gist, recall, vocab
from transcriber.config import Config
from transcriber.live import Line

MEETING = """---
title: Созвон с поставщиком
date: 2026-12-20 10:00
project: Поставка
participants: [Вы, Анна]
{extra}---

## Решения
- Цена {price} долларов за станцию

## Разговор

**Вы** (1:05)

Какая скидка при полной предоплате?

**Анна** (1:20)

Четырнадцать процентов.
"""


def _meetings(root, **private):
    (root / "2026-12").mkdir()
    (root / "2026-12" / "1.md").write_text(MEETING.format(extra="", price="21 000"), encoding="utf-8")
    (root / "2026-12" / "2.md").write_text(MEETING.format(extra="private: true\n", price="99 000"), encoding="utf-8")


def _chat(answer, sent=None):
    def chat(messages, key, model, **kw):
        kw["before_send"]()
        if sent is not None:
            sent.append((json.loads(messages[1]["content"]), model))
        return answer
    return chat


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(vocab, "STORE", tmp_path / "dictionary.json")
    root = tmp_path / "t"
    root.mkdir()
    _meetings(root)
    return root


def test_question_sends_pieces_with_the_next_reply_but_never_private(store):
    sent, cfg = [], Config(groq_api_key="k")
    r = recall.ask(store, "Какую скидку дают при предоплате?", cfg,
                   _chat({"found": True, "answer": "Скидка 14 %.", "used": [2]}, sent))
    body = json.dumps(sent[0][0], ensure_ascii=False)
    assert "Четырнадцать процентов" in body and "99 000" not in body
    assert sent[0][1] == cfg.dictation_ai_model
    assert r["answer"] == "Скидка 14 %." and not r["check"] and r["private"] == 1
    assert [(s["who"], s["at"]) for s in r["sources"]] == [("Анна", "1:20")]


@pytest.mark.parametrize("out, answer, check", [
    ({"found": True, "answer": "Скидка 40 %.", "used": [2]}, "Скидка 40 %.", True),
    ({"found": True, "answer": "Скидка 14 %.", "used": [77, True, "1", {}]}, "", False),
    ({"found": True, "answer": "Скидка 14 %."}, "", False),
    ({"found": False, "answer": "Не знаю", "used": [1]}, "", False),
])
def test_answer_without_support_is_not_shown(store, out, answer, check):
    r = recall.ask(store, "скидка при предоплате", Config(groq_api_key="k"), _chat(out))
    assert (r["answer"], r["check"]) == (answer, check) and r["sources"]


def test_number_from_the_question_is_not_a_proof(store):
    r = recall.ask(store, "Скидка 40 %?", Config(groq_api_key="k"), _chat({"found": True, "answer": "Да, 40 %.", "used": [1]}))
    assert r["check"]


def test_private_mark_survives_notepad_and_broken_header_is_not_sent(store):
    private = store / "2026-12" / "2.md"
    private.write_text(private.read_text(encoding="utf-8"), encoding="utf-8-sig")
    (store / "2026-12" / "3.md").write_text("private: true\n\n**Анна** (0:05)\n\nСкидка 77 процентов\n", encoding="utf-8")
    sent = []
    recall.ask(store, "скидка цена", Config(groq_api_key="k"), _chat({}, sent))
    assert not {"99 000", "77 процентов"} & {w for w in ("99 000", "77 процентов") if w in str(sent)}


@pytest.mark.parametrize("mark, private", [("true", True), ("True", True), ('"yes"', True), ("false", False), ("", False)])
def test_private_mark_edited_by_hand(mark, private):
    from transcriber.privacy import is_private

    assert is_private(f"---\ntitle: А\nprivate: {mark}\n---\n\nтекст") is private


def test_question_without_cloud_or_matches_sends_nothing(store):
    def boom(*a, **k):
        raise AssertionError("запрос не нужен")
    assert recall.ask(store, "скидка", Config(), boom, cloud=False)["sources"]
    assert recall.ask(store, "таможня Антарктиды", Config(groq_api_key="k"), boom)["sources"] == []


@pytest.mark.parametrize("question", ["На какой цене остановились?", "Какие цены?", "Что с ценами на станции", "цена"])
def test_question_ignores_endings(store, question):
    r = recall.ask(store, question, Config(), cloud=False)
    assert "21 000" in r["sources"][0]["text"]


def test_question_finds_other_spellings(store):
    vocab.save([{"term": "дисконт", "heard": ["скидка"]}])
    r = recall.ask(store, "Какой дисконт?", Config(), cloud=False)
    assert any("скидка" in s["text"] for s in r["sources"])


def test_pieces_stay_within_the_limit(tmp_path):
    (tmp_path / "m").mkdir()
    long = "\n\n".join(f"**Вы** ({i}:00)\n\nСкидка {'слово ' * 200}" for i in range(60))
    (tmp_path / "m" / "1.md").write_text(f"---\ntitle: А\ndate: 2026-12-01 10:00\n---\n\n{long}\n", encoding="utf-8")
    entry = {"rel": "m/1.md", "title": "А", "project": "", "participants": [], "date": "2026-12-01 10:00"}
    found, _ = recall.search(tmp_path, "скидка", [entry])
    assert found and sum(len(f["text"]) for f in found) <= recall.MAX_CHARS


def test_ask_api_falls_back_to_places(tmp_path, monkeypatch):
    from transcriber.ai.llm import LLMQuotaExhausted

    c, state = client(tmp_path)
    monkeypatch.setattr(vocab, "STORE", tmp_path / "dictionary.json")
    _meetings(tmp_path)
    real = recall.ask

    def ask(root, q, cfg, cloud=True, rel=""):
        if cloud:
            raise LLMQuotaExhausted("всё")
        return real(root, q, cfg, cloud=False)
    monkeypatch.setattr(recall, "ask", ask)
    monkeypatch.setattr("transcriber.ai.enhance.ai_allowed", lambda cfg: True)
    r = c.post("/api/ask", json={"question": "скидка"}).json()
    assert r["failed"] and r["sources"] and not r["answer"]
    assert c.post("/api/ask", json={"question": " "}).status_code == 400
    assert c.post("/api/ask", json={"question": "а" * 301}).status_code == 400


def _lines(*texts, step=10):
    return [Line(i, i * step, t) for i, t in enumerate(texts, 1)]


def test_gist_keeps_only_supported_items_and_marks_wrong_numbers():
    rows = [{"kind": "ask", "ru": "Дадите скидку 10 %?", "line": 1}, {"kind": "term", "ru": "Поставка за 80 дней", "line": 2},
            {"kind": "want", "ru": "Лишнее", "line": 9}, {"kind": "joke", "ru": "Нет", "line": 1}, "мусор",
            {"kind": "want", "ru": " ", "line": 1}]
    got = gist.wants(_lines("Can you give us 10%?", "Delivery within 18 days"), Config(groq_api_key="k"), chat=_chat({"items": rows}))
    assert [(x["line"], x["check"]) for x in got] == [(1, False), (2, True)]


def test_gist_takes_only_the_last_minutes():
    lines = _lines(*["word"] * 100)
    assert [x.id for x in gist.recent(lines)] == list(range(70, 101))
    assert gist.recent(lines, now=1400) == [] and gist.wants([], Config()) == []


def test_gist_respects_private_mode():
    from transcriber.privacy import CloudBlocked

    cfg = Config(groq_api_key="k")
    cfg.always_on.privacy_mode = True
    with pytest.raises(CloudBlocked):
        gist.wants(_lines("Hello"), cfg, chat=_chat({"items": []}))


def test_gist_api_needs_speech(tmp_path):
    c, state = client(tmp_path)
    assert c.post("/api/live/gist").status_code == 400


@pytest.mark.parametrize("old, new, pairs", [
    ("Спросите Айгирим про отчёт", "Спросите Айгерим про отчёт", [("Айгерим", ["Айгирим"])]),
    ("Отправьте в а бэ ка сегодня", "Отправьте в АБК сегодня", [("АБК", ["а бэ ка"])]),
    ("компания абк ответила", "компания АБК ответила", [("АБК", [])]),
    ("Поставим 18 станций", "Поставим 80 станций", []),
    ("аванс пятнадцать процентов", "аванс пятьдесят процентов", []),
    ("до пятнадцати дней", "до пятидесяти дней", []),
    ("мы на месте", "мы не месте", []),
    ("Добрый день", "Добрый день, коллеги", []),
    ("добрый день", "Добрый день", []),
])
def test_corrections_offer_only_words(old, new, pairs):
    assert [(p["term"], p["heard"]) for p in vocab.corrections(old, new)] == pairs


def test_corrections_api_and_last_dictation(tmp_path):
    c, state = client(tmp_path)
    assert c.post("/api/dictionary/corrections", json={"old": "Айгирим тут", "new": "Айгерим тут"}).json()["pairs"]
    assert c.post("/api/dictionary/corrections", json={"old": 1, "new": ""}).status_code == 400
    assert c.get("/api/dictation/history").json() == {"on": True, "items": [], "last": ""}

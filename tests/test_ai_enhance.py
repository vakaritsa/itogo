import json

import pytest

from transcriber.ai.enhance import (Turn, clean_turns, enhance_file, parse, raw_path,
                                    render, summarize)
from transcriber.ai.llm import Chat, LLMError, LLMQuotaExhausted
from transcriber.journal import speakers

MD = """---
date: 2026-07-27 08:44
duration: 5m
source_app: Zoom
participants: ["[[Вы]]", "[[Спикер 1]]"]
project:
tags: [встреча]
engine: groq
---

**Вы** (0:00)

ну вот здравствуйте хотел уточнить по поставке на abk

**Спикер 1** (0:05)

Продолжение следует...

**Вы** (0:08)

в пятницу отгрузили до 3 что 30 и 4 250

**Спикер 1** (0:20)

да всё верно отправлю документы в понедельник
"""


def fake_clean(messages):
    """Ведёт себя как модель: правит текст, сохраняя номера."""
    try:
        payload = json.loads(messages[-1]["content"])
    except ValueError:
        payload = {}                      # запрос итогов приходит обычным текстом
    if "turns" in payload:
        return {"turns": [{"i": t["i"], "text": t["text"].capitalize() + "."}
                          for t in payload["turns"]]}
    return {"summary": ["Поставка на АБК"], "decisions": ["Документы — в понедельник"],
            "tasks": [{"who": "Спикер 1", "what": "Отправить документы", "due": "понедельник"}]}


def chat_like(fn):
    fn.used = ["test-model"]
    return fn


def test_parse_reads_turns():
    fm, turns = parse(MD)
    assert fm[0] == "date: 2026-07-27 08:44"
    assert [t.who for t in turns] == ["Вы", "Спикер 1", "Вы", "Спикер 1"]


def test_junk_turn_dropped_and_neighbours_merged():
    _, turns = parse(MD)
    out, failed = clean_turns(turns, fake_clean, ["АБК"])
    assert failed == 0
    assert [t.who for t in out] == ["Вы", "Спикер 1"]       # «Продолжение следует» ушло
    assert out[0].ts == "0:00"
    assert "Ну вот здравствуйте" in out[0].text and "В пятницу" in out[0].text


def test_failed_chunk_keeps_original_text():
    def boom(messages):
        raise LLMError("лимит")
    _, turns = parse(MD)
    out, failed = clean_turns(turns, boom, [])
    assert failed == 1
    assert out[0].text.startswith("ну вот здравствуйте")


def test_model_dropping_real_text_is_ignored():
    def dropper(messages):
        payload = json.loads(messages[-1]["content"])
        return {"turns": [{"i": t["i"], "text": ""} for t in payload["turns"]]}
    turns = [Turn("Вы", "0:00", "в пятницу отгрузили станцию управления на АБК, документы курьером")]
    out, _ = clean_turns(turns, dropper, [])
    assert out[0].text == turns[0].text


def test_model_retelling_instead_of_editing_is_ignored():
    long = "слово " * 80
    def reteller(messages):
        payload = json.loads(messages[-1]["content"])
        return {"turns": [{"i": t["i"], "text": "Кратко."} for t in payload["turns"]]}
    out, _ = clean_turns([Turn("Вы", "0:00", long)], reteller, [])
    assert out[0].text == long


def test_summary_skipped_for_tiny_talk():
    assert summarize([Turn("Вы", "0:00", "Алло, перезвоню.")], fake_clean) is None


def test_render_has_sections_and_keeps_speakers_parseable():
    md = render(["date: x", "participants: []", "project:"],
                [Turn("Вы", "0:00", "Привет."), Turn("Спикер 1", "0:05", "Добрый день.")],
                {"summary": ["Поздоровались"], "decisions": [],
                 "tasks": [{"who": "Вы", "what": "Перезвонить", "due": ""}]}, "m")
    assert "## Кратко" in md and "## Задачи" in md and "- [ ] **Вы** — Перезвонить" in md
    assert "ai: m" in md
    assert '"[[Вы]]", "[[Спикер 1]]"' in md
    assert speakers(md) == ["Вы", "Спикер 1"]            # журнал и переименование работают


def test_enhance_file_saves_raw_and_reprocesses_from_it(tmp_path, monkeypatch):
    import transcriber.ai.enhance as enh
    monkeypatch.setattr(enh, "MIN_SUMMARY_CHARS", 0)
    f = tmp_path / "2026-07" / "a.md"
    f.parent.mkdir()
    f.write_text(MD, encoding="utf-8")
    res = enhance_file(f, chat_like(fake_clean), ["АБК"])
    assert res["summary"] is True
    assert raw_path(f).read_text(encoding="utf-8") == MD
    first = f.read_text(encoding="utf-8")
    assert "## Решения" in first and "ai: test-model" in first
    enhance_file(f, chat_like(fake_clean), ["АБК"])         # второй раз — из исходника
    assert f.read_text(encoding="utf-8") == first


def test_chat_falls_back_to_next_model_on_daily_limit():
    calls = []
    def call(messages, api_key, model):
        calls.append(model)
        if model == "a":
            raise LLMQuotaExhausted("a: дневной лимит")
        return {"ok": True}
    chat = Chat("k", ["a", "b"], call=call)
    assert chat([]) == {"ok": True}
    assert chat([]) == {"ok": True}
    assert calls == ["a", "b", "b"]                        # исчерпанную больше не дёргаем
    assert chat.used == ["b"]


def _state(tmp_path):
    from pathlib import Path
    from transcriber.state import AppState

    class AO:
        privacy_mode = False

        def __init__(self, root):
            self.output_dir = str(root)

        @property
        def root(self):
            return Path(self.output_dir)

        @property
        def pending_dir(self):
            return self.root / "pending"

        @property
        def archive_dir(self):
            return self.root / "archive"

    class Cfg:
        groq_api_key = "k"
        ai_enabled = True
        ai_summary = True
        keyterms = ["АБК"]

        def __init__(self, root):
            self.always_on = AO(root)

    return AppState(Cfg(tmp_path))


def test_state_enhance_tracks_errors(tmp_path):
    st = _state(tmp_path)
    f = tmp_path / "2026-07" / "a.md"
    f.parent.mkdir()
    f.write_text(MD, encoding="utf-8")

    def boom(*a, **kw):
        raise LLMQuotaExhausted("дневной лимит")
    assert st.enhance(f, enhance_fn=boom, chat_fn=object()) is False
    assert "дневной лимит" in st.snapshot(full=False)["ai"]["errors"]["2026-07/a.md"]
    ok = st.enhance(f, enhance_fn=lambda *a, **kw: {"failed_chunks": 0}, chat_fn=object())
    assert ok is True
    assert st.snapshot(full=False)["ai"]["errors"] == {}


def test_rename_also_updates_raw_copy(tmp_path):
    from fastapi.testclient import TestClient
    from transcriber.webapi import build_app

    st = _state(tmp_path)
    f = tmp_path / "2026-07" / "a.md"
    f.parent.mkdir()
    f.write_text(MD, encoding="utf-8")
    raw_path(f).parent.mkdir()
    raw_path(f).write_text(MD, encoding="utf-8")
    c = TestClient(build_app(st))
    r = c.post("/api/transcript/rename_speaker",
               json={"rel": "2026-07/a.md", "old": "Спикер 1", "new": "Анна"})
    assert r.status_code == 200
    assert "**Анна**" in raw_path(f).read_text(encoding="utf-8")


def test_enhance_endpoint_refuses_in_privacy_mode(tmp_path):
    from fastapi.testclient import TestClient
    from transcriber.webapi import build_app

    st = _state(tmp_path)
    st.cfg.always_on.privacy_mode = True
    f = tmp_path / "2026-07" / "a.md"
    f.parent.mkdir()
    f.write_text(MD, encoding="utf-8")
    c = TestClient(build_app(st))
    assert c.post("/api/transcript/enhance", json={"rel": "2026-07/a.md"}).status_code == 400


def test_long_same_speaker_turns_stay_separate_paragraphs():
    turns = [Turn("Вы", "0:00", "а" * 300), Turn("Спикер 1", "0:10", "Продолжение следует..."),
             Turn("Вы", "0:20", "б" * 300)]
    out, _ = clean_turns(turns, lambda m: {"turns": []}, [])
    assert [(t.who, t.ts) for t in out] == [("Вы", "0:00"), ("Вы", "0:20")]


def test_non_breaking_hyphens_normalised():
    def model(messages):
        payload = json.loads(messages[-1]["content"])
        return {"turns": [{"i": t["i"], "text": "Какая\u2011то\u00a0таблица"} for t in payload["turns"]]}
    out, _ = clean_turns([Turn("Вы", "0:00", "какая то таблица")], model, [])
    assert out[0].text == "Какая-то таблица"


def test_summary_keeps_russian_speaker_labels():
    from transcriber.ai.enhance import _norm_summary
    out = _norm_summary({"summary": ["Интернет\u2011таблицы"], "decisions": [],
                         "tasks": [{"who": "Speaker 4", "what": "Оплатить", "due": ""}]})
    assert out["tasks"][0]["who"] == "Спикер 4"
    assert out["summary"] == ["Интернет-таблицы"]

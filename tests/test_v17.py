"""1.7: запас запросов, предупреждение перед отправкой, условия, убранные задачи, поиск, поле браузера."""
import threading
import time
from datetime import datetime
from types import SimpleNamespace as NS

import pytest

from transcriber import brief, index, quota, sensitive, share, task_archive, vocab, webfield

DOC = """---
date: 2026-07-24 10:00
title: Обсуждение маржи
---

## Решения
- Цена станции 20 000 долларов
- Наша маржа 15 %, клиенту не говорим

## Задачи
- [x] **Анна** — отправить КП
- [ ] **Вы** — посчитать себестоимость
- [ ] **Вы** — позвонить

---

**Вы** (0:01)
Пусть это останется между нами.

**Анна** (0:05)
Отношения между нами хорошие.
"""


@pytest.fixture(autouse=True)
def clean_quota(monkeypatch):
    monkeypatch.setattr(quota, "_observations", {})
    monkeypatch.setattr(quota, "_requests", {})
    monkeypatch.setattr(webfield, "_busy", threading.Lock())


def _cfg(**more):
    return NS(groq_api_key="k", deepgram_api_key="", ai_models=["big"], ai_enabled=True, **more)


def test_reserve_protects_only_the_summary_models_and_refills_with_time():
    head = {"x-ratelimit-remaining-requests": "10", "x-ratelimit-limit-requests": "100"}
    assert not quota.reserved(_cfg(), "big")                 # ещё ничего не знаем
    quota.observe("groq", "llm", "big", "k", head)
    quota.observe("groq", "llm", "small", "k", head)
    assert quota.reserved(_cfg(), "big") and not quota.reserved(_cfg(), "small")
    assert quota.left("groq", "llm", "big", "k", time.time() + 43200) == pytest.approx(60, abs=.1)
    assert quota.left("groq", "llm", "big", "other") is None


def test_live_translation_leaves_the_reserve_alone(monkeypatch):
    from transcriber import live
    from transcriber.ai import llm

    used = []
    monkeypatch.setattr(llm, "chat_json", lambda m, key, model, **kw: used.append(model) or {"lines": []})
    monkeypatch.setattr(vocab, "keyterms", lambda cfg: [])
    cfg = _cfg(cloud_proxy="")
    cfg.ai_models = [live.MODELS[0]]
    quota.observe("groq", "llm", live.MODELS[0], "k",
                  {"x-ratelimit-remaining-requests": "3", "x-ratelimit-limit-requests": "100"})
    live.groq_translate(cfg, set(), None)([], [])
    assert used == [live.MODELS[1]]


def test_internal_lines_are_found_and_can_be_left_out():
    d = share.collect(DOC, share.PARTS)
    found = sensitive.find(d["sections"], d["title"])
    assert [f["section"] for f in found] == ["Название", "Решения", "Задачи", "Разговор"]
    clean = share.as_text(DOC, share.PARTS, sensitive.pattern())
    assert "15 %" not in clean and "себестоимость" not in clean and "останется" not in clean
    assert "20 000" in clean and "Отношения между нами" in clean
    left = share.collect(DOC, share.PARTS, sensitive.pattern())
    assert left["task_done"] == [True, False] and len(dict(left["sections"])["Задачи"]) == 2


def test_own_words_and_harmless_lookalikes():
    assert sensitive.find([("Решения", ["Берём у Завода Пример"])], own="Завода  Пример, ")
    assert not sensitive.find([("Решения", ["Клиент не сообщил адрес доставки", "Закупка канцелярии запланирована на пятницу"])])
    assert not sensitive.find([("Решения", ["Откатили обновление", "a marginal case"])])


def test_terms_are_listed_newest_first_without_repeats():
    docs = {"b": "---\ntitle: x\n---\n## Кратко\n- Сошлись: согласовали 5 000 долларов\n## Решения\n- Согласовали цену 5 000 долларов\n- Штраф 5 000 долларов\n- Срок поставки 60 дней\n- Созвон через 2 дня",
            "a": "---\ntitle: x\n---\n## Решения\n- Согласовали предоплату 30 %\n- Согласовали скидку 30 %"}
    found = [{"rel": r, "title": r, "date": "2026-07-0" + n} for r, n in (("b", "2"), ("a", "1"))]
    got = brief.terms(found, docs.get)
    assert [t["line"] for t in got] == ["Согласовали цену 5 000 долларов", "Штраф 5 000 долларов", "Срок поставки 60 дней",
                                        "Согласовали предоплату 30 %", "Согласовали скидку 30 %"]


def test_archive_survives_a_rename_and_never_touches_done(tmp_path):
    store = tmp_path / "a.json"
    task = {"rel": "old.md", "key": "k", "date": "2026-06-01 10:00", "done": False, "text": "Цена +10 %"}
    done, fresh = {**task, "key": "d", "done": True}, {**task, "key": "f", "date": "2026-07-20"}
    odd = {**task, "key": "o", "date": ""}
    old = task_archive.stale([task, done, fresh, odd], 30, datetime(2026, 7, 24))
    assert old == [task]
    assert task_archive.put(old, [{"rel": "old.md", "session": "s"}], store) == 1
    minus = {**task, "text": "Цена −10 %"}
    assert not task_archive.mark([minus], [{"rel": "old.md", "session": "s"}], store)[0]["archived"]
    renamed = [{**task, "rel": "new.md"}, {**fresh, "rel": "new.md", "text": "x"}]
    task_archive.mark(renamed, [{"rel": "new.md", "session": "s"}], store)
    assert [t["archived"] for t in renamed] == [True, False]
    assert task_archive.restore(store) == 1 and task_archive.restore(store) == 0
    store.write_text("{сбой", encoding="utf-8")
    assert not task_archive.mark([dict(task)], [], store)[0]["archived"]
    with pytest.raises(ValueError):
        task_archive.put([task], [], store)
    assert store.read_text(encoding="utf-8") == "{сбой"


def test_search_uses_every_spelling_from_the_dictionary(tmp_path):
    words = [{"term": "Айгерим", "heard": ["Айгирим"]}, {"term": "ОПИ", "heard": ["АПИ"]}]
    assert vocab.variants("звонок айгерим", words) == ["звонок Айгирим"]
    assert vocab.variants("капитал", words) == []
    assert "Айгирим АПИ" in vocab.variants("Айгерим ОПИ", words)
    (tmp_path / "d").mkdir()
    for name, text in (("a", "звонила Айгирим"), ("b", "звонила Айгерим"), ("c", "никто")):
        (tmp_path / "d" / f"{name}.md").write_text(f"---\ndate: 2026-07-24 10:00\n---\n{text}", encoding="utf-8")
    assert len(index.search_any(tmp_path, ["айгерим", *vocab.variants("айгерим", words)])) == 2


@pytest.mark.parametrize("role, properties, password, yes", [
    ("textbox", "readonly=false;multiline=true", False, True),
    ("textbox", "multiline=false", False, False),
    ("combobox", "multiline=true", False, False),            # строка поиска Google
    ("textbox", "multiline=true;readonly=true", False, False),
    ("textbox", "multiline=true", True, False),
    (None, None, None, False),
])
def test_only_an_editable_multiline_box_takes_line_breaks(role, properties, password, yes):
    assert webfield.judge(role, properties, password) is yes


def test_a_hung_page_does_not_hold_dictation():
    began = time.monotonic()
    assert webfield.multiline(lambda: time.sleep(2), timeout=.05) is False
    assert time.monotonic() - began < 1


def test_first_empty_answer_of_a_browser_is_asked_again():
    answers = [("region", "", False), ("textbox", "multiline=true", False)]
    assert webfield.multiline(lambda: answers.pop(0), timeout=.5) is True


def test_retry_after_does_not_erase_the_known_rest():
    quota.observe("groq", "llm", "big", "k", {"x-ratelimit-remaining-requests": "5", "x-ratelimit-limit-requests": "100"})
    quota.observe("groq", "llm", "big", "k", {"retry-after": "3"})
    quota.observe("groq", "llm", "big", "k", {"x-ratelimit-remaining-requests": "4"})
    assert quota.reserved(_cfg(), "big")


@pytest.mark.parametrize("line", ["Закупка 500 тысяч", "Купили за 100", "Клиенту не говорить", "Входящая цена 5",
                                  "Не показывать нашему заказчику", "Между нами, цена 100"])
def test_other_ways_to_say_internal(line):
    assert sensitive.find([("Решения", [line])])


def test_hidden_people_and_a_separate_file(tmp_path, monkeypatch):
    from tests.test_webapi import client
    from transcriber import winshell

    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "a.md").write_text(DOC.replace("title: Обсуждение маржи", 'title: Созвон\nparticipants: ["[[Вы]]", "[[Завод Пример]]"]'),
                                         encoding="utf-8")
    files = []
    monkeypatch.setattr(winshell, "copy_file", files.append)
    c, state = client(tmp_path)
    state.cfg.share_words = "Завод Пример"
    ask = {"rel": "d/a.md", "parts": ["Решения"]}
    plain = c.post("/api/transcript/share", json={**ask, "action": "text"}).json()
    assert [w["section"] for w in plain["warnings"]] == ["Участники", "Решения"]
    assert "Завод" not in c.post("/api/transcript/share", json={**ask, "action": "text", "hide": True}).json()["text"]
    for hide in (True, False):
        assert c.post("/api/transcript/share", json={**ask, "action": "txt", "hide": hide}).status_code == 200
    assert files[0] != files[1] and "маржа" not in files[0].read_text(encoding="utf-8-sig")


def test_archive_api_hides_and_restores(tmp_path, monkeypatch):
    from tests.test_webapi import client

    monkeypatch.setattr(task_archive, "STORE", tmp_path / "ta.json")
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "a.md").write_text(DOC, encoding="utf-8")
    c, _ = client(tmp_path)
    assert sum(t["stale"] for t in c.get("/api/overview").json()["tasks"]) == 2
    text = "**Вы** — позвонить"
    assert c.post("/api/tasks/archive", json={"task": {"rel": "d/a.md", "text": text}}).json() == {"changed": 1}
    assert c.post("/api/tasks/archive", json={"task": {"rel": "d/a.md", "text": "нет"}}).status_code == 409
    assert c.post("/api/tasks/archive", json={}).status_code == 400
    assert c.post("/api/tasks/archive", json={"stale": True}).json() == {"changed": 1}
    assert [t["archived"] for t in c.get("/api/overview").json()["tasks"]] == [False, True, True]
    assert c.post("/api/tasks/archive", json={"restore": True}).json() == {"changed": 2}

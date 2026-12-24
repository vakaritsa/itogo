"""1.11: вопрос об одной встрече."""
import json

import pytest

from tests.test_v19 import MEETING
from transcriber import recall
from transcriber.config import Config


@pytest.fixture
def two(tmp_path):
    d = tmp_path / "2026-12"
    d.mkdir()
    (d / "a.md").write_text(MEETING.format(extra="", price=21000), encoding="utf-8")
    (d / "b.md").write_text(MEETING.format(extra="", price=99000), encoding="utf-8")
    (d / "p.md").write_text(MEETING.format(extra="private: true\n", price=5000), encoding="utf-8")
    return tmp_path


def test_question_about_one_meeting_sends_only_it(two):
    sent = []

    def chat(messages, *a, **k):
        sent.append(json.loads(messages[1]["content"]))
        return {"found": True, "answer": "Цена 21000 долларов.", "used": [1]}
    r = recall.ask(two, "О чём договорились?", Config(groq_api_key="k"), chat, rel="2026-12/a.md")
    text = json.dumps(sent, ensure_ascii=False)
    assert "21000" in text and "99000" not in text and "5000 " not in text.replace("21000", "")
    assert r["answer"] and all(s["rel"] == "2026-12/a.md" for s in r["sources"])


def test_private_or_unknown_meeting_is_not_sent(two):
    def boom(*a, **k):
        raise AssertionError("ушло в облако")
    for rel in ("2026-12/p.md", "2026-12/none.md", "../a.md"):
        r = recall.ask(two, "О чём договорились?", Config(groq_api_key="k"), boom, rel=rel)
        assert r["answer"] == "" and r["sources"] == []


def test_long_meeting_stays_within_limit(two):
    body = "".join(f"\n**Анна** ({i // 60}:{i % 60:02d})\n\n{'слово ' * 60}{i}\n" for i in range(300))
    (two / "2026-12" / "a.md").write_text(MEETING.format(extra="", price=1) + body, encoding="utf-8")
    entry = {"rel": "2026-12/a.md", "title": "", "date": "2026-12-20 10:00"}
    got = recall.whole(two, entry, [])
    assert got[0]["who"] == "Решения" and sum(len(g["text"]) for g in got) <= recall.MAX_CHARS


def test_meeting_made_private_during_search_is_not_sent(two, monkeypatch):
    found = recall.search(two, "цена", [{"rel": "2026-12/a.md", "title": "", "project": "", "participants": [], "date": ""}])
    monkeypatch.setattr(recall, "search", lambda *a: found)
    (two / "2026-12" / "a.md").write_text(MEETING.format(extra="private: true\n", price=1), encoding="utf-8")

    def boom(*a, **k):
        raise AssertionError("ушло в облако")
    assert recall.ask(two, "цена", Config(groq_api_key="k"), boom, rel="2026-12/a.md")["answer"] == ""


def test_wrong_meeting_type_never_means_all_meetings(tmp_path):
    from tests.test_webapi import client
    c, _ = client(tmp_path)
    for bad in (False, 0, [], None):
        assert c.post("/api/ask", json={"question": "цена", "rel": bad}).status_code == 400

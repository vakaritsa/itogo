import io
import json
import wave

from transcriber import voices
from transcriber.ai.enhance import Turn, guess_names
from transcriber.journal import parse_frontmatter

from .test_webapi import client

MD = """---
date: 2026-12-07 10:07
names: {"Спикер 2": "Роман"}
engine: deepgram
session: 2026-12-07_10-07-18
---

**Спикер 1** (0:01)

добрый день начнём

**Спикер 2** (0:05)

да слушаю
"""
ANNA, IVAN = [1.0, 0.1, 0.0], [0.0, 0.2, 1.0]


def setup(tmp_path, monkeypatch, prints):
    monkeypatch.setattr(voices, "STORE", tmp_path / "known.json")
    d = tmp_path / "archive" / "2026-12-07_10-07-18"
    d.mkdir(parents=True)
    with wave.open(str(d / "sys.wav"), "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        w.writeframes(b"\0\0" * 16000 * 10)
    (d / voices.PRINTS).write_text(json.dumps(prints), encoding="utf-8")
    f = tmp_path / "2026-12" / "a.md"
    f.parent.mkdir()
    f.write_text(MD, encoding="utf-8")
    return client(tmp_path)[0], f, d


def test_named_voice_is_suggested_next_time(tmp_path, monkeypatch):
    c, f, d = setup(tmp_path, monkeypatch, {"Спикер 1": ANNA, "Спикер 2": IVAN})
    people = c.get("/api/transcript/people?rel=2026-12/a.md").json()["people"]
    assert [(p["who"], p["guess"], p["how"]) for p in people] == [
        ("Спикер 1", None, "text"), ("Спикер 2", "Роман", "text")]
    c.post("/api/transcript/rename_speaker", json={"rel": "2026-12/a.md", "old": "Спикер 1", "new": "Анна"})
    assert voices.known() == ["Анна"]
    assert voices.guess([0.9, 0.2, 0.1]) == "Анна"
    assert voices.guess(IVAN) is None
    assert voices.guess(ANNA, exclude={"Анна"}) is None
    assert "Анна" in voices.prints(d)
    # исправили ошибку — голос переезжает к правильному имени
    c.post("/api/transcript/rename_speaker", json={"rel": "2026-12/a.md", "old": "Анна", "new": "Мария"})
    assert voices.known() == ["Мария"]
    assert c.get("/api/transcript/sample?rel=2026-12/a.md&who=Мария").status_code == 200
    c.post("/api/voices/forget")
    assert voices.known() == []


def test_two_similar_voices_give_no_guess(tmp_path):
    store = tmp_path / "s.json"
    store.write_text(json.dumps({"А": [[1, 0.1]], "Б": [[1, 0.12]]}), encoding="utf-8")
    assert voices.guess([1, 0.11], store) is None


def test_audio_found_by_session_or_minute_only_when_unambiguous(tmp_path):
    old = MD.replace("session: 2026-12-07_10-07-18\n", "")
    assert voices.session_dir(tmp_path, MD) is None
    (tmp_path / "2026-12-07_10-07-18").mkdir()
    assert voices.session_dir(tmp_path, old).name == "2026-12-07_10-07-18"
    (tmp_path / "2026-12-07_10-07-50").mkdir()
    assert voices.session_dir(tmp_path, old) is None
    assert voices.session_dir(tmp_path, MD) is not None
    assert voices.session_dir(tmp_path, MD.replace("2026-12-07_10-07-18", "../x")) is None


def test_sample_is_short_wav(tmp_path, monkeypatch):
    _, _, d = setup(tmp_path, monkeypatch, {})
    buf = io.BytesIO()
    assert voices.sample(d, MD, "Спикер 1", buf)
    buf.seek(0)
    with wave.open(buf) as w:
        assert 1.5 < w.getnframes() / 16000 <= 8
    assert not voices.sample(d, MD, "Никто", io.BytesIO())


def test_names_from_text_are_checked():
    turns = [Turn("Вы", "0:00", "Роман?"), Turn("Спикер 1", "0:02", "да")]
    out = guess_names(turns, lambda m: {"names": {"Спикер 1": "Роман*", "Вы": "Я", "Спикер 9": "Х"}})
    assert out == {"Спикер 1": "Роман"}
    assert guess_names(turns, lambda m: {"names": ["мусор"]}) == {}
    assert json.loads(parse_frontmatter(MD)["names"]) == {"Спикер 2": "Роман"}


def test_finished_meeting_shown_on_toolbar_and_opened(tmp_path, monkeypatch):
    _, f, d = setup(tmp_path, monkeypatch, {})
    from transcriber.state import AppState

    from .test_webapi import Cfg
    f.write_text(MD.replace("---\n", '---\ntitle: "Кабель"\n', 1), encoding="utf-8")
    cfg = Cfg(tmp_path)
    cfg.ai_enabled, cfg.groq_api_key = False, ""
    st = AppState(cfg)
    seen = []
    st.finish(f, analyze_fn=lambda s, p: seen.append(s.name) or True)
    assert seen == [d.name]
    assert st.done()["title"] == "Кабель" and st.toolbar_visible()
    st.close_done(show=True)
    assert st.done() is None and st.take_focus() == "2026-12/a.md" and st.take_focus() is None

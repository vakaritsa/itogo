import urllib.error
import zipfile
from types import SimpleNamespace
from xml.dom import minidom

import pytest

from transcriber import keys, share, winshell
from transcriber.ai.enhance import enhance_file, name_file, raw_path
from transcriber.config import Config
from transcriber.journal import list_entries, parse_frontmatter, set_title
from transcriber.stt.deepgram_client import DeepgramUnavailable
from transcriber.stt.router import transcribe_segments
from transcriber.transcribe import Segment

from .test_ai_enhance import MD, chat_like, fake_clean
from .test_webapi import client


def titled(messages):
    return {**fake_clean(messages), "title": 'Поставка "АБК": сроки\n'}


def put(tmp_path):
    f = tmp_path / "2026-07" / "2026-07-27 08-44 Zoom.md"
    f.parent.mkdir(exist_ok=True)
    f.write_text(MD + "\n**Вы** (0:30)\n\n" + "подробности поставки " * 20, encoding="utf-8")
    return f


# --- названия ---
def test_ai_title_goes_to_header_and_file_name(tmp_path):
    f = enhance_file(put(tmp_path), chat_like(titled))["path"]
    assert f.name == "2026-07-27 08-44 Zoom - Поставка АБК- сроки.md"
    assert raw_path(f).exists()
    e = list_entries(tmp_path)[0]
    assert (e["title"], e["source_app"], e["raw"]) == ("Поставка АБК: сроки", "Zoom", True)
    assert e["turns"][0][:2] == ["Вы", 0]


def test_own_title_survives_repeated_processing(tmp_path):
    f = enhance_file(put(tmp_path), chat_like(titled))["path"]
    f.write_text(set_title(f.read_text(encoding="utf-8"), "Моё название"), encoding="utf-8")
    again = enhance_file(f, chat_like(titled))["path"]
    text = again.read_text(encoding="utf-8")
    assert parse_frontmatter(text)["title"] == "Моё название" and text.count("title:") == 1


def test_old_transcript_named_without_touching_text(tmp_path):
    f = put(tmp_path)
    before = f.read_text(encoding="utf-8").split("\n---", 1)[1]
    new = name_file(f, lambda m: {"title": "Отгрузка"})
    assert "Отгрузка" in new.name
    assert new.read_text(encoding="utf-8").split("\n---", 1)[1] == before


# --- порядок распознавателей ---
def chain_cfg(**kw):
    return Config(deepgram_api_key="d" * 20, groq_api_key="g" * 20, **kw)


def down(*a, **kw):
    raise DeepgramUnavailable("лежит")


def test_deepgram_then_groq_then_local(tmp_path):
    ok = [Segment(0, 1, "да")]
    run = lambda cfg, dg: transcribe_segments(tmp_path, cfg, dg_fn=dg,  # noqa: E731
                                              groq_fn=lambda p, **k: ok, local_fn=lambda p, m: ok)[1]
    assert run(chain_cfg(), lambda p, **k: (ok, [])) == "deepgram"
    assert run(chain_cfg(), down) == "groq"
    assert run(chain_cfg(diarization_engine="pyannote"), None) == "groq"
    cfg = chain_cfg()
    cfg.groq_api_key = ""
    assert run(cfg, down) == "local"
    cfg = chain_cfg()
    cfg.always_on.privacy_mode = True
    assert run(cfg, None) == "local"


def test_no_engine_at_all_explains_what_to_do(tmp_path):
    def no_model(p, m):
        raise ImportError("faster_whisper")
    with pytest.raises(RuntimeError, match="добавьте ключ"):
        transcribe_segments(tmp_path, Config(), local_fn=no_model)


# --- ключи ---
def test_key_is_never_shown_and_bad_key_not_saved():
    cfg, saved = Config(), []
    out = keys.store(cfg, "groq_api_key", " gsk_secret_value_1234 ", lambda n, v: True, saved.append)
    assert cfg.groq_api_key == "gsk_secret_value_1234" and saved == [cfg]
    assert "secret" not in str(out) and out["keys"]["groq_api_key"]["tail"] == "1234"

    def reject(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "no", {}, None)
    with pytest.raises(keys.KeyRejected):
        keys.store(cfg, "groq_api_key", "bad", lambda n, v: keys.check(n, v, reject), saved.append)
    for bad in ("ключ", "a b", "a\r\nb"):
        with pytest.raises(keys.KeyRejected):
            keys.store(cfg, "groq_api_key", bad, lambda n, v: True, saved.append)
    assert cfg.groq_api_key == "gsk_secret_value_1234" and len(saved) == 1
    keys.store(cfg, "groq_api_key", "", lambda n, v: True, saved.append)
    assert cfg.groq_api_key == ""


def test_foreign_pages_cannot_reach_the_api(tmp_path):
    c, _ = client(tmp_path)
    assert c.get("/api/journal", headers={"origin": "https://evil.example"}).status_code == 403
    assert c.get("/api/journal", headers={"host": "evil.example"}).status_code == 403
    assert c.get("/api/journal", headers={"origin": "http://testserver"}).status_code == 200


# --- поделиться ---
def test_share_text_has_only_chosen_parts(tmp_path):
    f = enhance_file(put(tmp_path), chat_like(titled))["path"]
    text = share.as_text(f.read_text(encoding="utf-8"), ["Кратко", "Задачи"])
    assert text.startswith("Поставка АБК: сроки\nZoom, 27 июля 2026, 08:44, 5 мин\n")
    assert "• Спикер 1 — Отправить документы" in text
    assert "Решения" not in text and "Разговор" not in text


def test_share_word_file_is_valid_xml_and_copied(tmp_path, monkeypatch):
    f = put(tmp_path)
    f.write_text(f.read_text(encoding="utf-8") + " <AT&T> \x07", encoding="utf-8")
    copied = []
    monkeypatch.setattr(winshell, "copy_file", copied.append)
    c, _ = client(tmp_path)
    r = c.post("/api/transcript/share", json={"rel": f"2026-07/{f.name}", "action": "file",
                                              "parts": ["Разговор"]})
    assert r.status_code == 200, r.text
    with zipfile.ZipFile(copied[0]) as z:
        for n in z.namelist():
            minidom.parseString(z.read(n))
        assert "&lt;AT&amp;T&gt;" in z.read("word/document.xml").decode("utf-8")


def test_share_txt_file_matches_preview_and_is_copied(tmp_path, monkeypatch):
    f = put(tmp_path)
    copied = []
    monkeypatch.setattr(winshell, "copy_file", copied.append)
    c, _ = client(tmp_path)
    body = {"rel": f"2026-07/{f.name}", "parts": ["Разговор"]}
    preview = c.post("/api/transcript/share", json={**body, "action": "text"}).json()["text"]
    r = c.post("/api/transcript/share", json={**body, "action": "txt"})
    assert r.status_code == 200, r.text
    assert copied[0].suffix == ".txt" and copied[0].parent.name == "export"
    raw = copied[0].read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")                 # метка UTF-8 для старых программ
    assert raw.decode("utf-8-sig").replace("\r\n", "\n") == preview


def test_rename_meeting_from_journal(tmp_path):
    f = put(tmp_path)
    c, _ = client(tmp_path)
    r = c.post("/api/transcript/title", json={"rel": f"2026-07/{f.name}", "title": "Кабель"})
    assert r.json()["rel"] == "2026-07/2026-07-27 08-44 Zoom - Кабель.md"
    assert c.post("/api/transcript/title", json={"rel": r.json()["rel"], "title": " "}).status_code == 400


def test_recording_started_by_button_gets_call_name(tmp_path):
    from transcriber.state import AppState

    started = []
    rec = SimpleNamespace(start_manual=lambda kind, source_app: started.append((kind, source_app)) or True)
    st = AppState(SimpleNamespace(always_on=None), recorder=rec)
    st._meeting["app"] = "Zoom"
    st.start_recording("meeting")
    st.start_recording("mic")
    assert started == [("meeting", "Zoom"), ("mic", None)]


def test_task_checkbox_is_saved_to_file(tmp_path):
    f = enhance_file(put(tmp_path), chat_like(titled))["path"]
    c, _ = client(tmp_path)
    rel = f"2026-07/{f.name}"
    assert c.post("/api/transcript/task", json={"rel": rel, "index": 0, "done": True}).status_code == 200
    text = f.read_text(encoding="utf-8")
    assert "- [x] **Спикер 1**" in text and "• Спикер 1" in share.as_text(text, ["Задачи"])
    assert c.post("/api/transcript/task", json={"rel": rel, "index": 9}).status_code == 400


def test_pages_render_with_product_name(tmp_path):
    from transcriber.brand import NAME
    c, _ = client(tmp_path)
    for url in ("/", "/?glass=1", "/toolbar"):
        html = c.get(url).text
        assert NAME in html and "<rect" in html and "{%" not in html


def test_new_key_sends_waiting_recordings_to_work(tmp_path, monkeypatch):
    from datetime import datetime

    from transcriber.capture.session import Session
    s = Session.create(tmp_path / "pending", datetime(2026, 12, 7, 16, 0))
    s.update_meta(state="failed", attempts=6, error="нет ключа", retry_at="2099-01-01T00:00:00")
    monkeypatch.setattr(keys, "store", lambda cfg, n, v: {"checked": True})
    c, _ = client(tmp_path)
    c.post("/api/keys", json={"name": "groq_api_key", "value": "gsk"})
    assert s.read_meta()["state"] == "ready"

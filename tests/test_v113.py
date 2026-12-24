"""1.13: история живого перевода и диктовок, полный разговор в Word, проверка связи."""
import io
import json
import urllib.error
import zipfile
from datetime import datetime

import pytest

from transcriber import history, keys, live, share
from transcriber.config import Config


@pytest.fixture
def cfg(tmp_path):
    c = Config()
    c.always_on.output_dir = str(tmp_path)
    return c


def line(id, text, ru="", at=5):
    x = live.Line(id, at, text)
    x.ru = ru
    return x


def log(cfg):
    return history.LiveLog(history.folder(cfg) / "live", now=lambda: datetime(2026, 12, 24, 15, 30, 5))


def test_live_log_survives_torn_line_and_takes_late_translation(cfg):
    a = log(cfg)
    a.add([])
    assert history.list_live(cfg) == []               # молчание не оставляет пустых записей
    a.add([line(1, "Hello."), line(2, "Price?", "Цена?", 65)])
    a.add([line(1, "Hello.", "Здравствуйте.")])
    with open(a.path, "a", encoding="utf-8") as f:
        f.write('{"id": 3, "te')
    got = history.read_live(cfg, "2026-12-24_15-30-05")
    assert [(x["id"], x["ru"]) for x in got["lines"]] == [(1, "Здравствуйте."), (2, "Цена?")]
    assert history.list_live(cfg)[0]["date"] == "2026-12-24 15:30"
    b = log(cfg)
    b.add([line(1, "Second.")])
    assert len(history.list_live(cfg)) == 2           # та же секунда — отдельный файл


def test_deleted_history_does_not_come_back(cfg):
    a = log(cfg)
    a.add([line(1, "Hello.")])
    assert history.delete_live(cfg, a.path.stem)
    a.add([line(2, "More.")])
    assert history.list_live(cfg) == []


@pytest.mark.parametrize("id", ["../x", "2026-12-24_15-30-05/../x", "", None, "2026-12-24_15-30-05\n"])
def test_foreign_paths_are_refused(cfg, id):
    log(cfg).add([line(1, "Hello.")])
    assert history.read_live(cfg, id) is None and not history.delete_live(cfg, id)


def test_stopping_saves_unfinished_phrase_and_untranslated_lines(cfg):
    a = log(cfg)
    t = live.LiveTranslation(cfg, translate=lambda *_: {}, vad=object(), local=False, log=a)
    t._hear({"type": "Results", "is_final": True, "speech_final": True,
             "channel": {"alternatives": [{"transcript": "We need a discount.", "confidence": 1}]}})
    t._hear({"type": "Results", "is_final": True,
             "channel": {"alternatives": [{"transcript": "And one more", "confidence": 1}]}})
    t.stop()
    assert [x["text"] for x in history.read_live(cfg, a.path.stem)["lines"]] == ["We need a discount.", "And one more"]


def test_long_call_is_kept_whole(cfg):
    a = log(cfg)
    a.add([line(i, f"Line {i}") for i in range(1, live.KEEP_LINES + 200)])
    assert len(history.read_live(cfg, a.path.stem)["lines"]) == live.KEEP_LINES + 199


def test_said_keeps_the_last_ones_and_deletes(tmp_path):
    s = history.Said(tmp_path / "h" / "d.jsonl")
    ids = [s.add(f"текст\n{i}") for i in range(history.KEEP_SAID + 3)]
    assert len(s.items()) == history.KEEP_SAID and s.items()[0]["text"].endswith(str(history.KEEP_SAID + 2))
    s.inserted(ids[-1])
    s.delete(ids[-2])
    assert s.items()[0]["inserted"] and ids[-2] not in [x["id"] for x in s.items()]
    s.clear()
    assert history.Said(s.path).items() == []


def test_word_has_the_whole_talk_with_names_in_bold(cfg, tmp_path):
    a = log(cfg)
    a.add([line(1, "Price is <20>.", "Цена 20.", 65)])
    md = history.live_markdown(history.read_live(cfg, a.path.stem))
    doc = share.write_docx(md, ("Разговор",), tmp_path / "a.docx")
    xml = zipfile.ZipFile(doc).read("word/document.xml").decode()
    from xml.etree import ElementTree
    ElementTree.fromstring(xml)
    assert "Собеседник (1:05): " in xml and "Price is &lt;20&gt;. — Цена 20." in xml
    talk = xml[xml.index('>Разговор<'):]
    assert talk.count("<w:b/>") == 1


def test_reach_tells_blocked_from_open():
    def opener(req, timeout, cloud_proxy):
        assert not req.has_header("Authorization")
        if "groq" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 403, "", {}, io.BytesIO())
        raise urllib.error.HTTPError(req.full_url, 401, "", {}, io.BytesIO())
    assert [x["state"] for x in keys.reach(Config(), opener)] == ["denied", "ok"]

    def dead(*a, **k):
        raise urllib.error.URLError("timeout")
    assert {x["state"] for x in keys.reach(Config(), dead)} == {"closed"}


def test_old_settings_file_gets_live_history(tmp_path):
    from transcriber.config import load_config
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"dictation_history": False}), encoding="utf-8")
    c = load_config(p)
    assert c.live_history and not c.dictation_history   # выключенное раньше само не включается


def test_history_api(cfg, monkeypatch):
    import threading
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from transcriber import webapi
    from transcriber.dictation import Dictation
    from transcriber.state import AppState

    copied = []
    monkeypatch.setattr(webapi.winshell, "copy_file", copied.append)
    state = AppState(cfg, recorder=SimpleNamespace(status=lambda: {}))
    state.dictation = Dictation(state, threading.Event(), None, None, print)
    c = TestClient(webapi.build_app(state), base_url="http://127.0.0.1:8077")
    a = log(cfg)
    a.add([line(1, "Hello.", "Здравствуйте.")])
    url = f"/api/live/history/{a.path.stem}"
    assert c.get("/api/live/history").json()["items"][0]["preview"] == "Здравствуйте."
    assert c.get(url).json()["lines"][0]["text"] == "Hello."
    assert "Hello. — Здравствуйте." in c.post(url + "/text", json={}).json()["text"]
    assert c.post(url + "/word", json={}).status_code == 200 and copied[0].is_file()
    assert c.post(url + "/other", json={}).status_code == 404
    assert c.post(url + "/delete", json={}).json()["ok"] and c.get(url).status_code == 404
    id = state.dictation.history.add("Привет")
    assert c.get("/api/dictation/history").json()["items"][0]["text"] == "Привет"
    c.post("/api/dictation/history/delete", json={"id": id})
    assert c.get("/api/dictation/history").json()["items"] == []
    cfg.always_on.privacy_mode = True
    assert c.post("/api/cloud/check", json={}).status_code == 400


def test_original_is_on_disk_before_translation_is_ready(cfg):
    a = log(cfg)
    t = live.LiveTranslation(cfg, translate=lambda *_: {}, vad=object(), local=False, log=a)
    with t.lock:
        t._parts = ["We need a discount."]
        t._close_phrase()
    assert history.read_live(cfg, a.path.stem)["lines"][0]["text"] == "We need a discount."


def test_unreadable_history_is_not_overwritten(tmp_path, monkeypatch):
    s = history.Said(tmp_path / "d.jsonl")
    s.add("важное")
    real = open

    def busy(path, *a, **k):
        if str(path).endswith("d.jsonl"):
            raise PermissionError
        return real(path, *a, **k)
    monkeypatch.setattr("builtins.open", busy)
    assert s.add("новое") == ""
    with pytest.raises(PermissionError):
        s.delete("x")
    monkeypatch.undo()
    assert [x["text"] for x in s.items()] == ["важное"]


def test_deleting_dictation_also_forgets_it_in_memory(cfg):
    from types import SimpleNamespace

    from transcriber.dictation import Dictation
    d = Dictation(SimpleNamespace(cfg=cfg), None, None, None, print)
    job = SimpleNamespace(privacy_mode=False)
    first, second = d._log("Первая", job), d._log("Вторая", job)
    d.last = "Вторая"
    d.forget_said(first)
    assert d.last == "Вторая"
    d.forget_said(second)
    assert d.last == "" and d.history.items() == []


def test_privacy_is_fixed_before_recording_starts(cfg):
    import threading
    from types import SimpleNamespace

    from transcriber.dictation import Dictation
    cfg.always_on.privacy_mode = True

    def start():
        cfg.always_on.privacy_mode = False           # выключили, пока запись начиналась
        return True
    rec = SimpleNamespace(start_dictation=start, take_dictation=lambda: b"")
    d = Dictation(SimpleNamespace(cfg=cfg, recorder=rec), threading.Event(),
                  SimpleNamespace(foreground=lambda: None), None, print)
    d.toggle()
    assert d.job.privacy_mode
    d.cancel()

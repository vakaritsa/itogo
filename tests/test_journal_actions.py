import json
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from transcriber import settings, winshell
from transcriber.capture.session import Session
from transcriber.journal import RenameError, rename_speaker, resolve_entry, speakers
from transcriber.state import AppState
from transcriber.webapi import build_app

MD = """---
date: 2026-12-03 10:00
duration: 5m
source_app: Zoom
participants: ["[[Вы]]", "[[Спикер 1]]", "[[Спикер 2]]"]
project:
tags: [встреча]
engine: groq
---

**Вы** (0:00)

Привет.

**Спикер 1** (0:05)

Здравствуйте, это Анна. Спикер 1 тут ни при чём.

**Спикер 2** (0:09)

А я Борис.
"""


def test_speakers_in_order():
    assert speakers(MD) == ["Вы", "Спикер 1", "Спикер 2"]


def test_rename_speaker_changes_labels_and_participants_only():
    out = rename_speaker(MD, "Спикер 1", "Анна")
    assert "**Анна** (0:05)" in out
    assert '"[[Анна]]"' in out
    assert "Спикер 1 тут ни при чём" in out          # текст реплик не трогаем


def test_rename_into_existing_speaker_merges_participants():
    out = rename_speaker(MD, "Спикер 2", "Спикер 1")
    assert out.count('"[[Спикер 1]]"') == 1


@pytest.mark.parametrize("bad", ["", "  ", "А**нна", "[[x]]"])
def test_rename_rejects_bad_names(bad):
    with pytest.raises(RenameError):
        rename_speaker(MD, "Спикер 1", bad)


def test_resolve_entry_stays_inside_output(tmp_path):
    (tmp_path / "2026-12").mkdir()
    (tmp_path / "2026-12" / "a.md").write_text(MD, encoding="utf-8")
    (tmp_path / "secret.txt").write_text("x", encoding="utf-8")
    assert resolve_entry(tmp_path, "2026-12/a.md") is not None
    assert resolve_entry(tmp_path, "../x.md") is None
    assert resolve_entry(tmp_path, "secret.txt") is None


class AO:
    auto_record = False
    detect_meetings = True
    privacy_mode = False
    toolbar_mode = "auto"
    manual_silence_stop_min = 10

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

    def __init__(self, root):
        self.always_on = AO(root)


class Rec:
    auto = False
    manual_silence_stop_sec = 600

    def set_auto(self, enabled):
        self.auto = enabled

    def status(self):
        return {"state": "idle", "session": None, "elapsed": 0.0,
                "source_app": None, "started": None, "paused": False}


def test_settings_apply_live_and_save(tmp_path):
    st = AppState(Cfg(tmp_path), recorder=Rec())
    saved = []
    out = settings.apply(st, {"auto_record": True, "manual_silence_stop_min": 5,
                              "detect_meetings": False},
                         save_fn=saved.append, autostart_fn=lambda: False)
    assert st.recorder.auto is True
    assert st.recorder.manual_silence_stop_sec == 300
    assert st.detect_enabled is False
    assert saved == [st.cfg]
    assert out["auto_record"] is True and out["autostart"] is False


@pytest.mark.parametrize("bad", [{"auto_record": "да"}, {"toolbar_mode": "x"},
                                 {"manual_silence_stop_min": 0}, {"hack": 1}])
def test_settings_reject_bad_values(tmp_path, bad):
    st = AppState(Cfg(tmp_path), recorder=Rec())
    with pytest.raises(settings.SettingsError):
        settings.apply(st, bad, save_fn=lambda c: None)


def test_settings_autostart_toggle_not_saved_to_config(tmp_path):
    st = AppState(Cfg(tmp_path), recorder=Rec())
    calls, saved = [], []
    settings.apply(st, {"autostart": True}, save_fn=saved.append,
                   set_autostart_fn=calls.append, autostart_fn=lambda: True)
    assert calls == [True] and saved == []


def _failed_session(tmp_path):
    s = Session.create(tmp_path / "pending", datetime(2026, 12, 3, 9, 0), None)
    s.update_meta(state="failed", attempts=6, error="HTTP 401")
    return s


def test_retry_failed_intake(tmp_path):
    st = AppState(Cfg(tmp_path), recorder=Rec())
    s = _failed_session(tmp_path)
    assert st.retry_intake(s.dir.name) is True
    meta = s.read_meta()
    assert meta["state"] == "ready" and meta["attempts"] == 0 and meta["error"] is None


def test_delete_intake_goes_to_recycle_and_rejects_escape(tmp_path):
    st = AppState(Cfg(tmp_path), recorder=Rec())
    s = _failed_session(tmp_path)
    binned = []
    assert st.delete_intake("..", recycle_fn=binned.append) is False
    assert st.delete_intake(s.dir.name, recycle_fn=binned.append) is True
    assert binned == [s.dir]


def test_api_actions(tmp_path, monkeypatch):
    (tmp_path / "2026-12").mkdir()
    f = tmp_path / "2026-12" / "a.md"
    f.write_text(MD, encoding="utf-8")
    opened, binned = [], []
    monkeypatch.setattr(winshell, "open_path", opened.append)
    monkeypatch.setattr(winshell, "reveal", opened.append)
    monkeypatch.setattr(winshell, "to_recycle_bin", binned.append)
    monkeypatch.setattr(winshell, "autostart_enabled", lambda: False)
    st = AppState(Cfg(tmp_path), recorder=Rec())
    c = TestClient(build_app(st))

    assert c.get("/api/transcript/speakers", params={"rel": "2026-12/a.md"}).json() \
        == ["Вы", "Спикер 1", "Спикер 2"]
    assert c.post("/api/transcript/open", json={"rel": "2026-12/a.md"}).status_code == 200
    assert c.post("/api/transcript/reveal", json={"rel": "2026-12/a.md"}).status_code == 200
    assert opened == [f.resolve(), f.resolve()]
    r = c.post("/api/transcript/rename_speaker",
               json={"rel": "2026-12/a.md", "old": "Спикер 1", "new": "Анна"})
    assert r.status_code == 200
    assert "**Анна**" in f.read_text(encoding="utf-8")
    assert c.post("/api/transcript/rename_speaker",
                  json={"rel": "2026-12/a.md", "old": "Анна", "new": ""}).status_code == 400
    assert c.post("/api/transcript/open", json={"rel": "../x.md"}).status_code == 404
    assert c.post("/api/transcript/delete", json={"rel": "2026-12/a.md"}).status_code == 200
    assert binned == [f.resolve()]
    assert c.get("/api/settings").json()["toolbar_mode"] == "auto"
    assert c.post("/api/settings", json={"toolbar_mode": "nope"}).status_code == 400
    assert c.post("/api/toolbar/close").status_code == 200


def test_rename_reaches_summary_but_not_similar_numbers():
    from transcriber.journal import rename_speaker
    md = ('---\nparticipants: ["[[Спикер 1]]", "[[Спикер 10]]"]\n---\n\n## Задачи\n'
          '- [ ] **Спикер 1** — позвонить Спикер 10\n\n## Разговор\n\n'
          '**Спикер 1** (0:00)\n\nСпикер 1 сказал\n\n**Спикер 10** (0:05)\n\nда\n')
    out = rename_speaker(md, "Спикер 1", "Ольга")
    assert "- [ ] **Ольга** — позвонить Спикер 10" in out
    assert "**Ольга** (0:00)\n\nСпикер 1 сказал" in out and "**Спикер 10** (0:05)" in out

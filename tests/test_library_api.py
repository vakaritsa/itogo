import io
import wave

import numpy as np
import pytest

from tests.test_webapi import client
from transcriber import atomic, quota, series

SESSION = "2026-07-24_10-00-00"
DOC = """---
date: 2026-07-24 10:00
session: 2026-07-24_10-00-00
title: Планёрка
participants: ["[[Вы]]", "[[Анна]]"]
duration: 5m
project:
---

## Кратко
- Срок согласован

## Решения
- Начать в среду

## Задачи
- [ ] **Анна** — Подготовить расчёт
- [x] Архивировать

## Разговор
**Анна** (0:01)

Подтвердите спецификацию.
"""


def meeting(root, name="test"):
    path = root / "2026-07" / f"{name}.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text(DOC, encoding="utf-8")
    return path


def test_project_search_and_safe_checkbox(tmp_path):
    c, _ = client(tmp_path)
    path = meeting(tmp_path)
    rel = "2026-07/test.md"
    result = c.post("/api/transcript/project", json={"rel": rel, "project": " Тест\nпроект "})
    assert result.json()["project"] == "Тест проект"
    assert 'project: "Тест проект"' in path.read_text(encoding="utf-8")
    entry, = c.get("/api/journal", params={"q": "СПЕЦИФИКАЦИЮ"}).json()
    assert entry["project"] == "Тест проект" and "спецификацию" in entry["match"]
    stats = c.get("/api/overview").json()
    assert (stats["count"], stats["duration_sec"]) == (1, 300)
    first, second = stats["tasks"]
    assert entry["task_keys"][0] == first["key"]
    assert entry["task_texts"][0] == first["text"]
    assert not first["done"] and second["done"]
    assert first["project"] == "Тест проект"
    data = {"rel": rel, "index": 1, "done": True, "expected_text": first["text"]}
    assert c.post("/api/transcript/task", json=data).status_code == 409
    assert c.post("/api/transcript/task", json={**data, "key": first["key"]}).is_success
    assert c.get("/api/overview").json()["tasks"][0]["done"]
    assert c.post("/api/transcript/project", json={"rel": rel, "project": ""}).is_success
    assert not c.get("/api/journal").json()[0]["project"]


def test_clip_seeks_and_mixes_only_available_frames(tmp_path):
    c, _ = client(tmp_path)
    meeting(tmp_path)
    params = {"rel": "2026-07/test.md", "start": 1}
    url = "/api/transcript/audio"
    assert c.get(url, params=params).status_code == 404
    folder = tmp_path / "archive" / SESSION
    folder.mkdir(parents=True)
    for name in ("mic", "sys"):
        with wave.open(str(folder / f"{name}.wav"), "wb") as w:
            w.setparams((1, 2, 16000, 0, "NONE", "NONE"))
            w.writeframes(bytes(32000) + np.full(8000, 20000, dtype="<i2").tobytes())
    assert c.get("/api/journal").json()[0]["audio"]
    r = c.get(url, params=params)
    assert r.headers["cache-control"] == "no-store"
    with wave.open(io.BytesIO(r.content)) as w:
        assert w.getnframes() == 8000
        assert np.all(np.frombuffer(w.readframes(8000), dtype="<i2") == 32767)
    assert c.get(url, params={**params, "start": 2}).status_code == 404
    assert c.get(url, params={**params, "start": -1}).status_code == 422
    assert c.get(url, params={"rel": "../outside.md"}).status_code == 404


def test_compare_with_previous_in_same_project(tmp_path, monkeypatch):
    c, _ = client(tmp_path)
    monkeypatch.setattr(series, "STORE", tmp_path / "series.json")
    series._write(series.STORE, {"named": [{"name": "Планёрка", "minute": 600, "people": ["Анна"]}]})
    meeting(tmp_path)
    meeting(tmp_path, "other").write_text(
        DOC.replace("07-24", "07-23").replace("project:", "project: другой"), encoding="utf-8")
    params = {"rel": "2026-07/test.md"}
    assert c.get("/api/series/compare", params=params).json()["previous"] is None
    meeting(tmp_path, "previous").write_text(
        DOC.replace("07-24", "07-22").replace("среду", "пятницу"), encoding="utf-8")
    result = c.get("/api/series/compare", params=params).json()
    assert result["added"] == ["Начать в среду"]
    assert result["removed"] == ["Начать в пятницу"]
    assert len(result["open_tasks"]) == 1
    assert "Подготовить" in result["open_tasks"][0]


def test_overview_exposes_only_active_quota_and_recovery(tmp_path, monkeypatch):
    c, state = client(tmp_path)
    state.cfg.groq_api_key = "sample-key"
    monkeypatch.setattr(quota, "_observations", {})
    quota.observe("groq", "stt", "test", state.cfg.groq_api_key,
                  {"x-ratelimit-remaining-requests": "4", "x-ratelimit-limit-requests": "8"})
    (tmp_path / "pending" / "_recovery" / SESSION).mkdir(parents=True)
    r = c.get("/api/overview")
    assert r.json()["recovery_count"] == 1
    assert r.json()["quotas"][0]["value"] == "4 / 8"
    assert state.cfg.groq_api_key not in r.text
    state.cfg.groq_api_key = ""
    assert not c.get("/api/overview").json()["quotas"]


def test_failed_atomic_publication_keeps_original(tmp_path, monkeypatch):
    path = tmp_path / "note.md"
    path.write_text("before")
    def fail(src, dst):
        raise OSError("disk unavailable")
    monkeypatch.setattr(atomic.os, "replace", fail)
    with pytest.raises(OSError):
        atomic.write_text(path, "after")
    assert path.read_text() == "before"
    assert list(tmp_path.iterdir()) == [path]
    assert atomic.lock_for(path) is atomic.lock_for(path.parent / "_raw" / path.name)

def test_naming_a_series_does_not_overwrite_another_series(tmp_path, monkeypatch):
    from tests.test_series_and_auto import meeting as add
    from transcriber.journal import list_entries

    monkeypatch.setattr(series, "STORE", tmp_path / "series.json")
    for day in (7, 8, 9):
        add(tmp_path, day, "10:00", ["Анна"], "project: Проект1\n")
        add(tmp_path, day, "15:00", ["Борис"])
    entries = list_entries(tmp_path)
    series._write(series.STORE, {"named": [{"name": "Планёрка", "minute": 900, "people": ["Борис"]}]})
    mine = next(e for e in entries if e["project"] == "Проект1")
    assert len(series.name(mine, entries, "Утро", tmp_path)) == 3
    assert all(e["title"] != "Утро" for e in list_entries(tmp_path) if not e["project"])


def test_new_recordings_keep_seconds_in_statistics(tmp_path):
    from datetime import datetime
    from transcriber.index import stats
    from transcriber.store.obsidian import render

    doc = render([], datetime(2026, 7, 24), 3599, None, "none")
    meeting(tmp_path).write_text(doc, encoding="utf-8")
    assert stats(tmp_path)["duration_sec"] == 3599


def test_quota_panel_and_version(tmp_path, monkeypatch):
    from transcriber import __version__
    c, state = client(tmp_path)
    assert c.get("/api/settings").json()["version"] == __version__
    monkeypatch.setattr(quota, "_observations", {})
    state.cfg.groq_api_key = "private-example"
    assert c.get("/api/quotas").json()["quotas"] == []
    quota.observe("groq", "llm", "text", state.cfg.groq_api_key, {
        "X-RateLimit-Limit-Tokens": "500", "X-RateLimit-Remaining-Tokens": "125",
        "X-RateLimit-Reset-Tokens": "2m30.5s", "X-RateLimit-Remaining-Requests": "0",
        "X-RateLimit-Limit-Requests": "100", "retry-after": "5"})
    response = c.get("/api/quotas")
    assert state.cfg.groq_api_key not in response.text
    data = response.json()
    assert "groq" in data["providers"]
    tokens, requests, retry = data["quotas"]
    assert tokens["percent"] == 25 and tokens["label"] == "Токены за минуту"
    assert tokens["reset_at"] == tokens["observed_at"] + 150.5
    assert requests["percent"] == 0
    assert retry["reset_at"] == retry["observed_at"] + 5
    state.cfg.groq_api_key = "replacement"
    assert not c.get("/api/quotas").json()["quotas"]


def test_unknown_quota_cannot_produce_a_bar(tmp_path, monkeypatch):
    c, state = client(tmp_path)
    monkeypatch.setattr(quota, "_observations", {})
    state.cfg.deepgram_api_key = "test-key"
    for limit in ("0", "unknown", "5", ""):
        quota.observe("deepgram", "stt", "test", state.cfg.deepgram_api_key,
                      {"dg-ratelimit-remaining": "10", "dg-ratelimit-limit": limit})
        assert c.get("/api/quotas").json()["quotas"][0]["percent"] is None

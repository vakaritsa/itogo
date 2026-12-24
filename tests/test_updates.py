"""1.17: проверка обновлений, загрузка и установка поверх."""
import hashlib
import io
import json
import threading
import time
import urllib.error
from types import SimpleNamespace

import pytest

from tests.test_webapi import client
from transcriber import updates
from transcriber.config import Config

BODY = b"setup" * 1000


@pytest.fixture(autouse=True)
def clean_state(tmp_path, monkeypatch):
    root = tmp_path / "app"
    root.mkdir()
    for name in ("Itogo.exe", "Uninstall.exe"):
        (root / name).write_bytes(b"")
    monkeypatch.setattr(updates, "ROOT", root)
    monkeypatch.setattr(updates, "FOLDER", tmp_path / "updates")
    monkeypatch.setattr(updates, "SPARE", 0)
    monkeypatch.setattr(updates, "__version__", "1.17.0")
    monkeypatch.setattr(updates, "_found", None)
    monkeypatch.setattr(updates, "_job", {"state": "idle", "percent": 0, "error": ""})
    monkeypatch.setattr(updates._stop, "wait", lambda t=None: updates._stop.is_set())


def release(tag="v1.18.0", **changes):
    file = {"name": "ItogoSetup.exe", "size": len(BODY), "digest": "sha256:" + hashlib.sha256(BODY).hexdigest(),
            "browser_download_url": updates.FILES + tag + "/ItogoSetup.exe", **changes}
    return {"tag_name": tag, "body": "## Новое\n- Всё", "assets": [{"name": "Itogo.zip"}, file]}


class Answer(io.BytesIO):
    status = 200


def web(data, body=BODY, asked=None):
    def opener(request, timeout, cloud_proxy=""):
        if asked is not None:
            asked.append(request)
        return Answer(json.dumps(data).encode() if request.full_url == updates.API else body)
    return opener


def loaded(opener):
    updates.check(Config(), opener)
    updates.get(Config(), opener)
    for _ in range(200):
        if updates.status()["state"] != "loading":
            return updates.status()
        time.sleep(.01)
    raise AssertionError("загрузка не кончилась")


@pytest.mark.parametrize("tag, fresh", [("v1.18.0", True), ("v1.17.1", True), ("v2.0", True), ("v1.17.0", False),
                                        ("v1.9.0", False), ("v1.3", False)])
def test_only_higher_number_is_new(tag, fresh):
    assert updates.check(Config(), web(release(tag)))["newer"] is fresh


@pytest.mark.parametrize("changes", [{"digest": None}, {"digest": "md5:1"}, {"size": 0},
                                     {"browser_download_url": "https://github.com/other/itogo/releases/download/v9/ItogoSetup.exe"},
                                     {"browser_download_url": "http://github.com/vakaritsa/itogo/releases/download/v9/ItogoSetup.exe"}])
def test_strange_file_is_never_offered(changes):
    assert not updates.check(Config(), web(release(**changes)))["can_install"]
    with pytest.raises(updates.UpdateError):
        updates.get(Config(), web(release(**changes)))


@pytest.mark.parametrize("data", [[], {}, {"tag_name": "последняя"}, {"tag_name": "v1.18.0-beta"}])
def test_strange_answer_is_a_clear_error(data):
    with pytest.raises(updates.UpdateError):
        updates.check(Config(), web(data))


def test_request_says_nothing_about_the_person():
    asked = []
    updates.check(Config(groq_api_key="secret-key"), web(release(), asked=asked))
    assert asked[0].headers == {"User-agent": "Itogo", "Accept": "application/vnd.github+json"} and asked[0].data is None


def test_download_checks_the_file():
    assert loaded(web(release()))["state"] == "ready"
    assert (updates.FOLDER / "ItogoSetup-1.18.0.exe").read_bytes() == BODY


def test_changed_file_is_thrown_away():
    s = loaded(web(release(), body=BODY[:-1] + b"!"))
    assert s["state"] == "idle" and "не совпал" in s["error"] and not list(updates.FOLDER.iterdir())


def test_break_in_the_middle_goes_on_from_the_same_place():
    calls = []

    def opener(request, timeout, cloud_proxy=""):
        if request.full_url == updates.API:
            return Answer(json.dumps(release()).encode())
        calls.append(request.headers.get("Range"))
        if len(calls) == 2:
            raise urllib.error.URLError("обрыв")
        r = Answer(BODY[:2000] if len(calls) == 1 else BODY[2000:])
        r.status = 200 if len(calls) == 1 else 206
        return r
    assert loaded(opener)["state"] == "ready" and calls == [None, "bytes=2000-", "bytes=2000-"]


def test_copy_from_archive_is_updated_by_hand():
    (updates.ROOT / "Uninstall.exe").unlink()
    s = updates.check(Config(), web(release()))
    assert s["newer"] and not s["can_install"]


def state(**changes):
    done = threading.Event()
    base = dict(on_quit=done.set, live=None, _recording=lambda: False, _recorder_status=lambda: {"state": "idle"},
                dictation=SimpleNamespace(status=lambda: {"phase": "idle"}), _intake=lambda: [],
                _ai_status=lambda: {"working": []})
    return SimpleNamespace(**{**base, **changes}), done


@pytest.mark.parametrize("changes", [
    {"_recorder_status": lambda: {"state": "recording"}}, {"_recorder_status": lambda: {"state": "paused"}},
    {"live": SimpleNamespace(stopped=threading.Event())},
    {"dictation": SimpleNamespace(status=lambda: {"phase": "recording"})},
    {"_intake": lambda: [{"state": "processing"}]}, {"_ai_status": lambda: {"working": ["a.md"]}}])
def test_work_is_never_interrupted(changes):
    loaded(web(release()))
    s, done = state(**changes)
    with pytest.raises(updates.UpdateError):
        updates.install(s, run=lambda *a, **k: pytest.fail("установщик запущен"))
    assert not done.wait(.9)


def test_install_starts_setup_and_quits():
    loaded(web(release()))
    s, done = state(_intake=lambda: [{"state": "waiting"}])      # ждёт связи — обновлению не мешает
    ran = []
    updates.install(s, run=lambda args, **k: ran.append(args))
    assert done.wait(2)
    assert ran == [[str(updates.FOLDER / "ItogoSetup-1.18.0.exe"), "/UPDATE", f"/D={updates.ROOT}"]]


def test_file_changed_after_download_is_not_run():
    loaded(web(release()))
    (updates.FOLDER / "ItogoSetup-1.18.0.exe").write_bytes(b"x" * len(BODY))
    s, _ = state()
    with pytest.raises(updates.UpdateError):
        updates.install(s, run=lambda *a, **k: pytest.fail("установщик запущен"))
    assert updates.status()["state"] == "idle"


@pytest.mark.parametrize("off", ["setting", "private"])
def test_watch_keeps_silent(monkeypatch, off):
    cfg = Config(check_updates=off != "setting")
    cfg.always_on.privacy_mode = off == "private"
    monkeypatch.setattr(updates, "check", lambda c: pytest.fail("пошли в сеть"))
    steps = iter([False, False, True])
    updates.watch(SimpleNamespace(cfg=cfg), SimpleNamespace(wait=lambda t: next(steps)))


def test_api(tmp_path, monkeypatch):
    c, st = client(tmp_path)
    assert c.get("/api/update").json()["current"] == "1.17.0"
    assert c.post("/api/update/install", json={}).status_code == 409
    assert c.post("/api/update/other", json={}).status_code == 404
    assert st.snapshot(full=False)["update"] == ""
    updates.check(Config(), web(release()))
    assert st.snapshot(full=False)["update"] == "1.18.0"


def test_call_started_in_the_last_second_stops_the_update():
    loaded(web(release()))
    answers = iter([{"state": "idle"}, {"state": "recording"}])
    s, done = state(_recorder_status=lambda: next(answers))
    updates.install(s, run=lambda *a, **k: pytest.fail("установщик запущен"))
    assert not done.wait(1.2)
    assert updates.status()["state"] == "ready" and "запись" in updates.status()["error"]


def test_second_press_does_not_start_second_setup():
    loaded(web(release()))
    s, done = state()
    ran = []
    updates.install(s, run=lambda *a, **k: ran.append(1))
    with pytest.raises(updates.UpdateError):
        updates.install(s, run=lambda *a, **k: ran.append(1))
    assert done.wait(2) and ran == [1]


def test_private_mode_blocks_buttons_too():
    updates.check(Config(), web(release()))
    cfg = Config()
    cfg.always_on.privacy_mode = True
    for step in (updates.check, updates.get):
        with pytest.raises(updates.UpdateError):
            step(cfg, lambda *a, **k: pytest.fail("пошли в сеть"))

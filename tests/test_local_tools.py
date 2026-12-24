import hashlib
import io
import sys
import time
import urllib.error
import urllib.request
from types import ModuleType, SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from transcriber import cloud, keys, local_tools as lt, offline_mt, selfcheck, transcribe
from transcriber.config import Config
from transcriber.state import AppState
from transcriber.stt.groq_client import GroqUnavailable
from transcriber.stt.router import transcribe_segments
from transcriber.webapi import build_app

DATA = {"config.json": b"{}", "tokenizer.json": b"tok", "model.bin": b"m" * 700_000}


@pytest.fixture
def place(tmp_path, monkeypatch):
    """Маленькие «модели» в папке с русским именем и пустой общий кэш."""
    files = {n: (len(b), hashlib.sha256(b).hexdigest()) for n, b in DATA.items()}
    monkeypatch.setattr(lt, "WHISPER", {n: w._replace(files=files) for n, w in lt.WHISPER.items()})
    monkeypatch.setattr(offline_mt, "FOLDER", tmp_path / "Иван" / "models" / "en_ru")
    monkeypatch.setattr(lt, "_job", {"id": "", "state": "idle", "percent": 0, "error": ""})
    monkeypatch.setattr(transcribe, "_MODEL_CACHE", {})
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    monkeypatch.setattr(lt._stop, "wait", lambda sec=None: lt._stop.is_set())       # без пауз между попытками
    return tmp_path


class Reply(io.BytesIO):
    def __init__(self, data, status=200):
        super().__init__(data)
        self.status = status


def server(asked, change=lambda name, data: data):
    def opener(request, *, timeout, cloud_proxy):
        name = request.full_url.rsplit("/", 1)[1]
        asked.append((request.full_url, request.get_header("Range")))
        start = int((request.get_header("Range") or "bytes=0-")[6:-1])
        return Reply(change(name, DATA[name])[start:], 206 if start else 200)
    return opener


def wait_job():
    end = time.monotonic() + 15
    while lt._job["state"] == "loading" and time.monotonic() < end:
        time.sleep(.01)
    return lt._job


def put(name):
    lt.folder(name).mkdir(parents=True)
    for f, b in DATA.items():
        (lt.folder(name) / f).write_bytes(b)


def test_download_from_pinned_address(place):
    asked = []
    lt.get("small", Config(), server(asked))
    assert wait_job() == {"id": "small", "state": "idle", "percent": 100, "error": ""}
    assert lt.installed("small") and lt.whisper("large-v3") == lt.folder("small")
    tool = lt.WHISPER["small"]
    assert all(url.startswith(f"https://huggingface.co/{tool.repo}/resolve/{tool.revision}/") for url, _ in asked)
    lt.get("small", Config(), server(asked))
    assert len(asked) == len(DATA)                                  # второй раз не качаем
    assert [p.name for p in lt.folder("small").parent.iterdir()] == ["whisper-small"]


def test_break_continues_from_the_same_place(place):
    asked, cut = [], iter([300_000, 500_000])

    def opener(request, *, timeout, cloud_proxy):
        reply = server(asked)(request, timeout=timeout, cloud_proxy=cloud_proxy)
        stop = next(cut, None) if request.full_url.endswith("model.bin") else None
        return reply if stop is None else Reply(reply.read()[:stop - int((request.get_header("Range") or "bytes=0-")[6:-1])], reply.status)
    lt.get("small", Config(), opener)
    assert wait_job()["error"] == "" and lt.installed("small")
    assert [r for u, r in asked if u.endswith("model.bin")] == [None, "bytes=300000-", "bytes=500000-"]


def test_server_that_ignores_range_starts_over(place):
    first = [True]

    def opener(request, *, timeout, cloud_proxy):
        name = request.full_url.rsplit("/", 1)[1]
        if name == "model.bin" and first.pop() if first else False:
            return Reply(DATA[name][:1000])
        return Reply(DATA[name])
    lt.get("small", Config(), opener)
    assert wait_job()["error"] == "" and lt.installed("small")


@pytest.mark.parametrize("change, says", [
    (lambda n, d: d.replace(b"m", b"x"), "подменён"), (lambda n, d: d + b"!", "подменён")])
def test_wrong_file_is_not_installed(place, change, says):
    lt.get("small", Config(), server([], change))
    assert says in wait_job()["error"] and not lt.installed("small")
    assert not [p for p in lt.folder("small").parent.rglob("*") if p.is_file()]


def test_no_connection_stops_after_a_few_tries(place):
    asked = []

    def down(request, **kw):
        asked.append(1)
        raise urllib.error.URLError("getaddrinfo failed")
    lt.get("small", Config(), down)
    assert "Нет связи" in wait_job()["error"] and len(asked) == lt.TRIES


def test_cancel_and_one_download_at_a_time(place):
    def opener(request, *, timeout, cloud_proxy):
        class Slow(Reply):
            def read(self, n=-1):
                time.sleep(.01)
                return super().read(1)
        return Slow(DATA["model.bin"])
    lt.get("small", Config(), opener)
    with pytest.raises(lt.ToolError, match="другая"):
        lt.get("large-v3", Config(), opener)
    lt.cancel()
    assert wait_job()["state"] == "idle" and lt._job["error"] == "" and not lt.installed("small")


def test_model_from_common_cache_is_connected_without_network(place):
    tool = lt.WHISPER["large-v3"]
    snap = place / "hub" / "models--Systran--faster-whisper-large-v3" / "snapshots" / tool.revision
    snap.mkdir(parents=True)
    for f, b in DATA.items():
        (snap / f).write_bytes(b)
    row = {t["id"]: t for t in lt.status(Config())["tools"]}["large-v3"]
    assert row["found"] and not row["installed"]                     # сама не включается
    lt.get("large-v3", Config(), lambda *a, **k: pytest.fail("network"))
    assert wait_job()["error"] == "" and lt.installed("large-v3")
    lt.remove("large-v3", Config())
    assert not lt.installed("large-v3") and (snap / "model.bin").read_bytes() == DATA["model.bin"]


def test_not_enough_space_is_said_before_download(place, monkeypatch):
    monkeypatch.setattr(lt.shutil, "disk_usage", lambda p: SimpleNamespace(free=10 ** 6))
    with pytest.raises(lt.ToolError, match="Освободите место"):
        lt.get("small", Config(), lambda *a, **k: pytest.fail("network"))


def test_last_model_stays_in_private_mode_and_busy_model_stays(place, monkeypatch):
    put("small")
    cfg = Config()
    cfg.always_on.privacy_mode = True
    with pytest.raises(lt.ToolError, match="выключите режим"):
        lt.remove("small", cfg)
    cfg.always_on.privacy_mode = False
    monkeypatch.setattr(transcribe, "_busy", 1)
    with pytest.raises(lt.ToolError, match="распознаёт"):
        lt.remove("small", cfg)
    assert lt.installed("small")


def test_recognition_opens_the_downloaded_model_only(place, monkeypatch):
    opened, package = [], ModuleType("faster_whisper")
    package.WhisperModel = lambda path, **kw: opened.append((path, kw["local_files_only"])) or object()
    monkeypatch.setitem(sys.modules, "faster_whisper", package)
    monkeypatch.setattr(transcribe, "find_spec", lambda name: None)       # установленная программа, без pyannote
    with pytest.raises(transcribe.ModelMissing):
        transcribe._get_model(Config(model_size="small"))
    put("small")
    transcribe._get_model(Config(model_size="large-v3"))
    assert opened == [(str(lt.folder("small")), True)]
    assert transcribe.release() and not transcribe._MODEL_CACHE


def test_without_model_recording_waits_for_network(tmp_path):
    def missing(p, m):
        raise transcribe.ModelMissing("нет")

    def groq(path, **kw):
        raise GroqUnavailable("нет сети")
    cfg = Config(groq_api_key="k", diarization_engine="pyannote")
    with pytest.raises(GroqUnavailable):
        transcribe_segments(tmp_path / "a.ogg", cfg, groq_fn=groq, local_fn=missing)
    cfg.always_on.privacy_mode = True
    with pytest.raises(RuntimeError, match="скачайте распознавание"):
        transcribe_segments(tmp_path / "a.ogg", cfg, groq_fn=groq, local_fn=missing)


def test_download_redirects_only_to_https():
    go, req = cloud._HttpsRedirect().redirect_request, urllib.request.Request("https://huggingface.co/x", headers={"Range": "bytes=5-"})
    new = go(req, io.BytesIO(), 302, "", {}, "https://cdn.example/x")
    assert new.full_url == "https://cdn.example/x" and new.get_header("Range") == "bytes=5-"
    with pytest.raises(urllib.error.URLError):
        go(req, io.BytesIO(), 302, "", {}, "http://cdn.example/x")


def app(tmp_path, cfg):
    cfg.always_on.output_dir = str(tmp_path)
    state = AppState(cfg, recorder=SimpleNamespace(device_error=None, source=SimpleNamespace(mic_dev=None)))
    return TestClient(build_app(state)), state


def test_api(place, monkeypatch):
    c, state = app(place, Config())
    ids = [t["id"] for t in c.get("/api/tools").json()["tools"]]
    assert ids == ["mt", "small", "large-v3-turbo", "large-v3", "voice"]
    assert c.post("/api/tools/get", json={"id": "../x"}).status_code == 409
    assert c.post("/api/tools/nope", json={}).status_code == 404
    put("small")
    got = c.get("/api/tools").json()
    assert got["active"] == "small" and got["tools"][1]["installed"]
    state.live = SimpleNamespace(stopped=SimpleNamespace(is_set=lambda: False))
    assert c.post("/api/tools/remove", json={"id": "mt"}).status_code == 409
    assert c.post("/api/tools/remove", json={"id": "small"}).json()["active"] == ""


def test_selfcheck_tries_models_and_says_what_to_do(place, monkeypatch):
    cfg = Config(groq_api_key="good", deepgram_api_key="bad")

    def check(field, value, cfg=None):
        if value == "bad":
            raise keys.KeyRejected("Сервис отклонил ключ (401).")
        return True
    monkeypatch.setattr(keys, "check", check)
    monkeypatch.setattr(offline_mt, "installed", lambda folder=None: True)
    monkeypatch.setattr(offline_mt, "translate", lambda texts: 1 / 0)       # файл на месте, а не открывается
    monkeypatch.setattr(lt, "memory", lambda: (16.0, 0.5))
    put("small")
    c, _ = app(place, cfg)
    rows = {r["name"]: r for r in c.post("/api/selfcheck").json()["rows"]}
    assert rows["Звук"]["state"] == "warn" and "Микрофон" in rows["Звук"]["text"]
    assert rows["Groq"]["state"] == "ok" and rows["Deepgram"]["state"] == "bad" and rows["Deepgram"]["tab"] == "cloud"
    assert rows["Перевод на этом компьютере"]["state"] == "bad"
    speech = rows["Распознавание на этом компьютере"]
    assert speech["state"] == "warn" and "0,5 ГБ" in speech["text"]


def test_selfcheck_sends_nothing_in_private_mode(place, monkeypatch):
    cfg = Config(groq_api_key="k", deepgram_api_key="k")
    cfg.always_on.privacy_mode = True
    monkeypatch.setattr(keys, "check", lambda *a, **k: pytest.fail("network"))
    c, _ = app(place, cfg)
    rows = {r["name"]: r["state"] for r in c.post("/api/selfcheck").json()["rows"]}
    assert rows["Groq"] == rows["Deepgram"] == "off" and rows["Распознавание на этом компьютере"] == "bad"


def test_voice_features_match_kaldi():
    kaldi = pytest.importorskip("torchaudio.compliance.kaldi")
    import numpy as np
    import torch

    from transcriber import voice_print

    pcm = (np.random.default_rng(3).normal(0, 2000, 24000)).astype(np.int16)
    want = kaldi.fbank(torch.from_numpy(pcm.astype(np.float32))[None], num_mel_bins=80, frame_length=25, frame_shift=10,
                       dither=0.0, window_type="hamming", use_energy=False, sample_frequency=16000)
    assert np.abs(voice_print.features(pcm) - (want - want.mean(0)).numpy()).max() < 0.01


def test_voice_model_is_used_instead_of_pyannote(place, monkeypatch):
    from transcriber import settings, voices

    monkeypatch.setattr(settings, "local_models", lambda: False)
    file = next(iter(lt.VOICE.files))
    monkeypatch.setattr(lt, "VOICE", lt.VOICE._replace(files={file: (4, hashlib.sha256(b"onnx").hexdigest())}))
    assert not lt.can_voice()
    done = []
    lt.get("voice", Config(), lambda *a, **k: Reply(b"onnx"), ready=lambda: done.append(1))
    assert wait_job()["error"] == "" and lt.can_voice()
    end = time.monotonic() + 5
    while not done and time.monotonic() < end:
        time.sleep(.01)
    assert done == [1] and voices.voice_checkpoint(Config()) == lt.folder("voice") / file


def test_past_meetings_are_named_after_voice_model_arrives(tmp_path, monkeypatch):
    from datetime import datetime, timedelta

    from transcriber import voices
    cfg = Config()
    cfg.always_on.output_dir = str(tmp_path)
    state, seen = AppState(cfg), []
    for days, who in ((2, "Спикер 1"), (3, "Анна"), (90, "Спикер 1")):
        at = datetime.now() - timedelta(days=days)
        md = tmp_path / f"{at:%Y-%m}" / f"{days}.md"
        md.parent.mkdir(exist_ok=True)
        md.write_text(f"---\ndate: {at:%Y-%m-%d %H:%M}\nduration: 5m\nsession: {at:%Y-%m-%d_%H-%M-%S}\n---\n\n**{who}** (0:05)\n\nДа.\n", encoding="utf-8")
    monkeypatch.setattr(voices, "session_dir", lambda archive, md: tmp_path)
    monkeypatch.setattr(voices, "prints", lambda session: {})
    monkeypatch.setattr(state, "name_voices", lambda path, fn: seen.append(path.name) or {"Спикер 1": "Анна"})
    learned = []
    monkeypatch.setattr(voices, "learn", lambda session, names: learned.append(names))
    assert state.catch_up_voices() == 2 and seen == ["3.md", "2.md"]           # с ранних к новым, старше месяца не трогаем
    assert learned == [["Анна"], ["Спикер 1"]]


def test_learns_only_new_and_unlike_voices(tmp_path):
    import json

    from transcriber import voices
    store = tmp_path / "store.json"
    store.write_text(json.dumps({"Анна": [[1, 0, 0]]}), encoding="utf-8")
    (tmp_path / voices.PRINTS).write_text(json.dumps(
        {"Вероника": [0, 1, 0], "Аннета": [.9, .1, 0], "Анна": [0, 0, 1], "Спикер 4": [0, 0, 1], "Спикер 1 · часть 2": [0, -1, 0]}), encoding="utf-8")
    assert voices.learn(tmp_path, ["Вы", "Вероника", "Аннета", "Анна", "Спикер 4", "Спикер 1 · часть 2"], store) == ["Вероника"]
    assert json.loads(store.read_text(encoding="utf-8")) == {"Анна": [[1, 0, 0]], "Вероника": [[0, 1, 0]]}

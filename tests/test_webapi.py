from pathlib import Path

from fastapi.testclient import TestClient

from transcriber.webapi import build_app


class AlwaysOnStub:
    def __init__(self, root: Path):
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
    def __init__(self, root):
        self.always_on = AlwaysOnStub(root)
        self.model_size = "large-v3"
        self.language = "ru"
        self.dictation_history = True


class FakeRecorder:
    def __init__(self):
        self.paused = False
        self.ended = False

    def status(self):
        return {"state": "paused" if self.paused else "idle", "session": None,
                "elapsed": 0.0, "source_app": None, "started": None,
                "paused": self.paused}

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    def end_current_segment(self):
        self.ended = True


def client(tmp_path, recorder=None):
    from transcriber.state import AppState
    state = AppState(Cfg(tmp_path), recorder=recorder or FakeRecorder())
    return TestClient(build_app(state)), state


def test_index_serves_panel(tmp_path):
    c, _ = client(tmp_path)
    r = c.get("/")
    assert r.status_code == 200
    assert "Itogo" in r.text


def test_api_state_returns_snapshot(tmp_path):
    c, _ = client(tmp_path)
    r = c.get("/api/state")
    assert r.status_code == 200
    body = r.json()
    assert "recorder" in body and "intake" in body and "filed" in body


def test_api_journal_lists_entries(tmp_path):
    (tmp_path / "2026-07").mkdir()
    (tmp_path / "2026-07" / "rec.md").write_text(
        "---\ndate: 2026-07-24 10:00\nduration: 5m\nsource_app: Zoom\n"
        'participants: ["[[Вы]]"]\n---\n\ntext\n', encoding="utf-8")
    c, _ = client(tmp_path)
    r = c.get("/api/journal")
    assert r.status_code == 200
    assert r.json()[0]["duration"] == "5m"


def test_api_read_transcript(tmp_path):
    (tmp_path / "2026-07").mkdir()
    (tmp_path / "2026-07" / "rec.md").write_text(
        "---\ndate: 2026-07-24 10:00\n---\n\nПривет мир\n", encoding="utf-8")
    c, _ = client(tmp_path)
    r = c.get("/api/transcript", params={"rel": "2026-07/rec.md"})
    assert r.status_code == 200
    assert "Привет мир" in r.text


def test_api_read_transcript_rejects_escape(tmp_path):
    c, _ = client(tmp_path)
    r = c.get("/api/transcript", params={"rel": "../secret.md"})
    assert r.status_code == 404


def test_pause_and_resume(tmp_path):
    rec = FakeRecorder()
    c, _ = client(tmp_path, recorder=rec)
    assert c.post("/api/pause").status_code == 200
    assert rec.paused is True
    assert c.post("/api/resume").status_code == 200
    assert rec.paused is False


def test_stop_ends_current_segment(tmp_path):
    rec = FakeRecorder()
    c, _ = client(tmp_path, recorder=rec)
    assert c.post("/api/stop").status_code == 200
    assert rec.ended is True


class ManualRecorder(FakeRecorder):
    def __init__(self):
        super().__init__()
        self.started = []
        self.stopped = 0

    def start_manual(self, kind, source_app=None):
        self.started.append((kind, source_app))
        return True

    def stop_manual(self):
        self.stopped += 1


def test_toolbar_page_served(tmp_path):
    c, _ = client(tmp_path)
    r = c.get("/toolbar")
    assert r.status_code == 200
    assert "Встреча" in r.text and "Микрофон" in r.text


def test_record_start_and_stop(tmp_path):
    rec = ManualRecorder()
    c, _ = client(tmp_path, recorder=rec)
    assert c.post("/api/record/start", json={"kind": "mic"}).json() == {"ok": True}
    assert rec.started == [("mic", None)]
    c.post("/api/record/stop")
    assert rec.stopped == 1


def test_record_start_rejects_unknown_kind(tmp_path):
    c, _ = client(tmp_path, recorder=ManualRecorder())
    assert c.post("/api/record/start", json={"kind": "video"}).status_code == 400


def test_prompt_dismiss_and_open_journal(tmp_path):
    c, state = client(tmp_path, recorder=ManualRecorder())
    opened = []
    state.on_open_journal = lambda: opened.append(1)
    assert c.post("/api/prompt/dismiss").status_code == 200
    assert c.post("/api/open_journal").status_code == 200
    assert opened == [1]
    assert c.post("/api/prompt/accept").status_code == 200


def test_show_toolbar_calls_hook(tmp_path):
    c, state = client(tmp_path)
    shown = []
    state.on_show_toolbar = lambda: shown.append(1)
    assert c.post("/api/show_toolbar").status_code == 200
    assert shown == [1]


def test_import_puts_file_in_queue(tmp_path, monkeypatch):
    import transcriber.importer as importer

    def fake_convert(src, dst):
        import wave
        with wave.open(str(dst), "wb") as w:
            w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            w.writeframes(b"\0\0" * 16000)
        return dst

    monkeypatch.setattr(importer, "to_wav16k", fake_convert)
    c, _ = client(tmp_path)
    r = c.post("/api/import", files={"file": ("звонок.m4a", b"data", "audio/mp4")})
    assert r.status_code == 200, r.text
    meta = (tmp_path / "pending" / r.json()["session"] / "meta.json").read_text(
        encoding="utf-8")
    assert "звонок" in meta

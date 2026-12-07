from datetime import datetime
from pathlib import Path

from transcriber.capture.session import Session
from transcriber.state import AppState


class AlwaysOnStub:
    def __init__(self, root: Path):
        self.output_dir = str(root)

    @property
    def root(self):
        return Path(self.output_dir)

    @property
    def pending_dir(self):
        return self.root / "pending"


class Cfg:
    def __init__(self, root):
        self.always_on = AlwaysOnStub(root)


class FakeRecorder:
    def __init__(self, status):
        self._status = status
        self.paused = False
        self.ended = False

    def status(self):
        return self._status

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    def end_current_segment(self):
        self.ended = True


def test_snapshot_reports_recorder_state(tmp_path):
    rec = FakeRecorder({"state": "recording", "session": "s1", "elapsed": 12.0,
                        "source_app": "Zoom", "started": "2026-07-24T14:32:00",
                        "paused": False})
    state = AppState(Cfg(tmp_path), recorder=rec)
    snap = state.snapshot()
    assert snap["recorder"]["state"] == "recording"
    assert snap["recorder"]["source_app"] == "Zoom"
    assert snap["output_dir"] == str(tmp_path)


def test_snapshot_intake_lists_ready_and_failed(tmp_path):
    pending = tmp_path / "pending"
    ready = Session.create(pending, datetime(2026, 7, 24, 10, 0), "Meet")
    ready.finish(duration_sec=100)
    failed = Session.create(pending, datetime(2026, 7, 24, 11, 0), "Telegram")
    failed.update_meta(state="failed", attempts=2, error="нет связи")
    state = AppState(Cfg(tmp_path), recorder=None)
    intake = state.snapshot()["intake"]
    by_state = {i["state"]: i for i in intake}
    # попытки ещё есть — повтор будет сам, это ожидание, а не сбой
    assert "ready" in by_state and "waiting" in by_state
    assert by_state["waiting"]["error"] == "нет связи"
    assert by_state["waiting"]["source_app"] == "Telegram"


def test_snapshot_marks_exhausted_session_as_failed(tmp_path):
    pending = tmp_path / "pending"
    s = Session.create(pending, datetime(2026, 7, 24, 11, 0), "Telegram")
    s.update_meta(state="failed", attempts=6, error="HTTP 401")
    intake = AppState(Cfg(tmp_path), recorder=None).snapshot()["intake"]
    assert intake[0]["state"] == "failed"


def test_snapshot_marks_processing_session(tmp_path):
    pending = tmp_path / "pending"
    s = Session.create(pending, datetime(2026, 7, 24, 10, 0))
    s.finish(duration_sec=100)
    state = AppState(Cfg(tmp_path), recorder=None)
    state.set_processing(s.dir.name)
    intake = state.snapshot()["intake"]
    assert intake[0]["state"] == "processing"


def test_snapshot_journal_lists_filed(tmp_path):
    (tmp_path / "2026-07").mkdir()
    (tmp_path / "2026-07" / "rec.md").write_text(
        "---\ndate: 2026-07-24 10:00\nduration: 5m\nsource_app: Zoom\n"
        'participants: ["[[Вы]]"]\n---\n\ntext\n', encoding="utf-8")
    state = AppState(Cfg(tmp_path), recorder=None)
    filed = state.snapshot()["filed"]
    assert len(filed) == 1
    assert filed[0]["duration"] == "5m"


def test_controls_delegate_to_recorder(tmp_path):
    rec = FakeRecorder({"state": "recording"})
    state = AppState(Cfg(tmp_path), recorder=rec)
    state.pause()
    assert rec.paused is True
    state.resume()
    assert rec.paused is False
    state.end_current()
    assert rec.ended is True


def test_controls_without_recorder_do_not_crash(tmp_path):
    state = AppState(Cfg(tmp_path), recorder=None)
    state.pause()          # не должно падать
    state.end_current()

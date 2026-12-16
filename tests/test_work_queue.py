from datetime import datetime
from threading import Event, Thread

import pytest

from tests.test_worker import Cfg, _session, _wav
from transcriber import worker
from transcriber.capture.session import Session
from transcriber.store.obsidian import render, target_path
from transcriber.transcribe import Segment
from transcriber.work_queue import COMPLETION, RESULT


def _process(session, cfg, calls, *, diarized_fn=None, encode=None):
    def recognize(path, cfg):
        calls.append(path.name)
        return [Segment(0, 1, "Распознанная реплика")], "groq"

    return worker.process_session(
        session, cfg, stt_fn=recognize, voiced_fn=lambda path: 30,
        to_opus_fn=encode or (lambda src, dst: dst), diarized_fn=diarized_fn,
    )


def test_archive_creation_failure_does_not_repeat_recognition(tmp_path, monkeypatch):
    cfg = Cfg(tmp_path)
    cfg.always_on.audio_retention_days = 3650
    session = _session(tmp_path)
    archive = cfg.always_on.archive_dir
    archive.touch()
    monkeypatch.setattr(worker.time, "sleep", lambda seconds: None)
    calls = []

    md = _process(session, cfg, calls)

    assert md.is_file()
    assert session.read_meta()["state"] == "done"
    assert worker.sessions_to_work(cfg.always_on.pending_dir) == []
    assert session.mic_wav.is_file()
    archive.unlink()
    seen = []
    monkeypatch.setattr(worker, "_enhance_quietly", lambda path, cfg: seen.append(path))
    assert worker.run_once(cfg) == 0
    assert calls == ["mic.ogg", "sys.ogg"]
    assert seen == [md]
    assert list(md.parent.glob("*.md")) == [md]
    assert (archive / session.dir.name / "mic.wav").is_file()


def test_publication_retries_from_recognized_checkpoint(tmp_path, monkeypatch):
    cfg = Cfg(tmp_path)
    session = _session(tmp_path)
    calls = []

    with monkeypatch.context() as patches:
        def blocked(path, text):
            raise PermissionError("Markdown занят")

        patches.setattr(worker, "write_text", blocked)
        assert _process(session, cfg, calls) is None
        assert (session.dir / RESULT).is_file()
        assert session.read_meta()["state"] == "failed"

    md = _process(session, cfg, calls)
    assert "Распознанная реплика" in md.read_text(encoding="utf-8")
    assert calls == ["mic.ogg", "sys.ogg"]


def test_retry_reuses_completed_track_when_second_track_fails(tmp_path):
    cfg = Cfg(tmp_path)
    session = _session(tmp_path)
    calls = []

    def recognize(path, cfg):
        calls.append(path.name)
        if calls == ["mic.ogg", "sys.ogg"]:
            raise RuntimeError("нет связи")
        return [Segment(0, 1, "Распознано")], "groq"

    def process():
        return worker.process_session(
            session, cfg, stt_fn=recognize, voiced_fn=lambda path: 30,
            to_opus_fn=lambda src, dst: dst,
        )

    assert process() is None
    assert process().is_file()
    assert calls == ["mic.ogg", "sys.ogg", "sys.ogg"]


def test_restart_after_markdown_write_keeps_existing_note(tmp_path, monkeypatch):
    cfg = Cfg(tmp_path)
    session = _session(tmp_path)
    calls = []

    with monkeypatch.context() as patches:
        def interrupted(*args):
            raise KeyboardInterrupt

        patches.setattr(worker, "record_completion", interrupted)
        with pytest.raises(KeyboardInterrupt):
            _process(session, cfg, calls)
        old_path, = tmp_path.glob("2026-07/*.md")

    renamed = old_path.rename(old_path.with_name("Моё название.md"))
    renamed.write_text(renamed.read_text(encoding="utf-8") + "\nМоя заметка\n", encoding="utf-8")
    assert _process(session, cfg, calls) == renamed
    assert "Моя заметка" in renamed.read_text(encoding="utf-8")
    assert list(renamed.parent.glob("*.md")) == [renamed]
    assert calls == ["mic.ogg", "sys.ogg"]


def test_legacy_failed_archive_reuses_published_note(tmp_path):
    cfg = Cfg(tmp_path)
    session = _session(tmp_path)
    meta = session.read_meta()
    meta.pop("queue_id")
    meta.update(state="failed", attempts=1)
    session.write_meta(meta)
    started = datetime.fromisoformat(meta["started"])
    md = target_path(tmp_path, started, "Zoom")
    text = render([], started, 10, "Zoom", "groq", session.dir.name) + "\nМоя заметка\n"
    md.write_text(text, encoding="utf-8")

    calls = []
    assert _process(session, cfg, calls) == md
    assert calls == []
    assert md.read_text(encoding="utf-8") == text
    assert list(md.parent.glob("*.md")) == [md]


def test_completion_is_retried_after_callback_renames_note(tmp_path):
    cfg = Cfg(tmp_path)
    cfg.always_on.audio_retention_days = 0
    session = _session(tmp_path)
    md = worker.process_session(session, cfg, voiced_fn=lambda path: 0)
    new = md.with_name("Моё название.md")

    def interrupted(path):
        path.rename(new)
        raise RuntimeError("процесс завершился после переименования")

    worker.finish_completed(cfg, interrupted)
    seen = []
    worker.finish_completed(cfg, seen.append)
    worker.finish_completed(cfg, seen.append)
    assert not session.dir.exists()
    assert seen == [new]


def test_reused_folder_name_has_distinct_markdown_and_completion(tmp_path):
    cfg = Cfg(tmp_path)
    cfg.always_on.audio_retention_days = 0
    first = _session(tmp_path)
    first_id = first.read_meta()["queue_id"]
    md = worker.process_session(first, cfg, voiced_fn=lambda path: 0)
    second = _session(tmp_path)
    assert second.dir == first.dir
    assert second.read_meta()["queue_id"] != first_id
    other_md = worker.process_session(second, cfg, voiced_fn=lambda path: 0)
    assert md != other_md
    seen = []
    worker.finish_completed(cfg, seen.append)
    assert set(seen) == {md, other_md}


def test_busy_queue_skips_second_worker(tmp_path):
    cfg = Cfg(tmp_path)
    session = _session(tmp_path)
    entered, resume = Event(), Event()
    calls = []

    def recognize(path, cfg):
        entered.set()
        assert resume.wait(10)
        return [Segment(0, 1, "Распознано")], "groq"

    def first_worker():
        result = worker.process_session(
            session, cfg, stt_fn=recognize, voiced_fn=lambda path: 30,
            to_opus_fn=lambda src, dst: dst,
        )
        calls.append(result)

    thread = Thread(target=first_worker)
    thread.start()
    try:
        assert entered.wait(10)
        second = []
        assert _process(session, cfg, second) is None
        assert second == []
    finally:
        resume.set()
        thread.join(10)
    assert len(calls) == 1 and calls[0].is_file()


def test_corrupt_queue_items_do_not_block_other_sessions(tmp_path):
    cfg = Cfg(tmp_path)
    invalid = _session(tmp_path)
    invalid.update_meta(state="failed", attempts={"bad": 2})
    session = Session.create(cfg.always_on.pending_dir, datetime(2026, 7, 22, 14, 31))
    _wav(session.mic_wav)
    session.finish(10)
    directory = cfg.always_on.pending_dir / COMPLETION
    directory.mkdir()
    (directory / "00.json").write_text("{}", encoding="utf-8")

    assert worker.sessions_to_work(cfg.always_on.pending_dir) == [session]
    assert worker.run_once(cfg) == 1
    assert invalid.mic_wav.is_file()
    assert not session.dir.exists()
    assert list(directory.glob("*.json")) == [directory / "00.json"]


@pytest.mark.parametrize("try_deepgram", [False, True])
def test_fallback_only_encodes_system_track_once(tmp_path, try_deepgram):
    cfg = Cfg(tmp_path)
    session = _session(tmp_path)
    encodes, calls = [], []

    def encode(src, dst):
        encodes.append(src.name)
        return dst

    diarized = (lambda path, cfg: None) if try_deepgram else None
    assert _process(session, cfg, calls, diarized_fn=diarized, encode=encode).is_file()
    assert calls == ["mic.ogg", "sys.ogg"]
    assert encodes == ["mic.wav", "sys.wav"]

"""Проверка на потерю записей, повторные траты API, отмену и приватность."""
import sys
import urllib.error
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from tests.test_ai_enhance import MD, _state, fake_clean
from tests.test_auto_call_record import make as make_call
from tests.test_recorder import SILENCE, SPEECH, FakeSource, FakeVad
from tests.test_webapi import client
from tests.test_worker import Cfg, _session, _wav
from transcriber import cancellation, diarize, transcribe, voices, winshell, worker
from transcriber.ai.enhance import enhance_file, raw_path
from transcriber.ai.llm import LLMError
from transcriber.capture.recorder import Recorder
from transcriber.capture.session import Session
from transcriber.config import Config
from transcriber.diarize import SpeakerTurn
from transcriber.store.obsidian import target_path
from transcriber.stt import deepgram_client, groq_client, router
from transcriber.transcribe import Segment, Word


def _process(session, cfg, stt, **kw):
    return worker.process_session(session, cfg, stt_fn=stt, voiced_fn=lambda p: 30,
                                  to_opus_fn=lambda src, dst: dst, **kw)


def _stt(calls, text="Реплика", engine="groq"):
    def run(path, cfg):
        calls.append(Path(path).name)
        return [Segment(0, 1, text)], engine
    return run


# --- расход API ---
def test_diarized_answer_is_not_paid_twice_after_a_crash(tmp_path):
    session, cfg, paid = _session(tmp_path), Cfg(tmp_path), []

    def deepgram(path, cfg):
        paid.append(path.name)
        return [Segment(0, 1, "Ответ собеседника")], [SpeakerTurn(0, 1, "SPEAKER_00")], "deepgram"

    def killed(*args):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        _process(session, cfg, _stt([]), diarized_fn=deepgram, refine_fn=killed)
    md = _process(session, cfg, _stt([]), diarized_fn=deepgram,
                  refine_fn=lambda wav, turns, segs, tmp: turns)
    assert paid == ["sys.ogg"]
    text = md.read_text(encoding="utf-8")
    assert "Ответ собеседника" in text and "engine: groq+deepgram" in text
    kept = cfg.always_on.archive_dir / session.dir.name     # черновики текста в архив не идут
    assert {p.name for p in kept.glob("*.json")} == {"meta.json", "speakers.json"}


def test_swallowed_speech_is_asked_again_only_once(tmp_path, monkeypatch):
    session, cfg, calls = _session(tmp_path), Cfg(tmp_path), []
    _wav(session.mic_wav, 20)
    frames = [i * 0.03 for i in range(600)]
    monkeypatch.setattr(worker.speechpack, "find_holes", lambda segs, voiced: [(2.0, 5.0), (8.0, 11.0)])
    fail = {"on": True}

    def stt(path, cfg):
        calls.append(Path(path).stem)
        if fail["on"] and len(calls) == 3:
            raise RuntimeError("лимит")
        return [Segment(0, 1, "ок", words=[Word(0, 1, "ок")])], "groq"

    def run():
        return worker._transcribe_speech(session.mic_wav, frames, session, tmp_path, cfg, stt,
                                         lambda src, dst: dst)
    run()
    assert len(calls) == 3                     # дорожка, первый пропуск, сбой на втором
    fail["on"] = False
    run()
    assert len(calls) == 4                     # доспросили только второй
    run()
    assert len(calls) == 4


def test_answer_received_after_cancel_is_kept_for_manual_restart(tmp_path):
    _, state = client(tmp_path)
    state.cfg.always_on.audio_retention_days = 30
    session, calls = _session(tmp_path), []
    name = session.dir.name

    def stt(path, cfg):
        calls.append(path.name)
        if len(calls) == 1:
            assert state.cancel_intake(name)
        return [Segment(0, 1, "Оплаченный ответ")], "groq"

    assert _process(session, state.cfg, stt) is None
    assert calls == ["mic.ogg"]                # после отмены новых запросов нет
    assert not list(tmp_path.glob("20*/*.md"))
    assert state.retry_intake(name)
    assert _process(session, state.cfg, stt).is_file()
    assert calls == ["mic.ogg", "sys.ogg"]


def _meeting(tmp_path):
    path = tmp_path / "2026-07" / "a.md"
    path.parent.mkdir()
    path.write_text(MD, encoding="utf-8")
    return path


def test_ai_retry_sends_only_unfinished_parts(tmp_path, monkeypatch):
    monkeypatch.setattr("transcriber.ai.enhance.MIN_SUMMARY_CHARS", 0)
    path, sent, broken = _meeting(tmp_path), [], {"on": True}

    def chat(messages):
        body = messages[-1]["content"]
        if '"turns"' in body:
            sent.append("clean")
            return fake_clean(messages)
        sent.append("summary")
        if broken["on"]:
            raise LLMError("сбой итогов")
        return {"summary": ["Итог"], "decisions": [], "tasks": []}

    assert enhance_file(path, chat)["failed_chunks"] == 1
    assert sent.count("clean") == 1
    broken["on"] = False
    assert enhance_file(path, chat)["failed_chunks"] == 0
    assert sent.count("clean") == 1            # готовая чистка не отправлена второй раз
    enhance_file(path, chat)                   # ручная обработка готового — настоящая
    assert sent.count("clean") == 2


def test_hopeless_ai_retry_backs_off(tmp_path, monkeypatch):
    state, path = _state(tmp_path), _meeting(tmp_path)
    path.write_text(MD.replace("project:", "ai_todo: 1\nproject:"), encoding="utf-8")
    calls = []

    def failing(*args, **kw):
        calls.append(1)
        return {"failed_chunks": 1}

    for minute in range(0, 24 * 60, 10):
        monkeypatch.setattr("time.monotonic", lambda: minute * 60.0)
        state.retry_ai(now=minute * 60, enhance_fn=failing)
    assert 3 <= len(calls) <= 7                # было 48 полных обработок в сутки


def test_ai_stops_sending_a_deleted_transcript(tmp_path, monkeypatch):
    monkeypatch.setattr("transcriber.ai.enhance.CHUNK_CHARS", 1)
    path, sent = _meeting(tmp_path), []

    def chat(messages):
        sent.append(1)
        path.unlink()
        return fake_clean(messages)

    state = _state(tmp_path)
    monkeypatch.setattr("transcriber.ai.enhance.make_chat", lambda cfg: chat)
    monkeypatch.setattr(state, "name_voices", lambda *a: {})
    state.finish(path)                         # не падает и не шлёт остаток
    assert len(sent) == 1
    assert state.done() is None


# --- потеря записей ---
def test_recording_is_queued_when_the_disk_frees_up(tmp_path, monkeypatch):
    rec = Recorder(FakeSource([]), tmp_path, vad=FakeVad(), auto=False)
    assert rec.start_manual()
    for _ in range(110):
        rec._handle(SPEECH, SILENCE)
    session = Session(tmp_path / rec.status()["session"])
    with monkeypatch.context() as full:
        def no_space(*args, **kw):
            raise OSError(28, "No space left on device")
        full.setattr("transcriber.capture.session.write_text", no_space)
        rec.stop_manual()
        rec.finish_unsaved()
    assert session.read_meta()["state"] == "recording"
    rec.finish_unsaved()
    meta = session.read_meta()
    assert meta["state"] == "ready" and meta["duration_sec"] > 3
    rec.finish_unsaved()
    assert session.mic_wav.is_file()


def test_turning_detection_off_does_not_cut_a_running_recording(tmp_path):
    state, _ = make_call(tmp_path, {"mic": 1.0, "sys": 1.0})
    state.meeting_tick(now=0)
    assert state.recorder.recording
    state.detect_enabled = False
    for now in range(3, 60, 3):
        state.meeting_tick(now=now)
    assert state.recorder.recording


def test_long_file_name_does_not_block_the_transcript(tmp_path):
    started = datetime(2026, 7, 22, 14, 30)
    session = Session.create(tmp_path / "pending", started, "Запись " * 34, kind="mic")
    _wav(session.mic_wav)
    session.finish(duration_sec=1)
    md = _process(session, Cfg(tmp_path), _stt([]))
    assert md is not None and md.is_file()


def test_new_meeting_does_not_inherit_a_deleted_ones_text(tmp_path):
    started = datetime(2026, 7, 22, 14, 30)
    old = target_path(tmp_path, started, "Zoom")
    raw_path(old).parent.mkdir()
    raw_path(old).write_text("старый разговор", encoding="utf-8")
    assert target_path(tmp_path, started, "Zoom") != old


@pytest.mark.parametrize("engine", ["groq", "deepgram"])
def test_long_outage_does_not_drop_the_recording(tmp_path, monkeypatch, engine):
    cfg = Config(**{f"{engine}_api_key": "key"}, voice_names=False, enable_diarization=False)
    cfg.always_on.output_dir = str(tmp_path)
    session = _session(tmp_path)
    module = {"groq": groq_client, "deepgram": deepgram_client}[engine]

    def down(*args, **kw):
        raise urllib.error.URLError("getaddrinfo failed")

    monkeypatch.setattr(module, "open_cloud", down)
    monkeypatch.setattr(deepgram_client.time, "sleep", lambda sec: None)
    monkeypatch.setattr(router, "transcribe_file",
                        partial(groq_client.transcribe_file, sleep=lambda sec: None))
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    monkeypatch.setattr("transcriber.settings.local_models", lambda: False)
    for _ in range(worker.MAX_ATTEMPTS + 3):
        assert worker.process_session(session, cfg, voiced_fn=lambda p: 30,
                                      to_opus_fn=lambda src, dst: src) is None
    meta = session.read_meta()
    assert "Нет связи" in meta["error"]
    later = datetime.fromisoformat(meta["retry_at"])
    assert timedelta(minutes=10) < later - datetime.now() <= timedelta(minutes=15)
    assert worker.sessions_to_work(session.dir.parent, later) == [session]


# --- отмена ---
def test_cancel_stops_local_recognition_midway(tmp_path, monkeypatch):
    done = []

    def segments():
        for i in range(100):
            done.append(i)
            if i == 2:
                (tmp_path / cancellation.MARKER).touch()
            yield SimpleNamespace(start=i, end=i + 1, text="слово", words=[], no_speech_prob=0,
                                  avg_logprob=0, compression_ratio=0)

    model = SimpleNamespace(transcribe=lambda *a, **kw: (segments(), SimpleNamespace(duration=100)))
    monkeypatch.setattr(transcribe, "_get_model", lambda cfg: model)
    with pytest.raises(cancellation.Cancelled), cancellation.processing(tmp_path):
        transcribe.transcribe(tmp_path / "a.wav", Config())
    assert len(done) == 3


# --- приватность ---
def test_delete_also_recycles_the_unedited_copy(tmp_path, monkeypatch):
    c, _ = client(tmp_path)
    path = _meeting(tmp_path)
    raw_path(path).parent.mkdir()
    raw_path(path).write_text(MD, encoding="utf-8")
    binned = []
    monkeypatch.setattr(winshell, "to_recycle_bin", binned.append)
    assert c.post("/api/transcript/delete", json={"rel": "2026-07/a.md"}).status_code == 200
    assert sorted(binned) == sorted([path.resolve(), raw_path(path).resolve()])


def test_temporary_audio_never_outlives_the_recording(tmp_path):
    session, seen = _session(tmp_path), []
    cfg = Cfg(tmp_path)
    cfg.always_on.audio_retention_days = 0
    left = session.dir / ".work-killed"         # осталось от убитого процесса
    left.mkdir()
    (left / "mic.ogg").write_bytes(b"voice")

    def stt(path, cfg):
        seen.append(path)
        assert not left.exists()
        return [Segment(0, 1, "да")], "groq"

    assert _process(session, cfg, stt)
    assert seen and all(session.dir in path.parents for path in seen)
    assert not session.dir.exists()


@pytest.mark.parametrize("load", ["voice", "whisper", "pyannote"])
def test_private_mode_keeps_model_loader_offline(tmp_path, monkeypatch, load):
    constants = pytest.importorskip("huggingface_hub.constants")
    monkeypatch.setattr(constants, "HF_HUB_OFFLINE", False)
    seen = []

    def lookup(*args, **kw):
        seen.append(constants.HF_HUB_OFFLINE)
        raise FileNotFoundError("нет в кэше")

    monkeypatch.setattr("huggingface_hub.hf_hub_download", lookup)
    cfg = Config()
    cfg.always_on.privacy_mode = True
    if load == "voice":
        with pytest.raises(FileNotFoundError):
            voices.voice_checkpoint(cfg)
    elif load == "whisper":
        package, utils = ModuleType("faster_whisper"), ModuleType("faster_whisper.utils")
        package.WhisperModel, utils.download_model = object, lookup
        monkeypatch.setitem(sys.modules, "faster_whisper", package)
        monkeypatch.setitem(sys.modules, "faster_whisper.utils", utils)
        monkeypatch.setattr(transcribe, "_MODEL_CACHE", {})
        with pytest.raises(RuntimeError):
            transcribe._get_model(cfg)
    else:
        pytest.importorskip("yaml")
        with pytest.raises(diarize.DiarizationUnavailable):
            diarize._cached_pipeline(tmp_path / "c.yaml")
    assert seen == [True]
    assert constants.HF_HUB_OFFLINE is False    # обычный режим снова может скачивать


def test_voice_subprocesses_cannot_reach_the_model_hub(tmp_path, monkeypatch):
    from transcriber import separate

    envs = []

    def run(*args, **kw):
        envs.append(kw.get("env") or {})
        return SimpleNamespace(returncode=1, stderr=b"")

    monkeypatch.setattr(voices, "voice_checkpoint", lambda cfg=None: tmp_path / "m.bin")
    monkeypatch.setattr("subprocess.run", run)
    voices.analyze(tmp_path, tmp_path / "a.md", cfg=Config())
    separate.refine(tmp_path / "a.wav", [SpeakerTurn(0, 1, "S")], [], tmp_path, cfg=Config())
    assert [env.get("HF_HUB_OFFLINE") for env in envs] == ["1", "1"]


def test_file_renamed_in_explorer_during_ai_still_gets_its_summary(tmp_path, monkeypatch):
    path, state = _meeting(tmp_path), _state(tmp_path)
    path.write_text(MD.replace("project:", "session: 2026-07-22_14-30-00\nproject:"), encoding="utf-8")
    moved = path.with_name("Моё имя.md")

    def chat(messages):
        if path.exists():
            path.rename(moved)
        return fake_clean(messages) if '"turns"' in messages[-1]["content"] else {}

    monkeypatch.setattr("transcriber.ai.enhance.make_chat", lambda cfg: chat)
    monkeypatch.setattr(state, "name_voices", lambda *a: {})
    state.finish(path)
    assert "\nai: " in moved.read_text(encoding="utf-8")

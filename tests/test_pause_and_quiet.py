"""Пауза внутри записи, вопрос о долгой тишине, вырезание пауз собеседников."""
import json
import wave
from datetime import datetime
from pathlib import Path

import numpy as np

from transcriber import speechpack as sp
from transcriber.capture.recorder import Recorder
from transcriber.capture.session import Session
from transcriber.diarize import SpeakerTurn
from transcriber.state import AppState
from transcriber.transcribe import Segment, Word

SPEECH = (np.ones(480, dtype=np.int16) * 3000).tobytes()
SILENCE = np.zeros(480, dtype=np.int16).tobytes()


class FakeVad:
    def is_speech(self, frame, rate):
        return any(frame)


class NoSource:
    def read(self):
        return None

    def close(self):
        pass


def manual(tmp_path, **kw):
    return Recorder(source=NoSource(), pending_dir=tmp_path, vad=FakeVad(),
                    silence_timeout_sec=0.3, min_segment_sec=20, noise_floor=0,
                    auto=False, **kw)


def dirs(tmp_path):
    return sorted(p for p in tmp_path.iterdir() if p.is_dir())


def seconds(path):
    with wave.open(str(path)) as f:
        return f.getnframes() / f.getframerate()


# --- пауза ---
def test_pause_keeps_one_recording_and_skips_paused_time(tmp_path):
    r = manual(tmp_path)
    r.start_manual("meeting", source_app="Zoom")
    for _ in range(100):
        r._handle(SPEECH, SPEECH)
    r.pause()
    assert r.status()["state"] == "paused" and r.status()["session"]
    assert len(dirs(tmp_path)) == 1                 # запись не закрылась
    r.resume()
    assert r.state == "recording"
    for _ in range(100):
        r._handle(SPEECH, SPEECH)
    r.stop_manual()
    [d] = dirs(tmp_path)
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    assert meta["state"] == "ready"
    assert abs(meta["duration_sec"] - 6.0) < 0.1
    assert abs(seconds(d / "mic.wav") - 6.0) < 0.1
    assert r.state == "idle"


def test_stop_while_paused_saves_and_returns_to_idle(tmp_path):
    r = manual(tmp_path)
    r.start_manual("mic")
    for _ in range(100):
        r._handle(SPEECH, SILENCE)
    r.pause()
    r.stop_manual()
    [d] = dirs(tmp_path)
    assert json.loads((d / "meta.json").read_text(encoding="utf-8"))["state"] == "ready"
    assert r.state == "idle" and not r.status()["paused"]


# --- долгая тишина ---
def test_silence_asks_once_then_again_after_continue(tmp_path):
    r = manual(tmp_path, silence_ask_sec=3.0, manual_silence_stop_sec=60.0)
    r.start_manual("meeting")
    for _ in range(90):                               # 2,7 с тишины
        r._handle(SILENCE, SILENCE)
    assert not r.status()["ask_stop"]
    for _ in range(15):
        r._handle(SILENCE, SILENCE)
    assert r.status()["ask_stop"] and r.status()["quiet"] == 3
    r.keep_recording()
    assert not r.status()["ask_stop"]
    for _ in range(50):
        r._handle(SILENCE, SILENCE)
    assert not r.status()["ask_stop"]                 # не дёргает сразу же
    for _ in range(60):
        r._handle(SILENCE, SILENCE)
    assert r.status()["ask_stop"]
    r._handle(SPEECH, SPEECH)                         # заговорили — вопрос снят
    assert not r.status()["ask_stop"]


def test_continue_postpones_the_forced_stop(tmp_path):
    r = manual(tmp_path, silence_ask_sec=3.0, manual_silence_stop_sec=4.0)
    r.start_manual("meeting")
    for _ in range(110):
        r._handle(SILENCE, SILENCE)
    r.keep_recording()
    for _ in range(50):
        r._handle(SILENCE, SILENCE)
    assert r.state == "recording"                     # ответили «продолжить»
    for _ in range(100):
        r._handle(SILENCE, SILENCE)
    assert r.state == "idle"                          # а потом забыли совсем


def test_zero_means_never_ask(tmp_path):
    r = manual(tmp_path, silence_ask_sec=0, manual_silence_stop_sec=600)
    r.start_manual("meeting")
    for _ in range(300):
        r._handle(SILENCE, SILENCE)
    assert not r.status()["ask_stop"]


class AO:
    toolbar_mode = "auto"

    def __init__(self, root):
        self.output_dir = str(root)

    @property
    def root(self):
        return Path(self.output_dir)

    @property
    def pending_dir(self):
        return self.root / "pending"


class Cfg:
    def __init__(self, root):
        self.always_on = AO(root)


class Rec:
    def __init__(self, **st):
        self.st = {"state": "recording", "session": "s1", "paused": False, **st}

    def status(self):
        return dict(self.st)


def test_quiet_question_unfolds_toolbar_and_pause_counts_as_recording(tmp_path):
    st = AppState(Cfg(tmp_path), recorder=Rec())
    assert st.toolbar_view(False, 0) == "full"
    assert st.toolbar_view(False, 20) == "dot"
    st.recorder.st["ask_stop"] = True
    assert st.toolbar_view(False, 21) == "full"       # вопрос раскрывает панельку
    st.recorder = Rec(state="paused", paused=True)
    assert st._recording()
    assert st.toolbar_visible()


# --- паузы собеседников ---
def test_turns_return_to_source_time_and_split_at_cut_pause():
    pieces = [sp.Piece(10, 0, 3), sp.Piece(80, 4, 2)]
    out = sp.unpack_turns([SpeakerTurn(0.5, 5.0, "A")], pieces)
    assert [(t.start, t.end, t.speaker) for t in out] == [(10.5, 13, "A"), (80, 81, "A")]


def test_long_pauses_cut_from_other_side_before_recognition(tmp_path, monkeypatch):
    from transcriber import worker
    from transcriber.capture import vad

    class Loud:
        def is_speech(self, frame, rate):
            return True

    monkeypatch.setattr(vad, "make_vad", Loud)
    s = Session.create(tmp_path / "pending", datetime(2026, 12, 9, 10, 0), "Zoom")
    for path in (s.mic_wav, s.sys_wav):
        with wave.open(str(path), "wb") as w:
            w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            if path == s.sys_wav:         # 5 с речи, 60 с тишины, 5 с речи
                w.writeframes(b"\xe8\x03" * 16000 * 5 + b"\0\0" * 16000 * 60
                              + b"\xe8\x03" * 16000 * 5)
            else:
                w.writeframes(b"\0\0" * 16000 * 70)
    s.finish(duration_sec=70)
    sent = {}

    def diarized(path, cfg):
        sent["sec"] = seconds(path)
        words = [Word(1, 1.5, "Начнём"), Word(8, 8.5, "Продолжим")]
        return ([Segment(1, 8.5, "Начнём. Продолжим.", words=words)],
                [SpeakerTurn(0, 5.5, "A"), SpeakerTurn(6, 11, "B")], "deepgram")

    out = worker.process_session(
        s, _WCfg(tmp_path), stt_fn=lambda p, c: ([], "groq"),
        diarized_fn=diarized, diarize_fn=lambda p, c: [],
        to_opus_fn=lambda src, dst: src, refine_fn=None)
    assert sent["sec"] < 15                           # минута тишины не ушла
    text = out.read_text(encoding="utf-8")
    assert "Начнём." in text and "Продолжим." in text
    assert "(1:0" in text                             # вторая реплика — на своей минуте


class _WAO(AO):
    privacy_mode = False
    audio_retention_days = 0
    noise_floor = 150.0


class _WCfg:
    language = "ru"

    def __init__(self, root):
        self.always_on = _WAO(root)


def test_toolbar_grows_for_quiet_question_but_not_for_done_while_paused():
    from transcriber.tray import _asks

    rec = {"state": "recording", "session": "s", "ask_stop": True}
    assert _asks({"recorder": rec, "meeting": {"prompt": None}, "done": None})
    paused = {"state": "paused", "session": "s"}
    assert not _asks({"recorder": paused, "meeting": {"prompt": None}, "done": {"rel": "a"}})
    idle = {"state": "idle", "session": None}
    assert _asks({"recorder": idle, "meeting": {"prompt": None}, "done": {"rel": "a"}})

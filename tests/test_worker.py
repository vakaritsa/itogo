import json
import wave
from datetime import datetime
from pathlib import Path

from transcriber.capture.session import Session
from transcriber.transcribe import Segment
from transcriber.worker import MAX_ATTEMPTS, process_session, prune_audio_archive, sessions_to_work


class AlwaysOnStub:
    def __init__(self, root: Path):
        self.privacy_mode = False
        self.output_dir = str(root)
        self.audio_retention_days = 30

    @property
    def root(self) -> Path:
        return Path(self.output_dir)

    @property
    def pending_dir(self) -> Path:
        return self.root / "pending"

    @property
    def archive_dir(self) -> Path:
        return self.root / "archive"


class Cfg:
    def __init__(self, root: Path):
        self.groq_api_key = "gsk_x"
        self.groq_model = "whisper-large-v3"
        self.language = "ru"
        self.offline_fallback = True
        self.offline_model = "small"
        self.enable_diarization = False
        self.always_on = AlwaysOnStub(root)


def _wav(path: Path, seconds: float = 1.0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))


def _session(tmp_path: Path) -> Session:
    s = Session.create(tmp_path / "pending", datetime(2026, 7, 22, 14, 30), "Zoom")
    _wav(s.mic_wav)
    _wav(s.sys_wav)
    s.finish(duration_sec=2820)
    return s


def test_writes_markdown_and_clears_pending(tmp_path):
    s = _session(tmp_path)

    def fake_stt(path, cfg, **kw):
        who = "мой вопрос" if path.name.startswith("mic") else "их ответ"
        return [Segment(0.0, 1.0, who)], "groq"

    def fake_opus(src, dst):
        dst.write_bytes(b"x")
        return dst

    out = process_session(s, Cfg(tmp_path), stt_fn=fake_stt,
                          diarize_fn=lambda p, c: [], to_opus_fn=fake_opus,
                          voiced_fn=lambda p: 30.0)
    assert out.exists()
    assert out.parent.name == "2026-07"
    text = out.read_text(encoding="utf-8")
    assert "**Вы** (0:00)" in text
    assert "мой вопрос" in text
    assert "их ответ" in text
    assert not s.dir.exists()          # pending очищен


def test_failure_keeps_session_and_counts_attempt(tmp_path):
    s = _session(tmp_path)

    def boom(path, cfg, **kw):
        raise RuntimeError("нет связи")

    out = process_session(s, Cfg(tmp_path), stt_fn=boom,
                          diarize_fn=lambda p, c: [],
                          to_opus_fn=lambda src, dst: dst,
                          voiced_fn=lambda p: 30.0)
    assert out is None
    assert s.dir.exists()              # аудио не потеряно
    meta = json.loads((s.dir / "meta.json").read_text(encoding="utf-8"))
    assert meta["state"] == "failed"
    assert meta["attempts"] == 1
    assert "нет связи" in meta["error"]


def test_second_failure_increments_attempts(tmp_path):
    s = _session(tmp_path)

    def boom(path, cfg, **kw):
        raise RuntimeError("опять нет связи")

    cfg = Cfg(tmp_path)
    process_session(s, cfg, stt_fn=boom, diarize_fn=lambda p, c: [],
                    to_opus_fn=lambda src, dst: dst, voiced_fn=lambda p: 30.0)
    process_session(s, cfg, stt_fn=boom, diarize_fn=lambda p, c: [],
                    to_opus_fn=lambda src, dst: dst, voiced_fn=lambda p: 30.0)
    meta = json.loads((s.dir / "meta.json").read_text(encoding="utf-8"))
    assert meta["attempts"] == 2


def test_failed_session_returns_to_queue(tmp_path):
    """Сессия, упавшая из-за обрыва связи, обязана попасть в повтор."""
    s = _session(tmp_path)
    s.update_meta(state="failed", attempts=1)
    queued = sessions_to_work(tmp_path / "pending")
    assert [q.dir.name for q in queued] == [s.dir.name]


def test_exhausted_session_leaves_queue(tmp_path):
    """После исчерпания попыток не долбимся вечно, но аудио оставляем на диске."""
    s = _session(tmp_path)
    s.update_meta(state="failed", attempts=MAX_ATTEMPTS)
    assert sessions_to_work(tmp_path / "pending") == []
    assert s.dir.exists()


def test_silent_track_is_not_transcribed(tmp_path):
    """Whisper на тишине выдумывает текст — молчащую дорожку не отправляем."""
    s = _session(tmp_path)
    sent = []

    def fake_stt(path, cfg, **kw):
        sent.append(path.name)
        return [Segment(0.0, 1.0, "их ответ")], "groq"

    def voiced(path):
        return 0.0 if path.name.startswith("mic") else 12.0

    out = process_session(s, Cfg(tmp_path), stt_fn=fake_stt,
                          diarize_fn=lambda p, c: [],
                          to_opus_fn=lambda src, dst: (dst.write_bytes(b"x"), dst)[1],
                          voiced_fn=voiced)
    assert sent == ["sys.ogg"]          # микрофон пропущен
    assert "их ответ" in out.read_text(encoding="utf-8")


def test_recording_session_is_not_touched(tmp_path):
    """Идущая запись не должна попасть в обработку на середине."""
    Session.create(tmp_path / "pending", datetime(2026, 7, 22, 15, 0))
    assert sessions_to_work(tmp_path / "pending") == []


def test_echo_and_hallucinations_removed_from_transcript(tmp_path):
    s = _session(tmp_path)

    def fake_stt(path, cfg, **kw):
        if path.name.startswith("mic"):
            return [Segment(0.0, 4.0, "Добрый день, проект идёт по плану."),
                    Segment(5.0, 7.0, "Отлично, обсудим сроки.")], "groq"
        return [Segment(0.2, 4.1, "Добрый день. Проект идёт по плану."),
                Segment(8.0, 9.0, "Продолжение следует...")], "groq"

    out = process_session(s, Cfg(tmp_path), stt_fn=fake_stt,
                          diarize_fn=lambda p, c: [],
                          to_opus_fn=lambda src, dst: dst,
                          voiced_fn=lambda p: 30.0)
    text = out.read_text(encoding="utf-8")
    assert text.count("проект идёт по плану") + text.count("Проект идёт по плану") == 1
    assert "Отлично, обсудим сроки." in text
    assert "Продолжение следует" not in text


def test_system_track_uses_diarized_engine_and_skips_pyannote(tmp_path):
    from transcriber.diarize import SpeakerTurn
    s = _session(tmp_path)

    def fake_stt(path, cfg, **kw):
        assert path.name.startswith("mic"), "системная дорожка ушла не туда"
        return [Segment(0.0, 1.0, "мой вопрос")], "groq"

    def diarized(path, cfg):
        return ([Segment(2.0, 3.0, "ответ Анны"), Segment(4.0, 5.0, "ответ Бориса")],
                [SpeakerTurn(2.0, 3.0, "SPEAKER_00"), SpeakerTurn(4.0, 5.0, "SPEAKER_01")],
                "deepgram")

    def no_pyannote(p, c):
        raise AssertionError("pyannote не нужен, спикеры уже от Deepgram")

    out = process_session(s, Cfg(tmp_path), stt_fn=fake_stt, diarize_fn=no_pyannote,
                          to_opus_fn=lambda src, dst: dst, voiced_fn=lambda p: 30.0,
                          diarized_fn=diarized)
    text = out.read_text(encoding="utf-8")
    assert "engine: groq+deepgram" in text
    assert "**Спикер 1** (0:02)" in text and "**Спикер 2** (0:04)" in text


def test_falls_back_to_pyannote_when_diarized_engine_absent(tmp_path):
    s = _session(tmp_path)
    called = []

    def fake_stt(path, cfg, **kw):
        return [Segment(0.0, 1.0, "текст")], "groq"

    def pyannote(p, c):
        called.append(p.name)
        return []

    process_session(s, Cfg(tmp_path), stt_fn=fake_stt, diarize_fn=pyannote,
                    to_opus_fn=lambda src, dst: dst, voiced_fn=lambda p: 30.0,
                    diarized_fn=lambda p, c: None)
    assert called == ["sys.wav"]


def test_mic_only_session_split_by_speakers_not_labelled_as_owner(tmp_path):
    from transcriber.diarize import SpeakerTurn
    s = Session.create(tmp_path / "pending", datetime(2026, 12, 3, 9, 0), None,
                       kind="mic")
    _wav(s.mic_wav)
    s.finish(duration_sec=60)
    seen = []

    def fake_stt(path, cfg, **kw):
        seen.append(path.name)
        return [Segment(0.0, 1.0, "алло, слушаю"), Segment(2.0, 3.0, "это Борис")], "groq"

    def pyannote(p, c):
        return [SpeakerTurn(0.0, 1.0, "SPEAKER_00"), SpeakerTurn(2.0, 3.0, "SPEAKER_01")]

    out = process_session(s, Cfg(tmp_path), stt_fn=fake_stt, diarize_fn=pyannote,
                          to_opus_fn=lambda src, dst: dst, voiced_fn=lambda p: 30.0,
                          diarized_fn=lambda p, c: None)
    text = out.read_text(encoding="utf-8")
    assert seen == ["sys.ogg"]                 # дорожка распознана один раз
    assert "**Вы**" not in text
    assert "**Спикер 1**" in text and "**Спикер 2**" in text

def test_mic_words_without_audio_are_removed_before_markdown(tmp_path, monkeypatch):
    from transcriber.capture import vad
    from transcriber.transcribe import Word

    class AlwaysSpeech:
        def is_speech(self, frame, rate):
            return True

    monkeypatch.setattr(vad, "make_vad", AlwaysSpeech)
    s = _session(tmp_path)
    with wave.open(str(s.mic_wav), "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        w.writeframes(b"\xe8\x03" * (16000 * 2) + b"\0\0" * (16000 * 35))

    def fake_stt(path, cfg):
        return [
            Segment(0.0, 29.0, "Всё, понял. Сегодня я расскажу.",
                    words=[Word(0.2, 0.4, "Всё"), Word(0.4, 0.7, "понял"),
                           Word(10.0, 10.2, "Сегодня"), Word(10.2, 10.4, "я"),
                           Word(10.4, 10.8, "расскажу")]),
            Segment(30.0, 31.0, "Продолжаем."),
        ], "groq"

    out = process_session(s, Cfg(tmp_path), stt_fn=fake_stt,
                          to_opus_fn=lambda src, dst: dst)
    text = out.read_text(encoding="utf-8")
    assert "Всё, понял." in text
    assert "Сегодня я расскажу" not in text
    assert "Продолжаем." not in text

def test_success_archives_both_wav_tracks(tmp_path):
    s = _session(tmp_path)
    mic = s.mic_wav.read_bytes()
    sys = s.sys_wav.read_bytes()
    out = process_session(s, Cfg(tmp_path), voiced_fn=lambda p: 0.0)

    assert out.exists()
    assert not s.dir.exists()
    archived = tmp_path / "archive" / s.dir.name
    assert (archived / "mic.wav").read_bytes() == mic
    assert (archived / "sys.wav").read_bytes() == sys

    unrelated = archived.parent / "notes"
    unrelated.mkdir()
    prune_audio_archive(Cfg(tmp_path), now=datetime(2026, 8, 1))
    assert archived.is_dir()
    prune_audio_archive(Cfg(tmp_path), now=datetime(2026, 9, 1))
    assert not archived.exists()
    assert unrelated.is_dir()


def test_zero_retention_does_not_archive_successful_session(tmp_path):
    s = _session(tmp_path)
    cfg = Cfg(tmp_path)
    cfg.always_on.audio_retention_days = 0
    out = process_session(s, cfg, voiced_fn=lambda p: 0.0)

    assert out.exists()
    assert not s.dir.exists()
    assert not cfg.always_on.archive_dir.exists()


def test_busy_archive_does_not_transcribe_twice(tmp_path, monkeypatch):
    s, cfg = _session(tmp_path), Cfg(tmp_path)
    real = Path.rename

    def busy(self, target):
        raise PermissionError("занято антивирусом")
    monkeypatch.setattr(Path, "rename", busy)
    monkeypatch.setattr("transcriber.worker.time.sleep", lambda t: None)
    assert process_session(s, cfg, voiced_fn=lambda p: 0.0) is not None
    assert s.dir.exists() and sessions_to_work(tmp_path / "pending") == []
    monkeypatch.setattr(Path, "rename", real)
    prune_audio_archive(cfg, now=datetime(2026, 7, 23))
    assert not s.dir.exists() and (tmp_path / "archive" / s.dir.name).is_dir()

from tests.test_private_recordings import cfg, recorded          # noqa: F401
from tests.test_recorder_manual import FakeVad, NoSource
from transcriber import offline_mt, worker
from transcriber.capture.recorder import Recorder
from transcriber.config import Config
from transcriber.stt import router
from transcriber.transcribe import Segment


def test_live_translation_marks_the_meeting(cfg):                # noqa: F811
    rec = Recorder(NoSource(), cfg.always_on.pending_dir, vad=FakeVad(), noise_floor=0)
    rec.start_manual()
    rec.mark_foreign()                                           # перевод включили посреди встречи
    assert rec._session.read_meta()["language"] == "multi"
    rec.stop()
    rec.listener = lambda frame: None                            # или до неё
    rec.start_manual()
    assert rec._session.read_meta()["language"] == "multi"
    rec.stop()
    rec.listener = None
    rec.start_manual()
    assert "language" not in rec._session.read_meta()
    rec.stop()


def test_marked_meeting_is_recognized_in_any_language(cfg):      # noqa: F811
    seen = []

    def stt(path, run):
        seen.append(run.language)
        return [Segment(0, 1, "Send the quote.")], "groq"
    for language in ("multi", None):
        s = recorded(cfg)
        s.update_meta(language=language)
        worker.process_session(s, cfg, stt_fn=stt, diarize_fn=lambda *a: [], voiced_fn=lambda *a: 5.0,
                               to_opus_fn=lambda src, dst: src)
    assert seen == ["multi", "ru"] and cfg.language == "ru"


def test_whisper_gets_no_language_and_no_russian_hint(tmp_path):
    asked = []
    run = Config(groq_api_key="g", language="multi", diarization_engine="pyannote", stt_prompt="Здравствуйте!")
    router.transcribe_segments(tmp_path, run, groq_fn=lambda path, **kw: asked.append(kw) or [])
    assert asked[0]["language"] == "multi" and asked[0]["prompt"] == ""
    from transcriber.stt import groq_client
    bodies = []

    def opener(req, timeout):
        bodies.append(req.data)
        raise TimeoutError
    audio = tmp_path / "a.ogg"
    audio.write_bytes(b"x")
    for language in ("multi", "ru"):
        try:
            groq_client.transcribe_file(audio, "k", "m", language, retries=1, opener=opener, sleep=lambda s: None)
        except groq_client.GroqUnavailable:
            pass
    assert b'name="language"' not in bodies[0] and b'name="language"' in bodies[1]


def test_only_english_turns_are_translated():
    assert offline_mt.is_english("Please send us the quote for ESP.")
    for text in ("Отправим quote завтра", "OK", "ESP", "Да", ""):
        assert not offline_mt.is_english(text)

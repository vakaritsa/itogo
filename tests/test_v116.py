"""1.16: телефонный разговор, записанный как встреча, делится на голоса."""
import json
import re
import wave
from datetime import datetime

import pytest

from tests.test_worker import Cfg
from transcriber import voices, worker
from transcriber.capture import vad
from transcriber.capture.session import Session
from transcriber.diarize import SpeakerTurn
from transcriber.transcribe import Segment, Word

LOUD, QUIET = b"\xe8\x03", b"\0\0"


@pytest.fixture(autouse=True)
def every_loud_frame_is_speech(monkeypatch):
    class Loud:
        def is_speech(self, frame, rate):
            return True

    monkeypatch.setattr(vad, "make_vad", Loud)


def _record(tmp_path, *, mic=LOUD * 16000 * 30, sys=QUIET * 16000 * 30, kind="meeting"):
    s = Session.create(tmp_path / "pending", datetime(2026, 12, 9, 10, 0), "Телемост", kind=kind)
    for path, sound in ((s.mic_wav, mic), (s.sys_wav, sys)):
        if sound is None:
            continue
        with wave.open(str(path), "wb") as w:
            w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            w.writeframes(sound)
    s.finish(duration_sec=30)
    return s


def _talk(*turns):
    words = [Word(1, 4, "Добрый"), Word(12, 15, "Здравствуйте"), Word(18, 18.5, "Угу"),
             Word(24, 24.5, "Ага")]
    return lambda path, cfg: ([Segment(1, 24.5, "Добрый. Здравствуйте. Угу. Ага.", words=words)],
                              [SpeakerTurn(*t) for t in turns], "deepgram")


def _run(tmp_path, s, diarized, heard=None):
    asked = [] if heard is None else heard

    def stt(path, cfg, **kw):
        asked.append(path.name)
        return [Segment(1, 13, "Только обычный путь")], "groq"

    out = worker.process_session(s, Cfg(tmp_path), stt_fn=stt, diarized_fn=diarized,
                                 diarize_fn=lambda p, c: [], to_opus_fn=lambda a, b: a,
                                 refine_fn=lambda wav, turns, segs, tmp: turns)
    return out.read_text(encoding="utf-8"), tmp_path / "archive" / s.dir.name


def test_phone_talk_with_silent_computer_is_split(tmp_path):
    heard = []
    text, kept = _run(tmp_path, _record(tmp_path),
                      _talk((0, 10, "A"), (11, 20, "B")), heard)
    assert "**Спикер 1**" in text and "**Спикер 2**" in text and "**Вы**" not in text
    assert heard == []                                  # один запрос, без второго распознавания
    assert set(json.loads((kept / "speakers.json").read_text(encoding="utf-8"))) == {
        "Спикер 1", "Спикер 2"}
    assert voices.track(kept).name == "mic.wav"         # голоса слушаем там, где они звучат


def test_missing_computer_track_counts_as_silent(tmp_path):
    text, _ = _run(tmp_path, _record(tmp_path, sys=None), _talk((0, 10, "A"), (11, 20, "B")))
    assert "**Спикер 2**" in text


@pytest.mark.parametrize("turns", [[(0, 20, "A")], [(0, 17, "A"), (18, 25, "B")], []])
def test_one_voice_stays_you(tmp_path, turns):
    text, kept = _run(tmp_path, _record(tmp_path), _talk(*turns))
    assert "**Вы**" in text and "Спикер" not in text and "Здравствуйте" in text
    assert not (kept / "speakers.json").exists()
    assert voices.track(kept).name == "sys.wav"


@pytest.mark.parametrize("answer", [None, ([], [], "deepgram")])
def test_no_answer_from_cloud_keeps_usual_way(tmp_path, answer):
    engines = []
    s = _record(tmp_path)

    def stt(path, cfg, **kw):
        engines.append(cfg.diarization_engine)
        return [Segment(1, 13, "Только обычный путь")], "groq"

    out = worker.process_session(s, Cfg(tmp_path), stt_fn=stt, diarize_fn=lambda p, c: [],
                                 diarized_fn=lambda path, cfg: answer, to_opus_fn=lambda a, b: a)
    text = out.read_text(encoding="utf-8")
    assert set(engines) == {"pyannote"}                 # Deepgram второй раз не спрашиваем
    assert "**Вы**" in text and "Только обычный путь" in text


def test_usual_call_keeps_microphone_as_you(tmp_path):
    asked = []

    def diarized(path, cfg):
        asked.append(path)
        return _talk((0, 10, "A"), (11, 20, "B"))(path, cfg)

    text, kept = _run(tmp_path, _record(tmp_path, sys=LOUD * 16000 * 30), diarized)
    assert "**Вы**" in text and len(asked) == 1
    assert voices.track(kept).name == "sys.wav"


def test_both_silent_sends_nothing(tmp_path):
    def never(path, cfg):
        raise AssertionError("тишину не отправляем")

    _run(tmp_path, _record(tmp_path, mic=QUIET * 16000 * 30), never)


def test_repeat_after_failure_pays_once(tmp_path, monkeypatch):
    s, asked = _record(tmp_path), []

    def diarized(path, cfg):
        asked.append(path)
        return _talk((0, 10, "A"), (11, 20, "B"))(path, cfg)

    real = worker.merge_tracks
    monkeypatch.setattr(worker, "merge_tracks", lambda *a: 1 / 0)
    assert worker.process_session(s, Cfg(tmp_path), diarized_fn=diarized, stt_fn=None,
                                  to_opus_fn=lambda a, b: a,
                                  refine_fn=lambda w, t, g, d: t) is None
    monkeypatch.setattr(worker, "merge_tracks", real)
    text, _ = _run(tmp_path, s, diarized)
    assert "**Спикер 2**" in text and len(asked) == 1


# --- настройки: доступы, потом функции
def _page():
    from pathlib import Path

    from transcriber import settings
    return (Path(settings.__file__).parent / "templates" / "panel.js").read_text(encoding="utf-8")


def test_access_goes_first_then_functions_by_name():
    js = _page()
    sections = re.findall(r"^  \['(\w+)', '([^']+)', '", js[js.index("const SET_TABS"):js.index("const SPOTS")], re.M)
    assert [name for _, name in sections] == ["Доступы", "Запись созвонов", "Расшифровка и итоги", "Диктовка",
                                              "Живой перевод", "Программа"]


def test_every_link_to_settings_leads_somewhere():
    from pathlib import Path

    from transcriber import selfcheck
    js = _page()
    tabs = set(re.findall(r"^  \['(\w+)', '", js[js.index("const SET_TABS"):js.index("const SPOTS")], re.M))
    spots = dict(re.findall(r"(\w+): \['\w+', '([\w-]+)'\]", js[js.index("const SPOTS"):js.index("let setTab")]))
    for card in spots.values():
        assert f"'{card}')" in js, card
    source = Path(selfcheck.__file__).read_text(encoding="utf-8")
    used = set(re.findall(r', "(cloud|local|record|\w+)"\)', source)) - {"ok", "off", "warn", "bad"}
    used |= set(re.findall(r"goSpot\('(\w+)'\)", js))
    ready = js[js.index("function readiness"):js.index("const keyHtml")]
    used |= set(re.findall(r"', '(\w+)', '[А-Я]", ready))
    assert {"keys", "local", "privacy", "cloud"} <= used
    assert used <= tabs | set(spots)

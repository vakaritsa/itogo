from transcriber.diarize import SpeakerTurn as T
from transcriber.separate import relabel, snap, windows
from transcriber.transcribe import Word


def by_voice(turns, voice_at):
    wins = windows(turns)
    return relabel(turns, wins, [voice_at((a + b) / 2) for _, a, b in wins])


def spans(turns):
    out = []
    for t in turns:
        if out and out[-1][0] == t.speaker:
            out[-1][2] = t.end
        else:
            out.append([t.speaker, t.start, t.end])
    return out


def test_two_people_under_one_number_are_split():
    turns = [T(0, 30, "S0"), T(30, 45, "S1"), T(45, 80, "S0"), T(80, 81, "S0")]

    def voice(t):
        return 7 if 30 <= t < 45 else 1 if t < 30 or 45 <= t < 60 else 2
    out = spans(by_voice(turns, voice))
    assert [s[0] for s in out] == ["VOICE_1", "VOICE_7", "VOICE_1", "VOICE_2"]
    assert abs(out[2][2] - 60) < 1.6
    assert out[-1][2] == 81                    # короткое «да» досталось ближайшему голосу


def test_one_person_under_two_numbers_is_joined():
    out = by_voice([T(0, 20, "S0"), T(20, 40, "S1")], lambda t: 1)
    assert {t.speaker for t in out} == {"VOICE_1"}


def test_interruptions_and_noise_do_not_create_people():
    turns = [T(0, 60, "S0"), T(60, 90, "S1")]
    out = by_voice(turns, lambda t: 2 if t > 60 else 9 if 20 < t < 23 or 40 < t < 42 else 1)
    assert out == turns


def test_unrecognised_speaker_keeps_own_number():
    turns = [T(0, 30, "S0"), T(30, 60, "S0"), T(60, 61, "S2")]
    out = by_voice(turns, lambda t: 1 if t < 30 else 2)
    assert out[-1].speaker == "S2"


def test_boundary_moves_to_end_of_sentence():
    words = [Word(8.0, 8.5, "вопросов"), Word(8.5, 9.0, "нет."), Word(9.2, 9.6, "Давайте"),
             Word(9.6, 10.4, "я"), Word(10.4, 11, "начну")]
    a, b = snap([T(0, 10.2, "A"), T(10.2, 20, "B")], words)
    assert a.end == b.start and 9.0 <= a.end <= 9.2

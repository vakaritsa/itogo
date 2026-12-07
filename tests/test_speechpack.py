import wave

from transcriber import speechpack as sp
from transcriber.transcribe import Segment, Word


def frames(*ranges):
    return [a + i * 0.03 for a, b in ranges for i in range(round((b - a) / 0.03))]


def test_silence_cut_out_and_clicks_ignored(tmp_path):
    src = tmp_path / "a.wav"
    with wave.open(str(src), "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        w.writeframes(b"\0\0" * 16000 * 100)
    pieces = sp.pack(src, tmp_path / "b.wav", frames((10, 12), (12.5, 13), (40, 40.06), (80, 81)))
    assert [(round(p.src, 1), round(p.length, 1)) for p in pieces] == [(9.7, 3.6), (79.7, 1.6)]
    with wave.open(str(tmp_path / "b.wav")) as f:
        assert f.getnframes() / 16000 < 7


def test_timestamps_return_and_segment_split_between_pieces():
    pieces = [sp.Piece(10, 0, 3), sp.Piece(80, 3.5, 2)]
    seg = Segment(0, 5, "Первая фраза. Вторая.", words=[
        Word(0.5, 1, "Первая"), Word(1, 1.5, "фраза"), Word(4, 4.5, "Вторая")])
    out = sp.unpack([seg], pieces)
    assert [(s.start, s.text) for s in out] == [(10.5, "Первая фраза."), (80.5, "Вторая.")]


def test_swallowed_speech_found_even_under_stretched_fake_words():
    ok = Segment(0, 3, "а б в", words=[Word(i, i + 0.9, "а") for i in range(3)])
    fake = Segment(3, 30, "80 20", words=[Word(3, 15, "80"), Word(15, 30, "20")])
    holes = sp.find_holes([ok, fake], frames((0, 30)))
    assert holes and holes[0][0] < 5.5 and holes[-1][1] > 29
    assert sp.find_holes([ok], frames((0, 3))) == []


def test_hole_filled_only_when_it_adds_words():
    old = [Segment(0, 1, "было", words=[Word(0, 1, "было")]),
           Segment(5, 9, "80 20", words=[Word(5, 6, "80"), Word(8, 9, "20")])]
    new = [Segment(5, 9, "настоящая длинная фраза")]
    assert [s.text for s in sp.fill_hole(old, (4, 10), new)] == ["было", "настоящая длинная фраза"]
    assert sp.fill_hole(old, (4, 10), [Segment(5, 6, "да")]) == old


def test_prompt_repeated_by_model_is_dropped():
    segs = [Segment(0, 1, "АБК, СНТ, ЭСФ."), Segment(1, 2, "По АБК всё оплатили")]
    assert sp.drop_prompt_echo(segs, "Обсуждаем документы: АБК, СНТ, ЭСФ.") == segs[1:]
    assert sp.drop_prompt_echo(segs, "") == segs


def test_wordless_segment_does_not_hide_swallowed_speech():
    segs = [Segment(0, 1, "да", words=[Word(0, 1, "да")]), Segment(2, 20, "20")]
    assert sp.find_holes(segs, frames((0, 20)))

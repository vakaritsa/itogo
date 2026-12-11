import pytest

from transcriber import vocab
from transcriber.capture.session import Session
from transcriber.transcribe import Segment, Word

WILLOW = [{"term": "ВЕКТОР ТЭК", "heard": ["vektortech"]}, {"term": "Тимур"},
          {"term": "ОПИ", "heard": ["АПИ"]}, {"term": "Айгерим", "heard": ["Айгирим"]},
          {"term": "API", "heard": ["ОПИ"]}, {"term": "АБК", "heard": ["а бэ ка"]}]


def test_single_pass_never_chains_replacements():
    fix = vocab.Replacer(vocab.check(WILLOW))
    assert fix("Про АПИ и ОПИ спросил Айгирим") == "Про ОПИ и API спросил Айгерим"


def test_whole_words_any_case_yo_and_spaces():
    fix = vocab.Replacer(vocab.check([{"term": "Айгерим", "heard": ["Айгирим"]},
                                      {"term": "АБК", "heard": ["а бэ ка"]},
                                      {"term": "Пётр", "heard": ["Петер"]}]))
    assert fix("айгирим, АЙГИРИМ и Айгиримский") == "Айгерим, Айгерим и Айгиримский"
    assert fix("здание а  бэ\nка готово") == "здание АБК готово"
    assert fix("Пётр и Пётер") == "Пётр и Пётр"


def test_longest_variant_wins():
    fix = vocab.Replacer(vocab.check([{"term": "ВЕКТОР", "heard": ["вектр"]},
                                      {"term": "ВЕКТОР ТЭК", "heard": ["вектр тэк"]}]))
    assert fix("вектр тэк и вектр") == "ВЕКТОР ТЭК и ВЕКТОР"


def test_one_spelling_cannot_lead_to_two_words():
    with pytest.raises(vocab.VocabError):
        vocab.check([{"term": "А", "heard": ["x"]}, {"term": "Б", "heard": ["X"]}])


def test_same_term_twice_is_merged_and_chains_reported():
    out = vocab.check([{"term": "Айгерим", "heard": ["Айгирим"]}, {"term": "айгерим", "heard": ["Айгырым"]}])
    assert out == [{"term": "Айгерим", "heard": ["Айгирим", "Айгырым"]}]
    assert vocab.chains(vocab.check(WILLOW)) == {"ОПИ": "API"}


def test_import_lines_with_arrows_and_commas():
    got = vocab.parse_import("ВЕКТОР ТЭК\nvektortech → ВЕКТОР ТЭК\n- Айгирим, Айгырым -> Айгерим\n\nkubernetis => Kubernetes")
    assert got == [{"term": "ВЕКТОР ТЭК", "heard": []}, {"term": "ВЕКТОР ТЭК", "heard": ["vektortech"]},
                   {"term": "Айгерим", "heard": ["Айгирим", "Айгырым"]}, {"term": "Kubernetes", "heard": ["kubernetis"]}]
    assert vocab.check(got)[0] == {"term": "ВЕКТОР ТЭК", "heard": ["vektortech"]}


def test_save_load_and_seed_from_old_keyterms(tmp_path):
    p = tmp_path / "d.json"
    assert vocab.load(p, seed=["АБК"]) == [{"term": "АБК", "heard": []}]
    vocab.save(WILLOW[:2], p)
    assert vocab.load(p, seed=["АБК"])[0]["term"] == "ВЕКТОР ТЭК"
    assert not (tmp_path / "d.tmp").exists()


def test_hints_respect_deepgram_limits_and_prompt_fits():
    many = [{"term": f"Термин{i}"} for i in range(150)]
    assert len(vocab.hints(vocab.check(many))) == 100
    assert sum(map(len, vocab.hints(vocab.check(many), chars=50))) <= 50
    p = vocab.prompt("Созвон про поставки.", [e["term"] for e in many])
    assert p.startswith("Созвон про поставки. Термин0, Термин1") and len(p) <= vocab.PROMPT_CHARS
    assert vocab.prompt("", []) == ""


def test_hole_reask_goes_without_dictionary(tmp_path):
    vocab.save([{"term": "АБК"}])

    class C:
        stt_prompt, keyterms = "", []
    c = C()
    assert vocab.stt_prompt(c) == "АБК."
    c.use_dictionary = False
    assert vocab.stt_prompt(c) == "" and vocab.keyterms(c) == []


def test_glossary_tells_ai_the_wrong_forms():
    assert vocab.glossary(vocab.check(WILLOW))[3] == "Айгерим (не «Айгирим»)"


def test_worker_fixes_lines_once_before_render(tmp_path):
    import wave
    from datetime import datetime

    from transcriber.worker import process_session

    vocab.save([{"term": "ОПИ", "heard": ["АПИ"]}, {"term": "API", "heard": ["ОПИ"]}])
    s = Session.create(tmp_path / "pending", datetime(2026, 12, 10, 10, 0), "Zoom")
    for w in (s.mic_wav, s.sys_wav):
        with wave.open(str(w), "wb") as f:
            f.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            f.writeframes(b"\0\0" * 16000)
    s.finish(duration_sec=1)

    class AO:
        privacy_mode, audio_retention_days, output_dir = False, 0, str(tmp_path)
        root, pending_dir, archive_dir = tmp_path, tmp_path / "pending", tmp_path / "a"

    class Cfg:
        always_on, language = AO(), "ru"

    out = process_session(
        s, Cfg(), stt_fn=lambda p, c: ([Segment(0, 1, "Про АПИ и ОПИ",
                                                words=[Word(0, .5, "Про"), Word(.5, 1, "АПИ")])], "groq"),
        diarize_fn=lambda p, c: [], to_opus_fn=lambda a, b: b, voiced_fn=lambda p: 30.0,
        diarized_fn=lambda p, c: None)
    assert "Про ОПИ и API" in out.read_text(encoding="utf-8")


def test_dictionary_api_saves_rejects_conflicts_and_imports(tmp_path):
    from tests.test_titles_share_keys import client

    c, _ = client(tmp_path)
    assert c.get("/api/dictionary").json()["entries"] == []
    r = c.post("/api/dictionary", json={"entries": [{"term": "Айгерим", "heard": ["Айгирим"]}]})
    assert r.status_code == 200 and r.json()["deepgram"]["used"] == 1
    bad = c.post("/api/dictionary", json={"entries": [{"term": "А", "heard": ["x"]},
                                                      {"term": "Б", "heard": ["x"]}]})
    assert bad.status_code == 400 and "двум словам" in bad.json()["detail"]
    r = c.post("/api/dictionary/import", json={"text": "vektortech → ВЕКТОР ТЭК\nАйгырым -> Айгерим"})
    assert r.json()["added"] == 1
    assert r.json()["entries"][0] == {"term": "Айгерим", "heard": ["Айгирим", "Айгырым"]}
    page = c.get("/").text
    assert 'id="dict-btn"' in page and "Научите Itogo словам" in page


def test_old_keyterms_ignored_once_dictionary_exists():
    class C:
        stt_prompt, keyterms = "", ["СКБ", "СНТ"]
    assert vocab.keyterms(C()) == ["СКБ", "СНТ"]           # словаря ещё нет
    vocab.save([{"term": "ЭСКБ", "heard": ["СКБ"]}, {"term": "СНТ"}])
    assert vocab.keyterms(C()) == ["ЭСКБ", "СНТ"]

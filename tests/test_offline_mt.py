import hashlib
import io
import threading
import time
import zipfile

import pytest

from transcriber import offline_mt as mt
from transcriber.atomic import move
from transcriber.config import Config


def package(names=mt.FILES, extra=()):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n in names:
            z.writestr(f"translate/{'model/' if n != 'sentencepiece.model' else ''}{n}", n)
        for n in extra:
            z.writestr(n, "evil")
    return buf.getvalue()


@pytest.fixture
def place(tmp_path, monkeypatch):
    monkeypatch.setattr(mt, "FOLDER", tmp_path / "models" / "en_ru")
    monkeypatch.setattr(mt, "_job", {"state": "idle", "percent": 0, "error": ""})
    return tmp_path


def fetch(monkeypatch, data, sha=None):
    monkeypatch.setattr(mt, "SIZE", len(data))
    monkeypatch.setattr(mt, "SHA256", sha or hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(mt.install, "__defaults__", (None, mt.SHA256))
    asked = []

    def opener(request, *, timeout, cloud_proxy):
        asked.append(request.full_url)
        return io.BytesIO(data)
    mt.download(Config(), opener)
    end = time.monotonic() + 15
    while mt.status()["state"] == "loading" and time.monotonic() < end:
        time.sleep(0.01)
    return asked


def test_download_checks_and_takes_only_known_files(place, monkeypatch):
    assert fetch(monkeypatch, package(extra=["../../evil.py", "translate/stanza/ewt.pt"])) == [mt.URL]
    assert mt.installed() and mt.status()["percent"] == 100
    assert {p.name for p in place.rglob("*") if p.is_file()} == set(mt.FILES)
    assert fetch(monkeypatch, package()) == []                       # второй раз не качаем


@pytest.mark.parametrize("data, sha", [(package(), "0" * 64), (package(mt.FILES[:2]), None), (b"html", None)])
def test_wrong_file_is_not_installed(place, monkeypatch, data, sha):
    fetch(monkeypatch, data, sha)
    assert not mt.installed() and mt.status()["state"] == "failed" and mt.status()["error"]
    assert not [p for p in place.rglob("*") if p.is_file()]


def test_folder_held_by_antivirus_is_moved_a_bit_later(tmp_path):
    (tmp_path / "a").mkdir()
    held = open(tmp_path / "a" / "f", "wb")
    threading.Timer(.4, held.close).start()
    move(tmp_path / "a", tmp_path / "b")
    assert (tmp_path / "b" / "f").is_file()


def test_sentences_and_long_speech():
    assert mt.sentences("Yes. We agree! But why? ok then") == ["Yes.", "We agree!", "But why? ok then"]
    parts = mt.sentences("word " * 400)
    assert max(map(len, parts)) <= mt.MAX_CHARS and " ".join(parts).split() == ["word"] * 400


def test_terms_change_only_what_stayed_latin():
    terms = mt.parse_terms("ESP = УЭЦН\nмусор\n = x\nVSD=ЧРП")
    assert terms == [("ESP", "УЭЦН"), ("VSD", "ЧРП")]
    got = mt.translate(["One. Two.", ""], terms, run=lambda s: [x.replace("One", "ESP и ESPRESSO") for x in s])
    assert got == ["УЭЦН и ESPRESSO. Two.", ""]


def test_engine_opens_model_in_a_cyrillic_folder(tmp_path, monkeypatch):
    """Папка пользователя «Иван»: sentencepiece сам такой путь на Windows не открывает."""
    import ctranslate2
    import sentencepiece

    folder = tmp_path / "Иван" / "en_ru"
    folder.mkdir(parents=True)
    model = io.BytesIO()
    sentencepiece.SentencePieceTrainer.train(sentence_iterator=iter(["hello world"] * 20), model_writer=model,
                                             vocab_size=12, hard_vocab_limit=False, minloglevel=2)
    (folder / "sentencepiece.model").write_bytes(model.getvalue())
    monkeypatch.setattr(ctranslate2, "Translator", lambda *a, **k: None)
    pieces = mt._Engine(folder).pieces
    assert pieces.decode(pieces.encode("hello world", out_type=str)) == "hello world"

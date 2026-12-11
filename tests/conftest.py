import pytest


@pytest.fixture(autouse=True)
def _own_dictionary(tmp_path_factory, monkeypatch):
    """Тесты не читают и не пишут словарь владельца."""
    from transcriber import vocab

    monkeypatch.setattr(vocab, "STORE", tmp_path_factory.mktemp("vocab") / "dictionary.json")

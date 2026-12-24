import pytest


@pytest.fixture(autouse=True)
def _own_dictionary(tmp_path_factory, monkeypatch):
    """Тесты не читают и не пишут словарь владельца."""
    from transcriber import vocab

    monkeypatch.setattr(vocab, "STORE", tmp_path_factory.mktemp("vocab") / "dictionary.json")


@pytest.fixture(autouse=True)
def _own_models(tmp_path_factory, monkeypatch):
    """Тесты не зависят от моделей, которые владелец скачал в свою программу."""
    from transcriber import offline_mt

    monkeypatch.setattr(offline_mt, "FOLDER", tmp_path_factory.mktemp("models") / offline_mt.FOLDER.name)

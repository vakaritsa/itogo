import json
import os
import subprocess

import pytest

from transcriber import config


@pytest.mark.skipif(os.name != "nt", reason="Windows shortcuts")
def test_setup_before_shortcuts_are_replaced(tmp_path, monkeypatch):
    old = tmp_path / "Прежняя версия"
    old.mkdir()
    data = {"always_on": {"output_dir": "Записи"}, "other": 1}
    (old / "config.json").write_text(json.dumps(data))
    result = subprocess.CompletedProcess([], 0, stdout=(
        str(old / "Transcribator.exe") + "\r\n").encode())
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: result)
    profile = tmp_path / "profile"
    monkeypatch.setattr(config, "PROFILE", profile)
    config.prepare_profile()
    path = profile / "config.json"
    assert config.load_config(path).always_on.root == old / "Записи"
    assert json.loads(path.read_text(encoding="utf-8"))["other"] == 1


def test_new_user(tmp_path):
    profile = tmp_path / "profile"
    config.migrate_profile(profile, [])
    assert profile.is_dir()
    assert config.load_config(profile / "config.json") == config.Config(ui_language="ru")


def test_update_from_another_directory(tmp_path):
    old = tmp_path / "Прежняя версия"
    old.mkdir()
    journal = tmp_path / "Записи"
    journal.mkdir()
    cfg = config.Config(ui_language="ru", groq_api_key="test", deepgram_api_key="test2", hf_token="test3")
    cfg.always_on.output_dir = str(journal)
    config.save_config(cfg, old / "config.json")
    for name in ("voices.json", "dictionary.json", "series.json"):
        (old / name).write_text('{"a": []}')
    (old / "extra.json").write_text("{}")
    profile = tmp_path / "local" / "profile"
    config.migrate_profile(profile, [tmp_path / "empty", old])
    assert config.load_config(profile / "config.json") == cfg
    for name in ("config.json", "voices.json", "dictionary.json", "series.json"):
        assert (profile / name).read_bytes() == (old / name).read_bytes()
    assert not (profile / "extra.json").exists()
    cfg.groq_api_key = ""
    config.save_config(cfg, profile / "config.json")
    (profile / "voices.json").unlink()
    config.migrate_profile(profile, [old])
    assert not config.load_config(profile / "config.json").groq_api_key
    assert not (profile / "voices.json").exists()


def test_broken_profile_never_becomes_a_clean_install(tmp_path):
    old = tmp_path / "old"
    old.mkdir()
    (old / "config.json").write_text("{")
    profile = tmp_path / "profile"
    with pytest.raises(ValueError):
        config.migrate_profile(profile, [old])
    assert not profile.exists()


def test_fresh_profile_and_legacy_dictionary(tmp_path):
    old = tmp_path / "old"
    old.mkdir()
    (old / "dictionary.json").write_text("{}")
    profile = tmp_path / "profile"
    config.migrate_profile(profile, [old])
    assert (profile / "dictionary.json").is_file()
    assert config.load_config(profile / "config.json") == config.Config(ui_language="ru")

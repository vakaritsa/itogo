import json
from pathlib import Path
from transcriber.config import load_config


def test_always_on_defaults(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"language": "ru"}), encoding="utf-8")
    cfg = load_config(p)
    assert cfg.always_on.silence_timeout_sec == 30
    assert cfg.always_on.min_segment_sec == 20
    assert cfg.always_on.audio_retention_days == 30


def test_always_on_reads_values(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({
        "groq_api_key": "gsk_test",
        "always_on": {"output_dir": "D:\\\\Транскрипты", "silence_timeout_sec": 12},
    }, ensure_ascii=False), encoding="utf-8")
    cfg = load_config(p)
    assert cfg.always_on.silence_timeout_sec == 12
    assert cfg.groq_api_key == "gsk_test"


def test_pending_dir_is_under_output(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"always_on": {"output_dir": str(tmp_path / "out")}}),
                 encoding="utf-8")
    cfg = load_config(p)
    assert cfg.always_on.pending_dir.name == "pending"
    assert cfg.always_on.pending_dir.parent == tmp_path / "out"


def test_auto_record_off_and_meeting_detection_on_by_default(tmp_path):
    p = tmp_path / "config.json"
    p.write_text("{}", encoding="utf-8")
    ao = load_config(p).always_on
    assert ao.auto_record is False
    assert ao.detect_meetings is True
    assert ao.manual_silence_stop_min == 10


def test_old_config_with_retired_fields_still_loads(tmp_path):
    """Старый config.json с удалёнными полями не должен ронять запуск."""
    p = tmp_path / "config.json"
    p.write_text(json.dumps({
        "output_dir": "alongside",
        "always_on": {"enabled": True, "app_blocklist": ["Spotify.exe"]},
    }), encoding="utf-8")
    cfg = load_config(p)
    assert not hasattr(cfg.always_on, "enabled")
    assert cfg.always_on.silence_timeout_sec == 30

from transcriber.journal import parse_frontmatter, list_entries, read_entry


SAMPLE = """---
date: 2026-07-24 01:00
duration: 29s
source_app: Zoom
participants: ["[[Вы]]", "[[Спикер 1]]"]
project:
tags: [встреча]
engine: groq
---

**Вы** (0:00)

Привет.
"""


def test_parse_frontmatter_reads_fields():
    fm = parse_frontmatter(SAMPLE)
    assert fm["date"] == "2026-07-24 01:00"
    assert fm["duration"] == "29s"
    assert fm["source_app"] == "Zoom"
    assert fm["participants"] == ["Вы", "Спикер 1"]


def test_parse_frontmatter_handles_empty_fields():
    fm = parse_frontmatter(SAMPLE)
    assert fm["source_app"] == "Zoom"
    text = SAMPLE.replace("source_app: Zoom", "source_app: ")
    assert parse_frontmatter(text)["source_app"] == ""


def test_list_entries_newest_first(tmp_path):
    (tmp_path / "2026-07").mkdir()
    (tmp_path / "2026-07" / "2026-07-24 01-00 Zoom.md").write_text(SAMPLE, encoding="utf-8")
    older = SAMPLE.replace("2026-07-24 01:00", "2026-07-20 09:00")
    (tmp_path / "2026-07" / "2026-07-20 09-00.md").write_text(older, encoding="utf-8")
    entries = list_entries(tmp_path)
    assert [e["date"] for e in entries] == ["2026-07-24 01:00", "2026-07-20 09:00"]
    assert entries[0]["name"] == "2026-07-24 01-00 Zoom"
    assert entries[0]["participants"] == ["Вы", "Спикер 1"]
    assert entries[0]["rel"] == "2026-07/2026-07-24 01-00 Zoom.md"


def test_list_entries_empty_when_no_dir(tmp_path):
    assert list_entries(tmp_path / "нет") == []


def test_read_entry_returns_text(tmp_path):
    d = tmp_path / "2026-07"
    d.mkdir()
    (d / "rec.md").write_text(SAMPLE, encoding="utf-8")
    assert "Привет." in read_entry(tmp_path, "2026-07/rec.md")


def test_read_entry_rejects_path_escape(tmp_path):
    """Защита от выхода за пределы папки вывода."""
    assert read_entry(tmp_path, "../secret.md") is None
    assert read_entry(tmp_path, "/etc/passwd") is None

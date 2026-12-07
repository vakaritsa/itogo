from datetime import datetime

from transcriber.merge import Line
from transcriber.store.obsidian import render, target_path


def test_frontmatter_and_body():
    md = render(
        lines=[Line(0.0, 5.0, "MIC", "Здравствуйте"),
               Line(5.0, 9.0, "SPEAKER_00", "Добрый день")],
        started=datetime(2026, 7, 22, 14, 30),
        duration_sec=2820,
        source_app="Zoom",
        engine="groq",
    )
    assert md.startswith("---\n")
    assert "date: 2026-07-22 14:30" in md
    assert "duration: 47m" in md
    assert "source_app: Zoom" in md
    assert 'participants: ["[[Вы]]", "[[Спикер 1]]"]' in md
    assert "project:" in md
    assert "**Вы** (0:00)" in md
    assert "**Спикер 1** (0:05)" in md


def test_mic_track_is_always_you():
    md = render(lines=[Line(0.0, 2.0, "MIC", "моя реплика")],
                started=datetime(2026, 7, 22, 9, 0), duration_sec=120,
                source_app=None, engine="groq")
    assert "**Вы** (0:00)" in md
    assert 'participants: ["[[Вы]]"]' in md


def test_duration_formats_readably():
    """Короткая запись не должна показываться как 0m."""
    short = render(lines=[Line(0.0, 2.0, "MIC", "ага")],
                   started=datetime(2026, 7, 22, 9, 0), duration_sec=29.6,
                   source_app=None, engine="groq")
    assert "duration: 29s" in short

    long = render(lines=[Line(0.0, 2.0, "MIC", "ага")],
                  started=datetime(2026, 7, 22, 9, 0), duration_sec=3773,
                  source_app=None, engine="groq")
    assert "duration: 1h 02m" in long


def test_target_path_groups_by_month(tmp_path):
    p = target_path(tmp_path, datetime(2026, 7, 22, 14, 30), "Zoom")
    assert p.parent.name == "2026-07"
    assert p.name == "2026-07-22 14-30 Zoom.md"


def test_target_path_without_app(tmp_path):
    p = target_path(tmp_path, datetime(2026, 7, 22, 14, 30), None)
    assert p.name == "2026-07-22 14-30.md"


def test_target_path_avoids_collision(tmp_path):
    d = tmp_path / "2026-07"
    d.mkdir(parents=True)
    (d / "2026-07-22 14-30 Zoom.md").write_text("x", encoding="utf-8")
    p = target_path(tmp_path, datetime(2026, 7, 22, 14, 30), "Zoom")
    assert p.name == "2026-07-22 14-30 Zoom (2).md"


def test_empty_recording_explains_itself():
    from datetime import datetime
    from transcriber.store.obsidian import render
    md = render([], started=datetime(2026, 12, 3, 9, 0), duration_sec=5,
                source_app=None, engine="none")
    assert "Речь не распознана" in md

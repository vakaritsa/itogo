"""Стартовая страница, свои файлы и вкладки встречи."""
import re
from pathlib import Path

import transcriber.importer as importer
from tests.test_webapi import client

T = Path(__file__).parents[1] / "transcriber" / "templates"
JS = (T / "panel.js").read_text(encoding="utf-8")


def test_start_page_does_not_open_a_meeting():
    home = JS[JS.index("async function home("):JS.index("async function loadEntries")]
    assert "openEntry(entries[0]" not in home and "auto: true" not in JS
    assert "О чём договорились" in home and "Последние диктовки" in home and "Ваши задачи" not in home


def test_own_file_is_on_the_start_page_and_takes_several():
    page = (T / "panel.html").read_text(encoding="utf-8")
    assert "tile('file'" in JS and re.search(r'id="import-file" multiple', page)


def test_home_shows_decisions_with_figures_first(tmp_path):
    c, state = client(tmp_path)
    folder = Path(state.cfg.always_on.root) / "2026-12"
    folder.mkdir(parents=True, exist_ok=True)
    head = "---\ntitle: Т\ndate: 2026-12-0{} 10:00\n---\n\n"
    (folder / "a.md").write_text(head.format(1) + "## Решения\n- Созвонимся позже\n- Пришлём образец\n- Скидка 10 %\n", encoding="utf-8")
    (folder / "b.md").write_text(head.format(2) + "## Кратко\n- Только суть\n", encoding="utf-8")
    agreed = c.get("/api/home").json()["agreed"]
    assert [x["line"] for x in agreed] == ["Скидка 10 %", "Созвонимся позже"]
    assert agreed[0]["figures"] and not agreed[1]["figures"]


def test_private_project_is_not_suggested_for_a_cloud_question(tmp_path):
    c, state = client(tmp_path)
    folder = Path(state.cfg.always_on.root) / "2026-12"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "a.md").write_text("---\ntitle: А\ndate: 2026-12-01 10:00\nproject: Открытый\n---\n", encoding="utf-8")
    (folder / "b.md").write_text("---\ntitle: Б\ndate: 2026-12-02 10:00\nprivate: true\nproject: Тайный\n---\n\n## Решения\n- Цена 5 000 долларов\n", encoding="utf-8")
    assert c.get("/api/home").json() == {"agreed": [], "project": "Открытый"}


def test_side_width_is_remembered_within_limits(tmp_path, monkeypatch):
    from transcriber import settings
    monkeypatch.setattr(settings, "save_config", lambda cfg: None)
    c, state = client(tmp_path)
    assert c.post("/api/settings", json={"side_width": 420, "side_folded": True}).status_code == 200
    page = c.get("/").text
    assert "--side-w:420px" in page and 'class="folded"' in page
    assert c.post("/api/settings", json={"side_width": 5}).status_code == 400
    assert state.cfg.side_width == 420


def test_summary_and_talk_do_not_share_the_width():
    css = (T / "panel.css").read_text(encoding="utf-8")
    assert ".cols.two" not in css and "function showPart" in JS


def test_bad_file_is_named_and_ffmpeg_text_is_not_shown(tmp_path, monkeypatch):
    def broken(src, dst):
        raise RuntimeError("ffmpeg: Invalid data found when processing input")

    monkeypatch.setattr(importer, "to_wav16k", broken)
    c, _ = client(tmp_path)
    r = c.post("/api/import", files={"file": ("отчёт.pdf", b"x", "application/pdf")})
    assert r.status_code == 400
    assert "отчёт.pdf" in r.json()["detail"] and "ffmpeg" not in r.json()["detail"]

"""1.10: порядок в окне, вкладки настроек, знакомство."""
import re
from pathlib import Path

from tests.test_webapi import client
from transcriber import settings

T = Path(settings.__file__).parent / "templates"


def test_every_id_used_by_scripts_exists_once(tmp_path):
    c, _ = client(tmp_path)
    page = c.get("/").text
    markup = page.split("<script>")[0]
    ids = re.findall(r'\bid="([\w-]+)"', markup)
    assert len(ids) == len(set(ids))
    js = (T / "panel.js").read_text(encoding="utf-8") + (T / "tour.js").read_text(encoding="utf-8")
    # обработчики на верхнем уровне падают вместе со всем окном, если кнопки нет в разметке
    for name in re.findall(r"^\$\('([\w-]+)'\)\.on\w+ =", js, re.M):
        assert name in ids, name


def test_every_setting_has_a_tab():
    js = (T / "panel.js").read_text(encoding="utf-8")
    body = js[js.index("const OPTS = ["):js.index("const keyHtml")]
    tabs = set(re.findall(r"\['(\w+)', '", js[js.index("const SET_TABS"):js.index("let setTab")]))
    assert set(re.findall(r"', null, '(\w+)'\]", body)) <= tabs
    shown = set(re.findall(r"^  \['(\w+)', '", body, re.M))
    # прокси, код доступа, выбор модели и приватность — свои блоки в «Доступах»
    assert set(settings.FIELDS) - shown == {"cloud_proxy", "relay_code", "use_relay", "seen_hints", "side_width", "side_folded", "offline_model", "privacy_mode"}


def test_tour_opens_by_itself_only_once(tmp_path, monkeypatch):
    c, state = client(tmp_path)
    monkeypatch.setattr(settings, "save_config", lambda cfg: None)
    assert "data-tour" in c.get("/").text.split("<svg")[0]
    state.cfg.seen_hints = "dict,tour"
    assert "data-tour" not in c.get("/").text.split("<svg")[0]


def test_tour_buttons_lead_to_known_places():
    places = (T / "tour.js").read_text(encoding="utf-8").split("const PLACES")[1].split("};")[0]
    for go in re.findall(r'data-go="(\w+)"', (T / "_tour.html").read_text(encoding="utf-8")):
        assert f"{go}: " in places


def test_seen_hints_only_grow(tmp_path, monkeypatch):
    c, state = client(tmp_path)
    monkeypatch.setattr(settings, "save_config", lambda cfg: None)
    settings.apply(state, {"seen_hints": "tour"}, save_fn=lambda cfg: None, autostart_fn=lambda: False)
    settings.apply(state, {"seen_hints": "dict"}, save_fn=lambda cfg: None, autostart_fn=lambda: False)
    settings.apply(state, {"seen_hints": "<b>"}, save_fn=lambda cfg: None, autostart_fn=lambda: False)
    assert state.cfg.seen_hints == "dict,tour"

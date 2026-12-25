"""Английский язык: в окнах и сообщениях не осталось русского, а файлы встреч не изменились."""
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from tests.test_webapi import client
from transcriber import config, i18n, settings, share
from transcriber.config import Config, load_config, save_config

T = Path(i18n.__file__).parent / "templates"
CODE = re.compile(r"\$\{[^}]*\}?|\{\{.*?\}\}|\{\}|\|\||&#10;")


@pytest.fixture
def english():
    i18n.use("en")
    yield
    i18n.use("ru")


def test_every_phrase_on_screen_is_translated():
    table = i18n.words()["ui"]
    for page in T.iterdir():
        text = page.read_text(encoding="utf-8")
        missing = [x for x in i18n.fragments(text) if x not in table]
        assert not missing, (page.name, missing[:5])
        assert not i18n.CYR.search(i18n.english_page(text).replace(">Русский<", "").replace("'Русский'", "")), page.name


def test_translation_keeps_code_and_quotes():
    for key, value in i18n.words()["ui"].items():
        assert CODE.findall(key) == CODE.findall(value), key
        assert not re.search(r"['\"`<>]", re.sub(r"\$\{[^}]*\}?", "", value)), key
        assert key.count("\\") == value.count("\\"), key
    for key, value in i18n.words()["app"].items():
        assert key.count("{}") == len(re.findall(r"\{\d?\}", value)), key


@pytest.mark.parametrize("page", ["/", "/toolbar", "/live"])
def test_pages_are_english_and_scripts_still_parse(tmp_path, english, page):
    c, _ = client(tmp_path)
    text = c.get(page).text
    assert 'lang="en"' in text and len(re.findall("[А-Яа-яЁё]+", text)) <= 1        # «Русский» в выборе языка
    script = "\n".join(re.findall(r"<script>(.*?)</script>", text, re.S))
    file = tmp_path / "page.js"
    file.write_text(script, encoding="utf-8")
    try:
        done = subprocess.run(["node", "--check", str(file)], capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        pytest.skip("нет node")
    assert done.returncode == 0, done.stderr[:500]


def test_russian_pages_are_untouched(tmp_path):
    c, _ = client(tmp_path)
    assert "Записать встречу" in c.get("/").text and 'lang="ru"' in c.get("/").text


def test_messages(english):
    assert i18n.tr("Новой версии нет.") == i18n.words()["app"]["Новой версии нет."]
    text = i18n.tr("Мало места на диске: нужно 635 МБ, свободно 12 МБ.")
    assert "635" in text and "12" in text and not i18n.CYR.search(text)
    assert i18n.tr("My own text") == "My own text"
    both = i18n.tr("Текст не вставлен в поле. Скопируйте его в Itogo: «История», вкладка «Диктовки».")
    assert not i18n.CYR.search(both)


def test_only_named_fields_are_translated(english):
    got = i18n.deep({"error": "Новой версии нет.", "title": "Новой версии нет."}, ("error",))
    assert got["title"] == "Новой версии нет." != got["error"]


def test_error_from_api_is_english(tmp_path, english):
    c, _ = client(tmp_path)
    detail = c.post("/api/update/other", json={}).json()["detail"]
    assert detail and not i18n.CYR.search(detail)
    for path in ("/api/tools", "/api/update"):
        assert not i18n.CYR.search(c.get(path).text), path


MD = ("---\ntitle: \"Cable prices\"\ndate: 2026-12-20 10:00\nduration: 1h 05m\nsource_app: Телемост\nparticipants: [\"[[Вы]]\", \"[[Спикер 2]]\"]\n---\n\n"
      "## Решения\n- Спикер 2 sends the quote\n\n## Задачи\n- [ ] **Вы** — Check it (до: Friday)\n\n## Разговор\n\n**Вы** (0:05)\n\nHello.\n\n**Спикер 2** (0:09)\n\nHi.\n")


def test_shared_text_is_english_but_the_file_is_not_changed(english):
    text = share.as_text(MD, share.PARTS)
    assert not i18n.CYR.search(text), text
    for part in ("Decisions", "Speaker 2 sends the quote", "You — Check it (due: Friday)", "You (0:05): Hello.", "20 December 2026", "Yandex Telemost"):
        assert part in text, part


def test_ai_is_asked_for_english_only_in_english(english):
    assert "in English" in i18n.answer_in("x")
    i18n.use("ru")
    assert i18n.answer_in("x") == "x"


def test_old_settings_stay_russian_and_new_ones_follow_windows(tmp_path, monkeypatch):
    old = tmp_path / "config.json"
    old.write_text(json.dumps({"language": "multi"}), encoding="utf-8")
    monkeypatch.setattr(i18n, "windows_language", lambda: "en")
    assert (load_config(old).ui_language, load_config(old).language) == ("ru", "multi")
    fresh = load_config(tmp_path / "none.json")
    assert (fresh.ui_language, fresh.language) == ("en", "en")


@pytest.mark.parametrize("had, speech", [(False, "en"), (True, "ru")])
def test_choice_from_setup_is_taken_once(tmp_path, had, speech):
    picked, saved = tmp_path / "language.txt", tmp_path / "config.json"
    picked.write_text("en", encoding="utf-8")
    if had:
        save_config(Config(ui_language="ru"), saved)
    cfg = config.seed_language(Config(ui_language="ru", language="ru"), picked, saved, save=lambda c: save_config(c, saved))
    assert (cfg.ui_language, cfg.language) == ("en", speech) and not picked.exists()
    assert load_config(saved).ui_language == "en"


def test_switch_in_settings(tmp_path):
    c, state = client(tmp_path)
    told = []
    state.on_language = lambda: told.append(1)
    try:
        settings.apply(state, {"ui_language": "en"}, save_fn=lambda cfg: None, autostart_fn=lambda: False)
        assert i18n.language() == "en" and told == [1] and 'lang="en"' in c.get("/").text
    finally:
        i18n.use("ru")


def test_new_meeting_file_format_is_the_same_in_both_languages(english):
    from transcriber.merge import Line
    from transcriber.store.obsidian import render

    md = render([Line(0, 1, "MIC", "Hello"), Line(1, 2, "A", "Hi")], datetime(2026, 12, 20, 10, 0), 60, "Zoom", "x")
    assert "**Вы** (0:00)" in md and "**Спикер 1** (0:01)" in md


def test_hidden_lines_stay_hidden_in_english(english):
    hide = re.compile("Спикер 2")
    assert "Hi." not in share.as_text(MD, share.PARTS, hide) and "quote" not in share.as_text(MD, share.PARTS, hide)


def test_words_of_the_person_are_not_translated(english):
    text = i18n.tr("«Вы» уже исправляется на «Решения». Одно написание не может вести к двум словам.")
    assert "Вы" in text and "Решения" in text
    assert "полчаса" not in i18n.tr("ИИ обработал часть записи. Повторю через полчаса.")
    talk = MD.replace("Hello.", "Решения")
    assert "You (0:05): Решения" in share.as_text(talk, share.PARTS)


def test_windows_learn_about_new_language(tmp_path, english):
    c, _ = client(tmp_path)
    assert c.get("/api/state").json()["language"] == "en" == c.get("/api/live").json()["language"]


def test_ai_prompt_names_one_language(english):
    from transcriber.ai.enhance import SUMMARY_PROMPT
    assert "по-русски" not in i18n.answer_in(SUMMARY_PROMPT)

import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from transcriber import share
from transcriber.ai.enhance import enhance_file, raw_path
from transcriber.ai.llm import LLMQuotaExhausted
from transcriber.atomic import lock_for, write_text
from transcriber.journal import parse_frontmatter, rename_everywhere, rename_file, set_title
from transcriber.tasks import check_task, read_tasks

from .test_ai_enhance import MD, _state, fake_clean


@pytest.fixture
def meeting(tmp_path, monkeypatch):
    monkeypatch.setattr("transcriber.ai.enhance.MIN_SUMMARY_CHARS", 0)
    path = tmp_path / "2026-07" / "a.md"
    path.parent.mkdir()
    write_text(path, MD.replace("project:", 'project: "Первый проект"'))
    return path


def _chat(*tasks):
    def run(messages):
        try:
            data = json.loads(messages[-1]["content"])
        except ValueError:
            data = {}
        if "turns" in data:
            return fake_clean(messages)
        return {"summary": ["Поставка на АБК"], "decisions": ["Документы — в понедельник"],
                "tasks": [{"who": "Спикер 1", "what": task, "due": ""} for task in tasks]}
    return run


def test_reorder_rephrase_and_omission_keep_checked_tasks(meeting):
    enhance_file(meeting, _chat("Отправить документы на АБК", "Проверить накладную", "Оплатить счёт 45"))
    text = check_task(check_task(meeting.read_text(encoding="utf-8"), 0, True), 2, True)
    key = read_tasks(text)[0]["key"]
    write_text(meeting, text)

    repeat = _chat("Проверить накладную", "Документы для АБК выслать", "Отправить документы на АБК",
                   "Оплатить счёт 55")
    for _ in range(2):
        enhance_file(meeting, repeat)
        tasks = read_tasks(meeting.read_text(encoding="utf-8"))
        assert [(t["what"], t["done"]) for t in tasks] == [
            ("Проверить накладную", False), ("Отправить документы на АБК", True),
            ("Оплатить счёт 55", False), ("Оплатить счёт 45", True),
        ]
        assert tasks[1]["key"] == key
    updated = check_task(meeting.read_text(encoding="utf-8"), 0, False, key=key)
    assert not read_tasks(updated)[1]["done"]


def test_limit_and_automatic_retry_keep_digest_and_project_clear(meeting, tmp_path):
    enhance_file(meeting, _chat("Отправить документы", "Проверить накладную"))
    before = check_task(meeting.read_text(encoding="utf-8"), 0, True)
    before = before.replace('project: "Первый проект"', "project:")
    write_text(meeting, before)

    def limit(_):
        raise LLMQuotaExhausted("Дневной лимит")

    result = enhance_file(meeting, limit)
    after = meeting.read_text(encoding="utf-8")
    assert result["failed_chunks"] and parse_frontmatter(after)["ai_todo"]
    assert after.split("## Кратко")[1].split("## Разговор")[0] == before.split("## Кратко")[1].split("## Разговор")[0]
    assert read_tasks(after) == read_tasks(before)
    assert parse_frontmatter(after)["project"] == ""

    def retry(path, _chat_client, glossary, **options):
        return enhance_file(path, _chat("Проверить накладную", "Выслать документы"), glossary, **options)

    assert _state(tmp_path).retry_ai(now=1, enhance_fn=retry) == 1
    after = meeting.read_text(encoding="utf-8")
    assert "ai_todo" not in parse_frontmatter(after)
    assert parse_frontmatter(after)["project"] == ""
    assert [t["done"] for t in read_tasks(after)] == [False, True]


def test_changes_during_model_call_are_merged_after_file_move(meeting):
    enhance_file(meeting, _chat("Отправить документы"))
    started, resume = Event(), Event()
    model = _chat("Выслать документы")

    def delayed(messages):
        started.set()
        assert resume.wait(5)
        return model(messages)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(enhance_file, meeting, delayed)
        try:
            assert started.wait(5)
            with lock_for(meeting):
                rename_everywhere(meeting, "Спикер 1", "Анна")
                text = check_task(meeting.read_text(encoding="utf-8"), 0, True)
                text = text.replace('project: "Первый проект"', 'project: "Новый проект"\ntopic: "Поставка"')
                write_text(meeting, set_title(text, "Моя встреча"))
                renamed = rename_file(meeting)
        finally:
            resume.set()
        assert future.result(timeout=5)["path"] == renamed

    assert renamed != meeting and not meeting.exists() and not raw_path(meeting).exists()
    assert "**Анна** (0:20)" in raw_path(renamed).read_text(encoding="utf-8")
    text = renamed.read_text(encoding="utf-8")
    fm = parse_frontmatter(text)
    assert (fm["title"], fm["topic"], fm["project"]) == ("Моя встреча", '"Поставка"', '"Новый проект"')
    assert "**Анна** (0:20)" in text
    tasks = read_tasks(text)
    assert [(t["who"], t["done"]) for t in tasks] == [("Анна", True)]


def test_parser_and_export_use_the_same_task_lines(tmp_path):
    md = ("## Задачи\n- [x] **Анна** — Оплатить счёт (до: пятница)\n"
          "- [ ] Подписать договор\n\n## Разговор\n**Вы** (0:00)\n\n- [ ] Цитата\n")
    done, pending = read_tasks(md)
    assert (done["index"], done["who"], done["what"], done["due"], done["done"]) == (
        0, "Анна", "Оплатить счёт", "пятница", True)
    assert not pending["done"] and pending["index"] == 1
    with pytest.raises(ValueError):
        check_task(md, 2, True)
    with zipfile.ZipFile(share.write_docx(md, ["Задачи"], tmp_path / "tasks.docx")) as doc:
        xml = doc.read("word/document.xml").decode("utf-8")
    assert "☑ Анна — Оплатить счёт" in xml and "☐ Подписать договор" in xml
    assert "• Анна — Оплатить счёт" in share.as_text(md, ["Задачи"])


def test_similar_task_for_another_client_stays_open(meeting):
    enhance_file(meeting, _chat("Отправить коммерческое предложение компании Альфа"))
    write_text(meeting, check_task(meeting.read_text(encoding="utf-8"), 0, True))
    enhance_file(meeting, _chat("Отправить коммерческое предложение компании Бета"))
    tasks = read_tasks(meeting.read_text(encoding="utf-8"))
    assert [(t["what"].split()[-1], t["done"]) for t in tasks] == [("Бета", False), ("Альфа", True)]

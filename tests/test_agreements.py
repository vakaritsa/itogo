import pytest

from transcriber import agreements as ag
from transcriber.tasks import read_tasks, task_line


def meeting(day, *tasks, project="Поставка", people=("Вы", "Анна"), session=None):
    rel = f"2026-12/{day:02d}.md"
    entry = {"rel": rel, "date": f"2026-12-{day:02d} 10:00", "project": project, "title": f"Встреча {day}",
             "session": session or f"s{day}", "participants": list(people)}
    md = "## Задачи\n" + "\n".join(task_line({"who": w, "what": t, "due": d, "done": x})
                                    for w, t, d, x in tasks)
    return entry, [{**t, **{k: entry[k] for k in ("rel", "title", "date", "project")}} for t in read_tasks(md)]


def run(*meetings, store):
    entries, tasks = zip(*meetings)
    return ag.chains([t for group in tasks for t in group], list(entries), store=store)


@pytest.fixture
def store(tmp_path):
    return tmp_path / "links.json"


LETTER = "Отправить авторизационное письмо дистрибьютору"


def test_three_meetings_show_every_change(store):
    got = run(meeting(1, ("Анна", LETTER, "5 декабря", False)),
              meeting(3, ("Анна", "Подготовить авторизационное письмо для дистрибьютора", "10 декабря", False)),
              meeting(8, ("Борис", LETTER, "10 декабря", False)), store=store)
    assert len(got) == 1
    steps = got[0]["steps"]
    assert [s["date"][8:10] for s in steps] == ["01", "03", "08"]
    assert [(c["field"], c["old"], c["new"]) for c in steps[1]["changes"] if c["field"] == "due"] == [
        ("due", "5 декабря", "10 декабря")]
    assert "who" in {c["field"] for c in steps[2]["changes"]}
    assert steps[1]["link"] == "sure" and steps[2]["link"] == "maybe"     # сменился исполнитель — спросить
    assert not got[0]["done"]


@pytest.mark.parametrize("a, b", [
    ("Подписать договор 15-А с заводом", "Подписать договор 16-Б с заводом"),
    ("Отгрузить насосы ЭЦН на склад", "Отгрузить насосы УШГН на склад"),
    ("Оплатить пошлину за станции", "Не оплатить пошлину за станции"),
    ("Подготовить и отправить письмо", "Подготовить и отправить отчёт"),
    ("Уточнить детали вопроса клиента", "Уточнить детали вопроса компании"),
])
def test_different_agreements_are_never_joined(store, a, b):
    assert not run(meeting(1, ("Анна", a, "", False)), meeting(3, ("Анна", b, "", False)), store=store)


def test_silence_is_not_completion_and_tick_is(store):
    first, second = meeting(1, ("Анна", LETTER, "", False)), meeting(3, ("Анна", LETTER, "", False))
    later = meeting(9, ("Анна", "Заказать пропуск водителю", "", False))
    assert not run(first, second, later, store=store)[0]["done"]
    ticked = meeting(3, ("Анна", LETTER, "", True))
    assert run(first, ticked, store=store)[0]["done"]


def test_owner_decides_and_the_answer_survives_rename(store):
    first, second = meeting(1, ("Анна", LETTER, "", False)), meeting(3, ("Борис", LETTER, "", False))
    a, b = (s["id"] for s in run(first, second, store=store)[0]["steps"])
    ag.decide(a, b, True, store)
    entry, tasks = second
    entry["rel"] = "2026-12/новое имя.md"
    for t in tasks:
        t["rel"] = entry["rel"]
    assert run(first, second, store=store)[0]["steps"][1]["link"] == "sure"
    ag.decide(b, a, False, store)                      # передумал: порядок не важен
    assert not run(first, second, store=store)
    store.write_text("{битый", encoding="utf-8")
    assert run(first, second, store=store)[0]["steps"][1]["link"] == "maybe"


def test_unrelated_people_are_only_a_question(store):
    got = run(meeting(1, ("Анна", LETTER, "", False), project="", people=("Вы", "Анна")),
              meeting(3, ("Анна", LETTER, "", False), project="", people=("Вы", "Олег")), store=store)
    assert got[0]["unsure"]


def test_old_story_is_not_continued(store):
    far = meeting(1, ("Анна", LETTER, "", False))
    far[0]["date"] = "2026-10-01 10:00"
    assert not run(far, meeting(9, ("Анна", LETTER, "", False)), store=store)


def test_source_quote_or_honest_nothing():
    md = ("**Анна** (01:05)\n\nДоброе утро.\n\n**Вы** (12:40)\n\n"
          "Давайте я авторизационное письмо дистрибьютору сделаю к пятнице.\n")
    assert ag.source(md, LETTER) == {"who": "Вы", "at": "12:40", "text":
                                     "Давайте я авторизационное письмо дистрибьютору сделаю к пятнице."}
    assert ag.source(md, "Заказать пропуск водителю") is None


def test_api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from transcriber.config import Config
    from transcriber.state import AppState
    from transcriber.webapi import build_app

    monkeypatch.setattr(ag, "STORE", tmp_path / "links.json")
    monkeypatch.setattr("transcriber.series.STORE", tmp_path / "series.json")
    folder = tmp_path / "2026-12"
    folder.mkdir()
    for day in (1, 3):
        (folder / f"{day}.md").write_text(
            f"---\ntitle: День {day}\ndate: 2026-12-0{day} 10:00\nsession: s{day}\nparticipants: [Вы, Анна]\n---\n\n"
            f"## Задачи\n- [ ] **Анна** — {LETTER}\n\n## Разговор\n\n**Анна** (00:0{day})\n\n"
            "Отправлю авторизационное письмо дистрибьютору.\n", encoding="utf-8")
    cfg = Config()
    cfg.always_on.output_dir = str(tmp_path)
    client = TestClient(build_app(AppState(cfg)))
    chain = client.get("/api/agreements").json()["chains"][0]
    assert [s["source"]["at"] for s in chain["steps"]] == ["00:01", "00:03"]
    ids = [s["id"] for s in chain["steps"]]
    assert client.post("/api/agreements/link", json={"a": ids[0], "b": ids[1], "same": False}).status_code == 200
    assert client.get("/api/agreements").json()["chains"] == []
    assert client.post("/api/agreements/link", json={"a": ids[0], "b": 5, "same": "да"}).status_code == 400


@pytest.mark.parametrize("a, b", [("100 рублей", "100 000 рублей"), ("18 станций", "18 станций и 4 насоса")])
def test_other_amount_is_another_agreement(store, a, b):
    assert not run(meeting(1, ("Анна", f"Оплатить доставку оборудования {a}", "", False)),
                   meeting(3, ("Анна", f"Оплатить доставку оборудования {b}", "", False)), store=store)


def test_one_request_filters_guesses_and_owner_stays_the_judge(tmp_path, store, monkeypatch):
    from transcriber.config import Config
    pairs = [(LETTER, "Борис"), ("Заказать пропуск водителю", "Олег")]
    first = meeting(1, *[("Анна", t, "", False) for t, _ in pairs])
    second = meeting(3, *[(who, t, "", False) for t, who in pairs])
    monkeypatch.setattr(ag, "overview", lambda root, st=None: run(first, second, store=st))
    for m in (first, second):
        path = tmp_path / m[0]["rel"]
        path.parent.mkdir(exist_ok=True)
        path.write_text("---\ndate: x\n---\n", encoding="utf-8")
    asked = []

    def chat(messages):
        asked.append(messages[1]["content"])
        letter = 0 if asked[0].index("письмо") < asked[0].index("пропуск") else 1
        return {"pairs": [{"id": letter, "answer": "same"}, {"id": 1 - letter, "answer": "different"},
                          {"id": 9, "answer": "same"}, {"id": True, "answer": "same"}, "мусор"]}
    assert ag.check_guesses(tmp_path, Config(), store, chat) == 2
    left = run(first, second, store=store)
    assert [(c["steps"][1]["link"], c["unsure"]) for c in left] == [("likely", True)]      # решает владелец
    assert ag.check_guesses(tmp_path, Config(), store, chat) == 0 and len(asked) == 1
    ids = [m[1][1] for m in (first, second)]
    a, b = (f"s{day}#{t['key']}" for day, t in zip((1, 3), ids))
    ag.decide(a, b, True, store)                                                           # ИИ ошибся
    assert len(run(first, second, store=store)) == 2


def test_private_meeting_is_not_sent_to_the_filter(tmp_path, store, monkeypatch):
    from transcriber.config import Config
    first, second = meeting(1, ("Анна", LETTER, "", False)), meeting(3, ("Борис", LETTER, "", False))
    monkeypatch.setattr(ag, "overview", lambda root, st=None: run(first, second, store=st))
    for m, extra in ((first, "private: true\n"), (second, "")):
        path = tmp_path / m[0]["rel"]
        path.parent.mkdir(exist_ok=True)
        path.write_text(f"---\ndate: x\n{extra}---\n", encoding="utf-8")
    assert ag.check_guesses(tmp_path, Config(), store, lambda m: pytest.fail("ушло в облако")) == 0


def test_rejected_by_ai_can_be_returned(store):
    first, second = meeting(1, ("Анна", LETTER, "", False)), meeting(3, ("Борис", LETTER, "", False))
    a, b = (s["id"] for s in run(first, second, store=store)[0]["steps"])
    ag._save(store, {}, {ag._pair(a, b): False})
    assert not run(first, second, store=store) and ag.rejected(store) == 1
    ag.restore(store)
    assert run(first, second, store=store) and ag.rejected(store) == 0

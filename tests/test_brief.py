from transcriber import brief


def entry(day, project="Поставка", who=("Вы", "Анна"), month=12):
    return {"rel": f"{month}/{day}.md", "date": f"2026-{month:02d}-{day:02d} 10:00", "title": f"День {day}",
            "project": project, "participants": list(who)}


def task(e, who, what, done=False, index=0):
    return {**{k: e[k] for k in ("rel", "title", "date", "project")}, "who": who, "what": what, "due": "",
            "done": done, "index": index}


def test_open_promises_of_both_sides_and_last_decisions():
    a, b, other, old = entry(1), entry(5, who=("Вы", "Анна", "Борис")), entry(6, "Другое", ("Вы", "Олег")), entry(1, month=9)
    tasks = [task(a, "Вы", "Отправить счёт"), task(b, "Вы", "отправить  счёт"), task(b, "Анна", "Прислать договор"), task(b, "Борис", "Не к Анне"), task(b, "", "Ничья"),
             task(b, "Анна", "Уже сделано", done=True), task(other, "Олег", "Чужое"), task(old, "Анна", "Забытое")]
    md = "---\ntitle: x\n---\n\n## Кратко\n- Обсудили цену\n\n## Решения\n- Скидка пять процентов\n"
    got = brief.build([a, b, other, old], tasks, lambda rel: md, person="Анна")
    assert [t["what"] for t in got["mine"]] == ["отправить  счёт"]              # повтор не дублируем
    assert [t["what"] for t in got["theirs"]] == ["Прислать договор"]
    assert [t["what"] for t in got["nobody"]] == ["Ничья"]
    assert [m["rel"] for m in got["meetings"]] == ["12/5.md", "12/1.md", "9/1.md"] and got["count"] == 3
    assert got["meetings"][0]["decisions"] == ["Скидка пять процентов"]
    assert brief.build([a, b], tasks, lambda rel: None, project="поставка")["count"] == 2


def test_nothing_chosen_shows_nothing_and_unnamed_are_not_people():
    e = entry(1, who=("Вы", "Спикер 2", "Анна"))
    assert brief.build([e], [], lambda rel: None) == {"count": 0, "meetings": [], "mine": [], "theirs": [], "nobody": [], "more": 0,
                                                       "terms": [], "terms_more": 0}
    assert brief.subjects([e]) == {"projects": ["Поставка"], "people": ["Анна"]}

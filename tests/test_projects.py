from transcriber import projects


def journal(*meetings):
    files = {}
    entries = []
    for n, (project, *lines) in enumerate(meetings):
        rel = f"2026-12/{n}.md"
        files[rel] = f"---\ntitle: Созвон\n---\n\n## Кратко\n" + "\n".join("- " + x for x in lines) + (
            "\n\n## Разговор\n\n**Вы** (00:01)\n\nПро Ливию и Ливию говорили.\n")
        entries.append({"rel": rel, "project": project, "participants": ["Вы", "Мадина Сеит"]})
    return entries, files.get


def test_repeated_company_and_country_in_nominative():
    entries, read = journal(("", "Обсудили поставку в Египте для Вектор и визит в Египет"), ("", "Отгрузка в Египет и цены Вектор"),
                            ("", "Другая тема"), ("", "Ещё тема"), ("", "Пятая"), ("", "Шестая"), ("", "Седьмая"))
    assert projects.suggest("2026-12/0.md", entries, read) == ["Египет", "Вектор"]
    assert projects.suggest("2026-12/2.md", entries, read) == []


def test_existing_project_goes_first_and_set_project_is_respected():
    entries, read = journal(("Каспий", "Старт"), ("", "Письмо по Каспию и Вектор"), ("", "Цены Вектор"))
    assert projects.suggest("2026-12/1.md", entries, read)[0] == "Каспий"
    assert projects.suggest("2026-12/0.md", entries, read) == []


def test_people_verbs_and_talk_are_not_projects():
    entries, read = journal(*[("", "Отправить письмо для Мадины и Александра Ивановича") for _ in range(4)])
    assert projects.suggest("2026-12/0.md", entries, read) == []

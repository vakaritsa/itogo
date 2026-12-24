import pytest

from transcriber import figures


def found(text):
    return [(f["figure"], f["kind"]) for f in figures.extract([("Вы", "00:01", text)])]


@pytest.mark.parametrize("text, want", [
    ("Цена 1 200 000 тенге без НДС", [("1 200 000 тенге", "money")]),
    ("Скидка 10% при оплате $48,500 сразу", [("10%", "percent"), ("$48,500", "money")]),
    ("Нужно 18 станций за 45 дней", [("18 станций", "count"), ("45 дней", "time")]),
    ("Труба 73 мм, давление 15,5 МПа", [("73 мм", "size"), ("15,5 МПа", "size")]),
    ("Это 2,5 млн рублей", [("2,5 млн рублей", "money")]),
    ("We need 18 pumps in 6 weeks", [("18 pumps", "count"), ("6 weeks", "time")]),
    ("Договор 15-А, встреча в 15:30, модель ТМС-5, 12.05.2026", []),
    ("Просто 7", []),
])
def test_figures_with_units(text, want):
    assert found(text) == want


def meeting(talk, *summary):
    return ("---\ntitle: x\n---\n\n## Решения\n" + "\n".join("- " + s for s in summary)
            + f"\n\n## Разговор\n\n**Анна** (01:05)\n\n{talk}\n")


@pytest.mark.parametrize("talk, line", [
    ("Берём восемнадцать станций", "Берём 18 станций"),
    ("Это сто двадцать пять тысяч", "Цена 125 000 рублей"),
    ("Полтора миллиона", "Сумма 1,5 млн"),
    ("Полтора миллиона", "Сумма 1 500 000"),
    ("Скидка 10 процентов", "Скидка 10%"),
    ("Да, отправлю", "Спикер 5 отправит файл в Bitrix24"),
])
def test_same_number_said_differently_is_not_a_doubt(talk, line):
    assert not figures.check(meeting(talk, line))["doubts"]


def test_invented_number_is_shown():
    got = figures.check(meeting("Цена двадцать тысяч долларов", "Цена 21 000 долларов", "Срок обсудим"))
    assert got["doubts"] == [{"section": "Решения", "line": "Цена 21 000 долларов", "numbers": ["21 000"]}]


def test_original_text_counts_too():
    raw = "**Анна** (01:05)\n\nцена двадцать одна тысяча\n"
    assert not figures.check(meeting("Цена обычная", "Цена 21 000"), raw)["doubts"]
    assert figures.check(meeting("", ""))["figures"] == []


@pytest.mark.parametrize("talk, line", [("Цена 5 тысяч", "Цена 5 млн"), ("Двадцать пять станций", "20 станций"),
                                        ("Двадцать пять станций", "5 станций")])
def test_part_of_a_number_does_not_confirm_another(talk, line):
    assert figures.check(meeting(talk, line))["doubts"]


def test_long_lines_and_broken_files_do_not_hang_or_crash():
    import time
    began = time.perf_counter()
    for text in ("а" * 20000, "1 " * 8000, "1,1" * 5000, "сто " * 5000, "$ " * 5000):
        figures.check(meeting(text, text))
    assert time.perf_counter() - began < 3
    assert figures.check("---\ntitle: без конца\n**Вы** (00:01)\n\n5 дней\n")["doubts"] == []

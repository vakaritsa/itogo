import json

from transcriber import series, voices
from transcriber.journal import list_entries, parse_frontmatter

from .test_voices import setup
from .test_webapi import Cfg


def meeting(root, day, time, people, extra=""):
    names = ", ".join(f'"[[{p}]]"' for p in people)
    md = (f'---\ntitle: "Тема {day}"\ndate: 2026-12-{day:02d} {time}\nduration: 30m\n'
          f"source_app: Битрикс24\nparticipants: [{names}]\n{extra}---\n\n"
          + "".join(f"**{p}** (0:0{i})\n\nтекст\n\n" for i, p in enumerate(people)))
    f = root / "2026-12" / f"2026-12-{day:02d} {time.replace(':', '-')} Битрикс24 - Тема {day}.md"
    f.parent.mkdir(exist_ok=True)
    f.write_text(md, encoding="utf-8")
    return f


def test_daily_call_is_noticed_named_and_reused(tmp_path, monkeypatch):
    store, crew = tmp_path / "s.json", ["Михаил", "Игорь", "Ольга", "Вы"]
    monkeypatch.setattr(series, "STORE", store)
    for day, t in ((7, "10:07"), (8, "10:00"), (9, "10:01")):
        meeting(tmp_path, day, t, crew)
    meeting(tmp_path, 9, "15:05", ["Спикер 1", "Вы"])
    meeting(tmp_path, 8, "10:30", ["Стас", "Вы"])               # то же время, другие люди
    entries = list_entries(tmp_path)
    today = next(e for e in entries if e["date"] == "2026-12-09 10:01")
    s = series.suggest(today, entries)
    assert (s["time"], s["days"], s["count"]) == ("10:03", "каждый день", 3)
    assert s["people"] == ["Игорь", "Михаил", "Ольга"]
    assert series.suggest(next(e for e in entries if "15:05" in e["date"]), entries) is None

    assert len(series.name(today, entries, "Планёрка", tmp_path)) == 3
    e = {x["date"]: x for x in list_entries(tmp_path)}
    assert (e["2026-12-08 10:00"]["title"], e["2026-12-08 10:00"]["topic"]) == ("Планёрка", "Тема 8")
    assert e["2026-12-08 10:30"]["title"] == "Тема 8"
    assert series.suggest(today, entries) is None

    new = series.after_meeting(meeting(tmp_path, 10, "09:58", ["Михаил", "Ольга", "Вы"]), tmp_path)
    assert parse_frontmatter(new.read_text(encoding="utf-8"))["title"] == "Планёрка"
    assert new.name == "2026-12-10 09-58 Битрикс24 - Планёрка.md"


def test_not_a_habit_can_be_dismissed(tmp_path, monkeypatch):
    monkeypatch.setattr(series, "STORE", tmp_path / "s.json")
    for day in (7, 8, 9):
        meeting(tmp_path, day, "12:00", ["Стас", "Вы"])
    entries = list_entries(tmp_path)
    s = series.suggest(entries[0], entries)
    series.ignore(s["key"])
    assert series.suggest(entries[0], entries) is None


def test_known_voice_is_signed_without_asking(tmp_path, monkeypatch):
    _, f, d = setup(tmp_path, monkeypatch, {"Спикер 1": [1.0, 0.1, 0.0], "Спикер 2": [0.6, 0.7, 0.3]})
    voices.STORE.write_text(json.dumps({"Анна": [[0.95, 0.15, 0.0]], "Иван": [[0.0, 0.1, 1.0]]}),
                            encoding="utf-8")
    from transcriber.state import AppState
    cfg = Cfg(tmp_path)
    cfg.ai_enabled, cfg.groq_api_key = False, ""
    assert AppState(cfg).name_voices(f, analyze_fn=lambda s, p: True) == {"Спикер 1": "Анна"}
    text = f.read_text(encoding="utf-8")
    assert "**Анна** (0:01)" in text and "**Спикер 2** (0:05)" in text   # сомнительного не трогаем


def test_limit_leaves_a_note_and_is_retried(tmp_path):
    from transcriber.state import AppState
    meeting(tmp_path, 9, "17:02", ["Михаил", "Вы"], extra="ai_todo: 1\n")
    st, calls = AppState(Cfg(tmp_path)), []
    st.enhance = lambda path, enhance_fn=None: calls.append(path.name) or True
    assert list_entries(tmp_path)[0]["ai_todo"]
    assert st.retry_ai(now=0, enhance_fn=object()) == 1
    assert st.retry_ai(now=60, enhance_fn=object()) == 0          # не дёргаем Groq каждую минуту
    assert st.retry_ai(now=2000, enhance_fn=object()) == 1 and len(calls) == 2

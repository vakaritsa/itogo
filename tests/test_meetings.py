from transcriber.capture.meetings import MeetingWatcher, classify, detect

ZOOM = r"C:#Users#me#AppData#Roaming#Zoom#bin#Zoom.exe"
TELEMOST = r"C:#Program Files#Yandex#YandexTelemost#YandexTelemost.exe"
CHROME = r"C:#Program Files#Google#Chrome#Application#chrome.exe"
DICTATION = r"C:#Users#me#AppData#Local#Programs#willow-voice#Willow Voice.exe"


def test_known_apps_classified():
    assert classify(ZOOM, []) == "Zoom"
    assert classify(TELEMOST, []) == "Телемост"
    assert classify("MSTeams_8wekyb3d8bbwe", []) == "Teams"


def test_dictation_and_unknown_apps_ignored():
    """Диктовка и прочее, что берёт микрофон, — не созвон."""
    assert classify(DICTATION, []) is None
    assert classify(r"C:#uv-python#python.exe", []) is None


def test_browser_named_by_window_title():
    assert classify(CHROME, ["Почта", "Встреча – Google Meet - Google Chrome"]) \
        == "Google Meet"
    assert classify(CHROME, ["Телемост — Яндекс"]) == "Телемост"
    assert classify(CHROME, ["YouTube"]) == "Браузер"


def test_detect_picks_app_using_microphone():
    assert detect(users_fn=lambda: [DICTATION, ZOOM], titles_fn=lambda: []) == "Zoom"
    assert detect(users_fn=lambda: [], titles_fn=lambda: []) is None


def test_detect_survives_unreadable_registry():
    def boom():
        raise OSError("нет доступа")
    assert detect(users_fn=boom, titles_fn=lambda: []) is None


def test_prompt_offered_when_meeting_starts_and_not_recording():
    w = MeetingWatcher()
    st = w.tick("Zoom", recording=False, now=0)
    assert st["meeting"] == "Zoom"
    assert st["prompt"] == "Zoom"


def test_no_prompt_while_recording():
    w = MeetingWatcher()
    assert w.tick("Zoom", recording=True, now=0)["prompt"] is None


def test_dismissed_prompt_stays_hidden_until_meeting_ends():
    w = MeetingWatcher()
    w.tick("Zoom", recording=False, now=0)
    w.dismiss()
    assert w.tick("Zoom", recording=False, now=5)["prompt"] is None
    w.tick(None, recording=False, now=10)               # созвон кончился
    assert w.tick("Zoom", recording=False, now=20)["prompt"] == "Zoom"


def test_recording_started_from_prompt_stops_after_meeting_ends():
    w = MeetingWatcher(end_grace_sec=60)
    w.tick("Teams", recording=False, now=0)
    w.accepted("Teams")
    assert w.tick("Teams", recording=True, now=10)["should_stop"] is False
    assert w.tick(None, recording=True, now=20)["should_stop"] is False
    assert w.tick(None, recording=True, now=79)["should_stop"] is False
    assert w.tick(None, recording=True, now=81)["should_stop"] is True


def test_short_mic_release_does_not_stop_recording():
    w = MeetingWatcher(end_grace_sec=60)
    w.accepted("Teams")
    w.tick(None, recording=True, now=0)
    w.tick("Teams", recording=True, now=30)              # микрофон вернулся
    assert w.tick(None, recording=True, now=70)["should_stop"] is False


def test_manual_recording_never_auto_stopped():
    """Запись, начатую кнопкой без созвона, по окончании созвона не трогаем."""
    w = MeetingWatcher(end_grace_sec=1)
    assert w.tick(None, recording=True, now=0)["should_stop"] is False
    assert w.tick(None, recording=True, now=100)["should_stop"] is False

def test_detects_call_windows_without_microphone_capture():
    for title, app in [
        ("Zoom Meeting", "Zoom"),
        ("Совещание | Microsoft Teams", "Teams"),
        ("Видеовстреча — Яндекс Телемост", "Телемост"),
        ("Видеозвонок — Битрикс24", "Битрикс24"),
        ("Bitrix Call — Google Chrome", "Битрикс24"),
    ]:
        assert detect(users_fn=lambda: [], titles_fn=lambda: [title]) == app


def test_idle_windows_do_not_trigger_a_prompt():
    assert detect(users_fn=lambda: [], titles_fn=lambda: [
        "Яндекс Телемост — Google Chrome", "Zoom Workplace", "Чат | Microsoft Teams", "Битрикс24",
    ]) is None

def test_open_telemost_offers_recording_even_with_python_on_the_mic():
    users = lambda: [r"C:#uv-python#python.exe"]
    titles = lambda: ["Яндекс Телемост"]
    meeting = detect(users_fn=users, titles_fn=titles)
    assert MeetingWatcher().tick(meeting, recording=False, now=0)["prompt"] == "Телемост"


def test_one_broken_source_does_not_hide_the_other(monkeypatch):
    from transcriber.capture import audio_sessions, meetings

    def boom():
        raise OSError("нет реестра")
    monkeypatch.setattr(meetings, "registry_mic_users", boom)
    monkeypatch.setattr(audio_sessions, "capturing_apps",
                        lambda: [r"C:#Program Files (x86)#Bitrix24#Bitrix24.exe"])
    assert detect(titles_fn=lambda: []) == "Битрикс24"


def test_muted_call_continues_while_app_plays_sound():
    from transcriber.capture.meetings import MeetingDetector

    now = {"call": None, "play": [ZOOM]}
    d = MeetingDetector(lambda: now["call"], lambda: now["play"])
    assert d() is None                    # звук без микрофона созвон не начинает
    now["call"] = "Zoom"
    assert d() == "Zoom"
    now["call"] = None                    # «без звука»
    assert d() == "Zoom"
    now["play"] = [CHROME]
    assert d() is None

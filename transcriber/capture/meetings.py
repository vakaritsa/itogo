"""Замечает созвон: какая программа сейчас держит микрофон.

Это надёжнее, чем искать процессы: Teams, Zoom и Битрикс висят в фоне весь
день, а микрофон берут только на звонке. Источника два: аудиосессии Windows
(audio_sessions) и учёт доступа к микрофону в реестре — на новых сборках
Windows он не обновляется, но на старых видит приложения из Store.
Браузерные созвоны распознаются по заголовку окна.
"""
from __future__ import annotations

_CONSENT = (r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager"
            r"\ConsentStore\microphone")

# Подстрока ключа реестра (путь к exe через «#» или имя пакета) → название.
# Только приложения для звонков: диктовка и запись голоса созвоном не считаются.
APPS = [
    ("msteams_", "Teams"),
    ("ms-teams.exe", "Teams"),
    ("#teams.exe", "Teams"),
    ("zoom.exe", "Zoom"),
    ("yandextelemost", "Телемост"),
    ("telegram.exe", "Telegram"),
    ("whatsapp", "WhatsApp"),
    ("bitrix24", "Битрикс24"),
    ("skype", "Skype"),
    ("discord", "Discord"),
    ("ktalk", "Контур.Толк"),
    ("webex", "Webex"),
]

BROWSERS = ("chrome.exe", "msedge.exe", "firefox.exe", "opera.exe",
            "#browser.exe", "comet.exe", "brave.exe", "vivaldi.exe")

# Заголовок окна → название созвона, если микрофон держит браузер.
TITLE_HINTS = [
    ("google meet", "Google Meet"),
    ("meet.google", "Google Meet"),
    ("телемост", "Телемост"),
    ("telemost", "Телемост"),
    ("microsoft teams", "Teams"),
    ("zoom", "Zoom"),
    ("bitrix", "Битрикс24"),
    ("битрикс", "Битрикс24"),
    ("контур.толк", "Контур.Толк"),
    ("jitsi", "Jitsi"),
    ("sberjazz", "SberJazz"),
]

# Без активного микрофона название приложения само по себе не означает звонок.
CALL_TITLES = {
    "Zoom": ("zoom meeting", "zoom webinar", "конференция zoom", "zoom конференция"),
    "Teams": ("microsoft teams meeting", "совещание | microsoft teams",
              "собрание | microsoft teams", "meeting | microsoft teams"),
    "Телемост": ("видеовстреча — яндекс телемост", "видеовстреча в телемосте",
                 "telemost meeting"),
    "Битрикс24": ("bitrix call", "видеозвонок — битрикс24", "видеозвонок в битрикс24"),
}


def mic_users() -> list[str]:
    """Программы, которые держат микрофон прямо сейчас."""
    from .audio_sessions import capturing_apps

    found: list[str] = []
    for source in (capturing_apps, registry_mic_users):
        try:
            found += source()
        except Exception:
            continue                 # второй источник ещё может ответить
    return found


def registry_mic_users() -> list[str]:
    """Ключи реестра программ, которые держат микрофон прямо сейчас."""
    import winreg

    found: list[str] = []

    def walk(path: str) -> None:
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
        except OSError:
            return
        i = 0
        while True:
            try:
                name = winreg.EnumKey(key, i)
            except OSError:
                break
            i += 1
            sub = f"{path}\\{name}"
            if name == "NonPackaged":
                walk(sub)
                continue
            try:
                sk = winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub)
                stop, _ = winreg.QueryValueEx(sk, "LastUsedTimeStop")
                start, _ = winreg.QueryValueEx(sk, "LastUsedTimeStart")
            except OSError:
                continue
            if stop == 0 and start:
                found.append(name)

    walk(_CONSENT)
    return found


def window_titles() -> list[str]:
    """Заголовки видимых окон верхнего уровня."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    titles: list[str] = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                titles.append(buf.value)
        return True

    user32.EnumWindows(proto(cb), 0)
    return titles


def classify(key: str, titles: list[str]) -> str | None:
    k = key.lower()
    for needle, name in APPS:
        if needle in k:
            return name
    if any(b in k for b in BROWSERS):
        for t in titles:
            tl = t.lower()
            for needle, name in TITLE_HINTS:
                if needle in tl:
                    return name
        return "Браузер"
    return None


def detect(users_fn=mic_users, titles_fn=window_titles) -> str | None:
    """Опознаёт звонок или открытое окно Телемоста для предложения записи."""
    try:
        users = users_fn()
    except Exception:
        users = []
    browser = None
    for key in users:
        name = classify(key, [])
        if name == "Браузер":
            browser = key
        elif name:
            return name
    try:
        titles = titles_fn()
    except Exception:
        titles = []
    normalized_titles = [title.casefold().strip() for title in titles]
    for normalized in normalized_titles:
        for app, prefixes in CALL_TITLES.items():
            if normalized.startswith(prefixes):
                return app
    if "яндекс телемост" in normalized_titles:
        # Нативный Телемост использует этот заголовок и до захвата микрофона.
        return "Телемост"
    return classify(browser, titles) if browser else None


class MeetingDetector:
    """detect() с памятью: выключенный микрофон — ещё не конец созвона.

    Программа может отпустить микрофон, когда вы нажали «без звука». Пока она
    при этом играет голоса собеседников, созвон считается идущим.
    """

    def __init__(self, detect_fn=detect, playing_fn=None):
        if playing_fn is None:
            from .audio_sessions import playing_apps as playing_fn
        self._detect, self._playing = detect_fn, playing_fn
        self._last: str | None = None

    def __call__(self) -> str | None:
        found = self._detect()
        # браузер играет что угодно, поэтому по звуку его созвон не продлеваем
        if found is None and self._last and self._last != "Браузер":
            try:
                if any(classify(k, []) == self._last for k in self._playing()):
                    found = self._last
            except Exception:
                pass
        self._last = found
        return found


class MeetingWatcher:
    """Решает, предлагать ли запись и пора ли её закончить.

    Предложение показывается, пока идёт созвон и ничего не пишется. «Нет»
    прячет его до конца этого созвона. Запись, начатая по предложению,
    заканчивается сама, когда созвон отпустил микрофон дольше end_grace_sec.
    """

    def __init__(self, end_grace_sec: float = 60.0):
        self.end_grace_sec = end_grace_sec
        self.meeting: str | None = None
        self._dismissed = False
        self._accepted: str | None = None
        self._absent_since: float | None = None

    def dismiss(self) -> None:
        self._dismissed = True

    def accepted(self, app: str) -> None:
        """Запись начата по предложению — её можно закончить вместе с созвоном."""
        self._accepted = app
        self._absent_since = None

    def release(self) -> None:
        """Определение созвонов выключили: конца созвона не увидим, запись не трогаем."""
        self._accepted = self._absent_since = None

    def tick(self, meeting: str | None, recording: bool, now: float) -> dict:
        if meeting != self.meeting:
            self._dismissed = False
        self.meeting = meeting

        should_stop = False
        if recording and self._accepted is not None:
            if meeting is None:
                if self._absent_since is None:
                    self._absent_since = now
                should_stop = now - self._absent_since > self.end_grace_sec
            else:
                self._absent_since = None
        if not recording:
            self._accepted = None
            self._absent_since = None
        if should_stop:
            self._accepted = None
            self._absent_since = None

        prompt = meeting if (meeting and not recording and not self._dismissed) else None
        return {"meeting": meeting, "prompt": prompt, "should_stop": should_stop}

"""Загрузка и валидация конфигурации."""
from __future__ import annotations

import json
import threading
import os
import subprocess
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, asdict, field
from pathlib import Path

from .atomic import move, write_text

ROOT = Path(__file__).resolve().parent.parent
PROFILE = Path(os.environ["LOCALAPPDATA"]) / "Itogo" / "profile" if os.name == "nt" else ROOT
CONFIG_PATH = PROFILE / "config.json"
PROFILE_FILES = ("config.json", "voices.json", "dictionary.json", "series.json")


def legacy_dirs() -> Iterable[Path]:
    """До замены ярлыков находим старую установку, ZIP или запуск из исходников."""
    import winreg

    script = r"""
    [Console]::OutputEncoding = [Text.Encoding]::UTF8
    $shell = New-Object -ComObject WScript.Shell
    foreach ($folder in 'Startup','Programs','DesktopDirectory') {
        foreach ($name in 'Itogo','Итого','Транскрибатор') {
            $link = Join-Path ([Environment]::GetFolderPath($folder)) "$name.lnk"
            if (Test-Path -LiteralPath $link) { $shell.CreateShortcut($link).TargetPath }
        }
    }
    """
    try:
        result = subprocess.run(
            [str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"),
             "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, timeout=12, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        pass
    else:
        for line in result.stdout.decode("utf-8-sig").splitlines():
            exe = Path(line)
            if exe.is_absolute() and not exe.drive.startswith("\\") and exe.name.lower() in (
                    "itogo.exe", "transcribator.exe"):
                yield exe.parent
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Itogo") as key:
            installed = Path(winreg.QueryValueEx(key, "InstallLocation")[0])
            if installed.is_absolute():
                yield installed
    except FileNotFoundError:
        pass
    yield ROOT
    yield Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Itogo"


def migrate_profile(profile: Path, candidates: Iterable[Path]) -> None:
    """Один источник, без слияния ключей разных копий. Публикуем каталог целиком."""
    if profile.is_dir():
        return
    fallback = None
    for folder in candidates:
        if (folder / "config.json").is_file():
            break
        if fallback is None and any((folder / f).is_file() for f in PROFILE_FILES[1:]):
            fallback = folder
    else:
        folder = fallback
    profile.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=profile.parent) as temp:
        stage = Path(temp)
        if folder:
            for name in PROFILE_FILES:
                src = folder / name
                if src.is_file():
                    content = src.read_bytes()
                    json.loads(content.decode("utf-8"))
                    (stage / name).write_bytes(content)
            staged_config = stage / "config.json"
            cfg = load_config(staged_config)
            if not cfg.always_on.root.is_absolute():
                data = json.loads(staged_config.read_text(encoding="utf-8"))
                data["always_on"]["output_dir"] = str((folder / cfg.always_on.root).resolve())
                staged_config.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            move(stage, profile, 10)
        except FileExistsError:
            if not profile.is_dir():
                raise


def prepare_profile() -> None:
    if os.name == "nt":
        migrate_profile(PROFILE, legacy_dirs())


def default_output_dir() -> str:
    return str(Path.home() / "Documents" / "Itogo")


@dataclass
class AlwaysOn:
    """Настройки постоянной записи встреч."""
    output_dir: str = field(default_factory=lambda: default_output_dir())
    silence_timeout_sec: int = 30      # сколько тишины считать концом встречи
    min_segment_sec: int = 20          # короче — считаем случайным шумом
    audio_retention_days: int = 30      # хранение дорожек в archive, 0 — не сохранять
    privacy_mode: bool = False         # не отправлять в облако
    # Ниже этой громкости кадр не считается речью. Зависит от микрофона и
    # комнаты: замерить своё значение можно через tools/probe_audio.py.
    noise_floor: float = 150.0
    # Включать запись самой по любой речи. По умолчанию выключено: запись
    # начинается кнопкой на панельке или по предложению при созвоне.
    auto_record: bool = False
    # Ручная запись закрывается сама, если столько минут нигде нет речи.
    manual_silence_stop_min: int = 10
    # Столько минут тишины — и панелька спросит, не пора ли остановить.
    silence_ask_min: int = 3
    # Замечать созвон (Teams, Zoom, Телемост…) и предлагать запись.
    detect_meetings: bool = True
    # Начинать запись созвона самой, когда звучат и микрофон, и собеседники.
    auto_record_calls: bool = True
    # Панелька записи: "auto" — только во время записи и созвона,
    # "always" — всегда на экране (крестик прячет до клика по трею).
    toolbar_fold: str = "fast"          # через сколько сворачивается: fast, slow, never
    toolbar_place: str = ""             # «x,y» правого нижнего угла, куда кружок перетащили
    toolbar_mode: str = "always"

    @property
    def root(self) -> Path:
        return Path(self.output_dir)

    @property
    def pending_dir(self) -> Path:
        return self.root / "pending"

    @property
    def archive_dir(self) -> Path:
        return self.root / "archive"


@dataclass
class Config:
    model_size: str = "large-v3"       # large-v3 | medium | small
    ui_language: str = ""                # язык окон и итогов: ru | en; пусто — ещё не выбран
    language: str = "ru"                 # "en" — английский; "multi" — русский и английский вперемешку
    compute_type: str = "int8"          # int8 для CPU
    num_speakers: str = "auto"          # "auto" или число в виде строки
    hf_token: str = ""                   # токен Hugging Face для pyannote
    enable_diarization: bool = True
    groq_api_key: str = ""
    groq_model: str = "whisper-large-v3"
    # Подсказка распознаванию: пример стиля с пунктуацией и термины, которые
    # модель иначе пишет неверно. Не длиннее ~200 слов.
    stt_prompt: str = ""
    # Главный распознаватель:
    #   "deepgram" — Deepgram, затем Groq, затем локальная модель. Без ключа
    #                Deepgram просто пропускается. $200 кредита, дальше ~$0.26/ч;
    #   "pyannote" — сразу Groq (бесплатно), спикеров делит локальный pyannote.
    diarization_engine: str = "deepgram"
    deepgram_api_key: str = ""
    deepgram_model: str = "nova-3"
    keyterms: list[str] = field(default_factory=list)   # термины для Deepgram и ИИ
    # ИИ-обработка готового транскрипта (бесплатные модели Groq): грамотный
    # текст без слов-паразитов и итоги — кратко, решения, задачи.
    dictation_cleanup: bool = True
    dictation_auto_insert: bool = True
    live_terms: str = ""                 # живой перевод: строки «ESP = УЭЦН»
    dictation_format: bool = True        # «новый абзац», списки и оговорки, локально
    dictation_hotkey: str = "ctrl+alt+f9"   # любое сочетание, см. hotkeys.py
    dictation_edit_hotkey: str = ""      # правка выделенного голосом; пусто — выключена
    dictation_english_hotkey: str = ""   # говорить по-русски, вводить по-английски; пусто — выключена
    dictation_phrases: str = ""          # быстрые фразы: строки «моя подпись = С уважением,\\nАнна»
    share_words: str = ""                # свои слова, о которых предупредить перед отправкой
    seen_hints: str = ""                 # показанные подсказки через запятую: tour, dict
    dictation_history: bool = True       # хранить последние диктовки на этом компьютере
    side_width: int = 306                # ширина левого блока главного окна
    side_folded: bool = False
    live_history: bool = True            # хранить текст живого перевода
    dictation_model: str = "whisper-large-v3-turbo"
    # отдельная модель: быстрее, и её лимит не отнимает итоги у встреч
    dictation_ai_model: str = "openai/gpt-oss-20b"
    ai_enabled: bool = True
    ai_summary: bool = True
    voice_names: bool = True             # узнавать собеседников по голосу, локально
    ai_models: list[str] = field(default_factory=lambda: [
        "openai/gpt-oss-120b", "qwen/qwen3.8-27b"])
    offline_fallback: bool = True        # при обрыве связи считать локально
    offline_model: str = "small"         # в офлайне важнее скорость, чем качество
    always_on: AlwaysOn = field(default_factory=AlwaysOn)
    check_updates: bool = True           # раз в сутки спросить GitHub о новой версии
    cloud_proxy: str = ""
    use_relay: bool = False              # к Groq и Deepgram через посредника, см. relay.py
    relay_code: str = ""                 # код доступа, наружу не показывается

    @property
    def speakers(self) -> int | None:
        """num_speakers как int или None (auto)."""
        if isinstance(self.num_speakers, int):
            return self.num_speakers
        s = str(self.num_speakers).strip().lower()
        if s in ("", "auto", "none", "0"):
            return None
        return int(s)

    def resolved_hf_token(self) -> str:
        return self.hf_token or os.environ.get("HF_TOKEN", "")


def load_config(path: Path = CONFIG_PATH) -> Config:
    if path == CONFIG_PATH:
        prepare_profile()
    if not path.exists():
        return first_run(Config())
    data = json.loads(path.read_text(encoding="utf-8"))
    ao_raw = data.pop("always_on", {}) or {}
    known_ao = {f for f in AlwaysOn.__dataclass_fields__}
    ao = AlwaysOn(**{k: v for k, v in ao_raw.items() if k in known_ao})
    known = {f for f in Config.__dataclass_fields__} - {"always_on"}
    cfg = Config(**{k: v for k, v in data.items() if k in known})
    cfg.always_on = ao
    if cfg.ui_language not in ("ru", "en"):
        cfg.ui_language = "ru"               # настройки из времён, когда язык был один
    return cfg


def first_run(cfg: Config) -> Config:
    """Настроек ещё нет: язык берём у Windows, речь на созвонах — на нём же."""
    from .i18n import windows_language

    cfg.ui_language = cfg.language = windows_language()
    return cfg


def seed_language(cfg: Config, path: Path = ROOT / "language.txt", config: Path = CONFIG_PATH, save=None) -> Config:
    """Язык, выбранный в установщике: перенести в настройки и стереть."""
    if not path.is_file():
        return cfg
    try:
        picked = path.read_text(encoding="utf-8-sig").strip()
        if picked in ("ru", "en"):
            cfg.ui_language = picked
            if not config.exists():              # у действующих настроек язык созвонов не трогаем
                cfg.language = picked
            (save or save_config)(cfg)
        path.unlink()
    except (OSError, ValueError):
        pass
    return cfg


def seed_access(cfg: Config, path: Path = ROOT / "access.txt", save=None) -> Config:
    """Установщик для коллег несёт код доступа с собой: перенести в профиль и стереть."""
    if not path.is_file():
        return cfg
    from .relay import parse

    try:
        code = "".join(path.read_text(encoding="utf-8-sig").split())
        parse(code)
        cfg.relay_code, cfg.use_relay = code, True
        (save or save_config)(cfg)
        path.unlink()
    except (OSError, ValueError):            # без кода программа тоже должна запуститься
        pass
    return cfg


_saving = threading.Lock()


def save_config(cfg: Config, path: Path = CONFIG_PATH) -> None:
    with _saving:                        # снимок и запись вместе: поздний старый снимок не затрёт новый
        if path == CONFIG_PATH:
            prepare_profile()
        write_text(path, json.dumps(asdict(cfg), ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    prepare_profile()

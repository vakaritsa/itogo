"""Загрузка и валидация конфигурации."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict, field
from pathlib import Path

from .atomic import write_text

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"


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
    toolbar_mode: str = "auto"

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
    language: str = "ru"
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
    dictation_model: str = "whisper-large-v3-turbo"
    ai_enabled: bool = True
    ai_summary: bool = True
    voice_names: bool = True             # узнавать собеседников по голосу, локально
    ai_models: list[str] = field(default_factory=lambda: [
        "openai/gpt-oss-120b", "qwen/qwen3.8-27b"])
    offline_fallback: bool = True        # при обрыве связи считать локально
    offline_model: str = "small"         # в офлайне важнее скорость, чем качество
    always_on: AlwaysOn = field(default_factory=AlwaysOn)
    cloud_proxy: str = ""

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
    if not path.exists():
        return Config()
    data = json.loads(path.read_text(encoding="utf-8"))
    ao_raw = data.pop("always_on", {}) or {}
    known_ao = {f for f in AlwaysOn.__dataclass_fields__}
    ao = AlwaysOn(**{k: v for k, v in ao_raw.items() if k in known_ao})
    known = {f for f in Config.__dataclass_fields__} - {"always_on"}
    cfg = Config(**{k: v for k, v in data.items() if k in known})
    cfg.always_on = ao
    return cfg


def save_config(cfg: Config, path: Path = CONFIG_PATH) -> None:
    write_text(path, json.dumps(asdict(cfg), ensure_ascii=False, indent=2), encoding="utf-8")

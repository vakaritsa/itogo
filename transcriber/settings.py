"""Настройки, которые меняются из журнала и сразу вступают в силу."""
from __future__ import annotations

import threading

from . import brand, i18n, keys, voices, winshell
from .cloud import validate_proxy
from .config import save_config
from .hotkeys import HotkeyError, chosen, parse
from . import relay
from .relay import parse as parse_access, tidy
from .local_tools import WHISPER, can_transcribe, can_voice

# имя → (где лежит, тип, проверка)
FIELDS = {
    "cloud_proxy": ("root", str, None),
    "use_relay": ("root", bool, None),
    "relay_code": ("root", str, None),
    "auto_record": ("always_on", bool, None),
    "detect_meetings": ("always_on", bool, None),
    "auto_record_calls": ("always_on", bool, None),
    "privacy_mode": ("always_on", bool, None),
    "toolbar_mode": ("always_on", str, ("auto", "always")),
    "toolbar_fold": ("always_on", str, ("fast", "slow", "never")),
    "manual_silence_stop_min": ("always_on", int, range(1, 241)),
    "silence_ask_min": ("always_on", int, range(0, 241)),
    "diarization_engine": ("root", str, ("deepgram", "pyannote")),
    "dictation_cleanup": ("root", bool, None),
    "dictation_auto_insert": ("root", bool, None),
    "dictation_format": ("root", bool, None),
    "ui_language": ("root", str, ("ru", "en")),
    "language": ("root", str, ("ru", "en", "multi")),
    "offline_model": ("root", str, tuple(WHISPER)),
    "offline_fallback": ("root", bool, None),
    "live_terms": ("root", str, None),
    "dictation_hotkey": ("root", str, None),
    "dictation_edit_hotkey": ("root", str, None),
    "dictation_english_hotkey": ("root", str, None),
    "dictation_phrases": ("root", str, None),
    "share_words": ("root", str, None),
    "dictation_history": ("root", bool, None),
    "live_history": ("root", bool, None),
    "ai_enabled": ("root", bool, None),
    "ai_summary": ("root", bool, None),
    "voice_names": ("root", bool, None),
    "check_updates": ("root", bool, None),
    "seen_hints": ("root", str, None),
    "side_width": ("root", int, range(270, 641)),
    "side_folded": ("root", bool, None),
}


def _target(state, name):
    return state.cfg if FIELDS[name][0] == "root" else state.cfg.always_on


def local_models() -> bool:
    """Стоят ли тяжёлые модели (extra local). В установщике их нет."""
    from importlib.util import find_spec

    return bool(find_spec("faster_whisper") and find_spec("pyannote"))


class SettingsError(ValueError):
    pass


def read(state, autostart_fn=None) -> dict:
    ao = state.cfg.always_on
    autostart_fn = autostart_fn or winshell.autostart_enabled
    out = {name: getattr(_target(state, name), name, None) for name in FIELDS}
    try:
        out["autostart"] = autostart_fn()
    except Exception:
        out["autostart"] = None
    from . import __version__
    out["version"] = __version__
    out["support"] = bool(brand.SUPPORT_URL)
    edit = getattr(state.cfg, "dictation_edit_hotkey", "")
    out["edit_hotkey_label"] = chosen(edit).label if edit else "Выключено"
    english = getattr(state.cfg, "dictation_english_hotkey", "")
    out["english_hotkey_label"] = chosen(english).label if english else "Выключено"
    out["hotkey_label"] = chosen(getattr(state.cfg, "dictation_hotkey", "")).label
    for name in ("hotkey", "edit_hotkey", "english_hotkey"):
        out[name + "_label"] = i18n.tr(out[name + "_label"])
    out["output_dir"] = str(ao.root)
    out["relay_ready"] = bool(relay.code_of(state.cfg))
    out["relay_code"] = bool(out["relay_code"])      # сам код наружу не отдаём
    out["keys"] = keys.public(state.cfg)
    out["voices"] = voices.known()
    out["local"] = local_models()
    out["can_transcribe"] = can_transcribe()
    out["can_voice"] = can_voice()
    return out


_applying = threading.RLock()


def apply(state, changes: dict, save_fn=None, set_autostart_fn=None,
          autostart_fn=None) -> dict:
    with _applying:                          # проверка и запись вместе: два окна не соберут невозможное сочетание
        return _apply(state, changes, save_fn, set_autostart_fn, autostart_fn)


def _apply(state, changes: dict, save_fn, set_autostart_fn, autostart_fn) -> dict:
    """Проверить, применить к работающему приложению и сохранить в config.json."""
    save_fn = save_fn or save_config
    set_autostart_fn = set_autostart_fn or winshell.set_autostart
    if "cloud_proxy" in changes:
        try:
            changes = {**changes, "cloud_proxy": validate_proxy(changes["cloud_proxy"])}
        except ValueError as exc:
            raise SettingsError(str(exc)) from exc
    if changes.get("relay_code"):
        try:
            parse_access(changes["relay_code"])
        except ValueError as exc:
            raise SettingsError(str(exc)) from exc
        changes = {**changes, "relay_code": "".join(changes["relay_code"].split())}
    if changes.get("relay_code") == "" and not relay.PUBLIC_CODE:
        changes = {**changes, "use_relay": False}
    if changes.get("use_relay") and not (changes.get("relay_code", getattr(state.cfg, "relay_code", "")) or relay.PUBLIC_CODE):
        raise SettingsError("Сначала вставьте код доступа.")
    hotkeys = ("dictation_hotkey", "dictation_edit_hotkey", "dictation_english_hotkey")
    for name in hotkeys:
        if name not in changes or name != "dictation_hotkey" and changes[name] == "":
            continue
        try:
            value = parse(changes[name]).name
        except HotkeyError as exc:
            raise SettingsError(str(exc)) from exc
        if value in [changes.get(other, getattr(state.cfg, other, "")) for other in hotkeys if other != name]:
            raise SettingsError("Это сочетание уже занято другой командой диктовки.")
        changes = {**changes, name: value}
    for name, value in changes.items():
        if name == "autostart":
            continue
        if name not in FIELDS:
            raise SettingsError(f"неизвестная настройка: {name}")
        _, typ, allowed = FIELDS[name]
        if typ is bool and not isinstance(value, bool):
            raise SettingsError(f"{name}: нужно да/нет")
        if typ is int:
            if isinstance(value, bool) or not isinstance(value, int):
                raise SettingsError(f"{name}: нужно число")
        if typ is str and not isinstance(value, str):
            raise SettingsError(f"{name}: нужна строка")
        if allowed is not None and value not in allowed:
            raise SettingsError(f"{name}: недопустимое значение {value!r}")

    if "seen_hints" in changes:              # только дополняется: два окна не затрут отметки друг друга
        seen = f"{getattr(state.cfg, 'seen_hints', '')},{changes['seen_hints']}".split(",")
        changes = {**changes, "seen_hints": ",".join(sorted({x for x in seen if x in ("tour", "dict")}))}
    if changes.get("privacy_mode") and hasattr(state.recorder, "mark_private"):
        state.recorder.mark_private()        # до переключения: запись могут закрыть прямо сейчас
    for name, value in changes.items():
        if name == "autostart":
            continue
        setattr(_target(state, name), name, value)
    if "ui_language" in changes:
        i18n.use(changes["ui_language"])
        if getattr(state, "on_language", None):
            state.on_language()
    if {"use_relay", "relay_code", "cloud_proxy"} & set(changes):
        tidy(state.cfg)
    if changes.get("privacy_mode") and getattr(state, "dictation", None):
        state.dictation.protect()
    if changes.get("privacy_mode"):
        state.live_close()
    rec = state.recorder
    if rec is not None:
        if changes.get("privacy_mode") and hasattr(rec, "mark_private"):
            rec.mark_private()               # и после: могла открыться новая
        if changes.get("privacy_mode") is False and hasattr(rec, "forget_padding"):
            rec.forget_padding()
        if "auto_record" in changes:
            rec.set_auto(changes["auto_record"])
        if "manual_silence_stop_min" in changes:
            rec.manual_silence_stop_sec = changes["manual_silence_stop_min"] * 60
        if "silence_ask_min" in changes:
            rec.silence_ask_sec = changes["silence_ask_min"] * 60
    if "detect_meetings" in changes:
        state.detect_enabled = changes["detect_meetings"]
        if not changes["detect_meetings"]:
            state.dismiss_prompt()
    if any(k != "autostart" for k in changes):
        save_fn(state.cfg)
    if "autostart" in changes:
        set_autostart_fn(bool(changes["autostart"]))
    return read(state, autostart_fn)

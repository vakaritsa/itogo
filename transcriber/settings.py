"""Настройки, которые меняются из журнала и сразу вступают в силу."""
from __future__ import annotations

from . import keys, voices, winshell
from .cloud import validate_proxy
from .config import save_config

# имя → (где лежит, тип, проверка)
FIELDS = {
    "cloud_proxy": ("root", str, None),
    "auto_record": ("always_on", bool, None),
    "detect_meetings": ("always_on", bool, None),
    "auto_record_calls": ("always_on", bool, None),
    "privacy_mode": ("always_on", bool, None),
    "toolbar_mode": ("always_on", str, ("auto", "always")),
    "manual_silence_stop_min": ("always_on", int, range(1, 241)),
    "silence_ask_min": ("always_on", int, range(0, 241)),
    "diarization_engine": ("root", str, ("deepgram", "pyannote")),
    "dictation_cleanup": ("root", bool, None),
    "dictation_auto_insert": ("root", bool, None),
    "ai_enabled": ("root", bool, None),
    "ai_summary": ("root", bool, None),
    "voice_names": ("root", bool, None),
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
    out["output_dir"] = str(ao.root)
    out["keys"] = keys.public(state.cfg)
    out["voices"] = voices.known()
    out["local"] = local_models()
    return out


def apply(state, changes: dict, save_fn=None, set_autostart_fn=None,
          autostart_fn=None) -> dict:
    """Проверить, применить к работающему приложению и сохранить в config.json."""
    save_fn = save_fn or save_config
    set_autostart_fn = set_autostart_fn or winshell.set_autostart
    if "cloud_proxy" in changes:
        try:
            changes = {**changes, "cloud_proxy": validate_proxy(changes["cloud_proxy"])}
        except ValueError as exc:
            raise SettingsError(str(exc)) from exc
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

    for name, value in changes.items():
        if name == "autostart":
            continue
        setattr(_target(state, name), name, value)
    if changes.get("privacy_mode") and getattr(state, "dictation", None):
        state.dictation.protect()
    rec = state.recorder
    if rec is not None:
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

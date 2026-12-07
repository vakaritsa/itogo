"""Поиск микрофона и loopback-устройства через WASAPI."""
from __future__ import annotations

from dataclasses import dataclass


class DevicesUnavailable(RuntimeError):
    """Нужных устройств нет — запись невозможна."""


@dataclass(frozen=True)
class DeviceSpec:
    index: int
    name: str
    rate: int
    channels: int


def _spec(info: dict) -> DeviceSpec:
    return DeviceSpec(
        index=int(info["index"]),
        name=str(info["name"]),
        rate=int(info["defaultSampleRate"]),
        channels=int(info["maxInputChannels"]),
    )


def pick_devices(pa) -> tuple[DeviceSpec, DeviceSpec | None]:
    """Возвращает (системный звук, микрофон). Микрофон может отсутствовать."""
    import pyaudiowpatch as pyaudio

    try:
        wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
    except OSError as e:
        raise DevicesUnavailable(
            "WASAPI недоступен — запись системного звука невозможна."
        ) from e

    loopbacks = list(pa.get_loopback_device_info_generator())
    if not loopbacks:
        raise DevicesUnavailable(
            "Не найдено устройство системного звука (loopback). "
            "Проверьте, что аудиовыход включён."
        )
    # Писать надо тот выход, куда сейчас идёт звук (наушники, Bluetooth),
    # а не первый попавшийся: иначе дорожка собеседников молча пустая.
    system = _spec(loopbacks[0])
    try:
        default = pa.get_default_wasapi_loopback()
        if default:
            system = _spec(default)
    except Exception:
        pass

    try:
        mic = _spec(pa.get_device_info_by_index(wasapi["defaultInputDevice"]))
    except Exception:
        mic = None
    return system, mic


def open_pyaudio():
    """Отдельная функция — чтобы тесты могли подставить подделку."""
    import pyaudiowpatch as pyaudio

    return pyaudio.PyAudio()

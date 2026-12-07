import pytest
from transcriber.capture.devices import DeviceSpec, pick_devices, DevicesUnavailable


class FakePyAudio:
    """Подделка PyAudio: отдаёт заранее заданные устройства."""

    def __init__(self, loopbacks, mic=None, wasapi=True):
        self._loopbacks = loopbacks
        self._mic = mic
        self._wasapi = wasapi

    def get_host_api_info_by_type(self, _t):
        if not self._wasapi:
            raise OSError("no wasapi")
        return {"deviceCount": 3, "defaultInputDevice": 9}

    def get_loopback_device_info_generator(self):
        return iter(self._loopbacks)

    def get_device_info_by_index(self, idx):
        if self._mic and idx == 9:
            return self._mic
        raise OSError("bad index")


LOOPBACK = {"index": 10, "name": "Speakers [Loopback]",
            "defaultSampleRate": 48000.0, "maxInputChannels": 2}
MIC = {"index": 9, "name": "Microphone Array",
       "defaultSampleRate": 48000.0, "maxInputChannels": 2}


def test_picks_loopback_and_mic():
    system, mic = pick_devices(FakePyAudio([LOOPBACK], MIC))
    assert system == DeviceSpec(index=10, name="Speakers [Loopback]",
                                rate=48000, channels=2)
    assert mic == DeviceSpec(index=9, name="Microphone Array",
                             rate=48000, channels=2)


def test_mic_optional_when_absent():
    system, mic = pick_devices(FakePyAudio([LOOPBACK], None))
    assert system.index == 10
    assert mic is None


def test_raises_without_loopback():
    with pytest.raises(DevicesUnavailable, match="системного звука"):
        pick_devices(FakePyAudio([], MIC))


def test_raises_without_wasapi():
    with pytest.raises(DevicesUnavailable, match="WASAPI"):
        pick_devices(FakePyAudio([LOOPBACK], MIC, wasapi=False))


HEADPHONES = {"index": 12, "name": "Headphones [Loopback]",
              "defaultSampleRate": 44100.0, "maxInputChannels": 2}


class FakeWithDefault(FakePyAudio):
    def __init__(self, loopbacks, mic, default):
        super().__init__(loopbacks, mic)
        self._default = default

    def get_default_wasapi_loopback(self):
        return self._default


def test_prefers_loopback_of_current_default_output():
    """Звук идёт в наушники — писать надо их, а не первые попавшиеся колонки."""
    system, _ = pick_devices(FakeWithDefault([LOOPBACK, HEADPHONES], MIC, HEADPHONES))
    assert system.name == "Headphones [Loopback]"


def test_falls_back_to_first_loopback_when_default_unknown():
    class Broken(FakePyAudio):
        def get_default_wasapi_loopback(self):
            raise LookupError("нет")
    system, _ = pick_devices(Broken([LOOPBACK, HEADPHONES], MIC))
    assert system.name == "Speakers [Loopback]"

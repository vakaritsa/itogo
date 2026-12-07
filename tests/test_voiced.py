"""Определение речи на дорожке — защита от галлюцинаций Whisper на тишине."""
import wave

from transcriber.capture.vad import voiced_seconds


def _wav(path, seconds, rate=16000, channels=1, payload=b"\x00\x00"):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(payload * int(rate * seconds))


def test_silence_has_no_speech(tmp_path):
    p = tmp_path / "sil.wav"
    _wav(p, 5)
    assert voiced_seconds(p) == 0.0


def test_unknown_format_is_not_skipped(tmp_path):
    """Не смогли оценить — отправляем распознавать, чтобы не потерять запись."""
    p = tmp_path / "odd.wav"
    _wav(p, 5, rate=44100)
    assert voiced_seconds(p) == float("inf")


def test_missing_file_is_not_skipped(tmp_path):
    assert voiced_seconds(tmp_path / "нет.wav") == float("inf")


def test_noise_floor_rejects_quiet_false_positive():
    """webrtcvad ошибается на цифровой тишине — порог громкости это ловит."""
    import numpy as np
    from transcriber.capture.vad import is_speech

    class YesVad:
        def is_speech(self, frame, rate):
            return True

    quiet = (np.ones(480, dtype=np.int16) * 60).tobytes()    # RMS ~60
    loud = (np.ones(480, dtype=np.int16) * 1800).tobytes()   # RMS ~1800
    assert is_speech(YesVad(), quiet) is False
    assert is_speech(YesVad(), loud) is True

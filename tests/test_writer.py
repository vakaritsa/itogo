import wave
import numpy as np

from transcriber.capture.writer import TrackWriter, downmix_to_mono16k


def test_downmix_stereo_48k_to_mono_16k():
    # 480 кадров стерео при 48 кГц = 10 мс
    stereo = np.zeros((480, 2), dtype=np.int16)
    stereo[:, 0] = 1000
    stereo[:, 1] = 3000
    out = downmix_to_mono16k(stereo.tobytes(), rate=48000, channels=2)
    samples = np.frombuffer(out, dtype=np.int16)
    assert len(samples) == 160              # 10 мс при 16 кГц
    assert 1900 < samples.mean() < 2100     # среднее двух каналов


def test_passthrough_when_already_mono16k():
    mono = (np.ones(160, dtype=np.int16) * 500).tobytes()
    assert downmix_to_mono16k(mono, rate=16000, channels=1) == mono


def test_writer_produces_valid_wav(tmp_path):
    p = tmp_path / "t.wav"
    w = TrackWriter(p)
    w.write((np.ones(160, dtype=np.int16) * 100).tobytes())
    w.write((np.ones(160, dtype=np.int16) * 200).tobytes())
    w.close()
    with wave.open(str(p), "rb") as f:
        assert f.getnchannels() == 1
        assert f.getframerate() == 16000
        assert f.getsampwidth() == 2
        assert f.getnframes() == 320


def test_writer_close_is_idempotent(tmp_path):
    w = TrackWriter(tmp_path / "t.wav")
    w.write(b"\x00\x00" * 160)
    w.close()
    w.close()   # второй раз не должен падать

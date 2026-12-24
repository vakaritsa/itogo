"""Отпечаток голоса без torch: та же модель WeSpeaker, что у pyannote, в виде ONNX.

Отпечатки совпадают с прежними, поэтому уже знакомые голоса остаются знакомыми.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

RATE, FRAME, STEP, FFT, MELS = 16000, 400, 160, 512, 80


def _mel(hz):
    return 1127.0 * np.log(1.0 + np.asarray(hz) / 700.0)


def _filters() -> np.ndarray:
    edges = np.linspace(_mel(20.0), _mel(RATE / 2), MELS + 2)
    left, mid, right = edges[:-2, None], edges[1:-1, None], edges[2:, None]
    bins = _mel(np.arange(FFT // 2) * RATE / FFT)[None]
    return np.maximum(0.0, np.minimum((bins - left) / (mid - left), (right - bins) / (right - mid)))


FILTERS = _filters()
WINDOW = 0.54 - 0.46 * np.cos(2 * np.pi * np.arange(FRAME) / (FRAME - 1))


def features(pcm: np.ndarray) -> np.ndarray:
    """Как kaldi fbank: 80 полос, окно 25 мс, шаг 10 мс, среднее по записи вычтено."""
    frames = np.lib.stride_tricks.sliding_window_view(pcm.astype(np.float64), FRAME)[::STEP]
    frames = frames - frames.mean(1, keepdims=True)
    before = np.concatenate([frames[:, :1], frames[:, :-1]], 1)
    power = np.abs(np.fft.rfft((frames - 0.97 * before) * WINDOW, FFT)) ** 2
    bands = np.log(np.maximum(power[:, :FFT // 2] @ FILTERS.T, np.finfo(np.float32).eps))
    return (bands - bands.mean(0)).astype(np.float32)


def load(path: Path):
    """Функция: звук int16, 16 кГц → вектор из 256 чисел."""
    import onnxruntime

    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = 4
    # читаем сами: путь профиля бывает с кириллицей
    model = onnxruntime.InferenceSession(Path(path).read_bytes(), options, providers=["CPUExecutionProvider"])
    name = model.get_inputs()[0].name
    return lambda pcm: model.run(None, {name: features(pcm)[None]})[0][0]

"""Замер уровня тишины, чтобы подобрать noise_floor под свой микрофон и комнату.

Запуск (молчать во время замера!):
    .venv\\Scripts\\python.exe tools/measure_noise.py

Полученное значение вписать в config.json → always_on.noise_floor.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from transcriber.capture.live_source import LiveSource  # noqa: E402
from transcriber.capture.vad import frame_rms  # noqa: E402

SECONDS = 8


def main() -> None:
    print(f"Замер тишины {SECONDS} секунд. Молчите и не включайте звук…")
    src = LiveSource()
    mic_rms, sys_rms = [], []
    try:
        for _ in range(int(SECONDS * 1000 / 30)):
            pair = src.read()
            if pair is None:
                break
            mic, sysf = pair
            mic_rms.append(frame_rms(mic))
            sys_rms.append(frame_rms(sysf))
    finally:
        src.close()

    for name, values in (("микрофон", mic_rms), ("системный звук", sys_rms)):
        if not values:
            print(f"{name}: данных нет")
            continue
        a = np.array(values)
        print(f"{name}: медиана {np.median(a):.0f} · 95й перцентиль {np.percentile(a, 95):.0f} "
              f"· максимум {a.max():.0f}")

    floor = max(np.percentile(np.array(mic_rms or [0]), 95),
                np.percentile(np.array(sys_rms or [0]), 95)) * 1.6
    print(f"\nРекомендую noise_floor: {max(120, round(floor)):.0f}")
    print('Вписать в config.json, секция always_on, поле noise_floor')


if __name__ == "__main__":
    main()

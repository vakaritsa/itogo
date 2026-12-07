"""Иконки трея: знак программы. Состояние видно по форме, не только по цвету."""
from __future__ import annotations

from PIL import Image, ImageColor, ImageDraw

from .brand import LIVE, MARK, MARK_SIZE

SIZE = 32
STATES = ("recording", "paused", "idle", "working", "fault")
GREY = "#8FA6AA"          # читается и на тёмной, и на светлой панели задач
FAULT = "#F2A51E"
_K = 8                    # рисуем крупно, потом уменьшаем — без лесенки


def icon_for(state: str) -> Image.Image:
    if state not in STATES:
        state = "idle"
    big = SIZE * _K
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = (big - 2 * _K) / MARK_SIZE[1]

    def bar(i: int, y: float, h: float, color: str, hollow: bool = False) -> None:
        # ширина 6, шаг 7 целых пикселей иконки — иначе края размыты
        x1 = (3 + 7 * i) * _K
        box = [x1, _K + y * s, x1 + 6 * _K - 1, _K + (y + h) * s - 1]
        rgb = ImageColor.getrgb(color)
        if hollow:
            d.rectangle(box, outline=rgb, width=2 * _K)
        else:
            d.rectangle(box, fill=rgb)

    for i, (_, y, _, h, color) in enumerate(MARK):
        if state == "recording":
            # одна красная дорожка во всю высоту, остальные отступают
            bar(i, 0, 148, LIVE) if i == 1 else bar(i, y, h, GREY)
        elif state == "paused":
            bar(i, y, h, GREY, hollow=True)
        elif state == "working":
            bar(i, 111 - 37 * i, 37 * (i + 1), color)          # лесенка: текст растёт
        elif state == "fault":
            if i == 1:                                         # восклицательный знак
                bar(i, 0, 100, FAULT)
                bar(i, 120, 28, FAULT)
            else:
                bar(i, y, h, GREY)
        else:
            bar(i, y, h, color)
    return img.resize((SIZE, SIZE), Image.BOX)

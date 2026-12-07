"""Иконка приложения (.ico): знак программы на тёмном поле."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from transcriber.brand import MARK, MARK_SIZE, PETROL  # noqa: E402

S = 1024                          # рисуем крупно, потом уменьшаем — без лесенки
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle([24, 24, S - 24, S - 24], radius=210, fill=PETROL)
k = 620 / MARK_SIZE[1]
left, top = (S - MARK_SIZE[0] * k) / 2, (S - 620) / 2
for x, y, w, h, color in MARK:
    d.rectangle([left + x * k, top + y * k, left + (x + w) * k, top + (y + h) * k], fill=color)

out = Path(__file__).with_name("app.ico")
img.resize((256, 256), Image.LANCZOS).save(
    out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print(out)

"""生成应用图标 app.ico / app.png。

    python3 src/assets/make_app_icon.py
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 1024
CREAM = (246, 241, 232)
SCREEN = (42, 36, 28)
COPPER = (196, 107, 44)
COPPER_LIGHT = (226, 150, 88)
GREEN = (63, 179, 127)
ICO_SIZES = [16, 24, 32, 48, 64, 128, 256]


def _wave(left: int, right: int, middle: int, amplitude: int) -> list[tuple[float, float]]:
    points = []
    steps = 1200
    for i in range(steps + 1):
        x = left + (right - left) * i / steps
        phase = i / steps * math.pi * 3
        envelope = math.sin(i / steps * math.pi)
        points.append((x, middle - amplitude * envelope * math.sin(phase)))
    return points


def render(size: int = SIZE) -> Image.Image:
    scale = size / SIZE

    def s(value: float) -> int:
        return round(value * scale)

    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    draw.rounded_rectangle([s(40), s(96), s(984), s(760)], radius=s(96), fill=SCREEN)
    draw.rounded_rectangle([s(96), s(152), s(928), s(704)], radius=s(52), fill=CREAM)
    draw.rounded_rectangle([s(132), s(188), s(892), s(668)], radius=s(36), fill=SCREEN)
    radius = s(30)
    for x, y in _wave(s(214), s(810), s(436), s(150)):
        draw.ellipse([x - radius, y - radius, x + radius, y + radius], fill=COPPER_LIGHT)
    draw.ellipse([s(784), s(224), s(860), s(300)], fill=GREEN)

    draw.rectangle([s(232), s(760), s(792), s(800)], fill=SCREEN)
    for index in range(6):
        x = s(232 + index * 104)
        draw.rounded_rectangle([x, s(812), x + s(64), s(944)], radius=s(14), fill=COPPER)
    return image


def main() -> None:
    folder = Path(__file__).resolve().parent
    big = render(SIZE * 2).resize((SIZE, SIZE), Image.Resampling.LANCZOS)
    big.resize((256, 256), Image.Resampling.LANCZOS).save(folder / "app.png")
    big.save(folder / "app.ico", sizes=[(n, n) for n in ICO_SIZES])
    print(folder / "app.ico")


if __name__ == "__main__":
    main()

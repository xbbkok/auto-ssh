# -*- coding: utf-8 -*-
"""Draw build/auto-ssh.ico (a small terminal prompt on a dark tile)."""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SIZE = 256
OUT = Path(__file__).resolve().parent / "auto-ssh.ico"


def main() -> int:
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([10, 10, SIZE - 10, SIZE - 10], radius=54,
                           fill="#0d1117", outline="#30363d", width=7)

    font_path = Path(r"C:\Windows\Fonts\consola.ttf")
    if not font_path.is_file():
        font_path = Path(r"C:\Windows\Fonts\cour.ttf")
    font = ImageFont.truetype(str(font_path), 148)
    text = ">_"
    box = draw.textbbox((0, 0), text, font=font)
    width = box[2] - box[0]
    height = box[3] - box[1]
    draw.text(((SIZE - width) / 2 - box[0], (SIZE - height) / 2 - box[1] - 10),
              text, font=font, fill="#3fb950")

    image.save(OUT, format="ICO",
               sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64),
                      (128, 128), (256, 256)])
    print(f"icon written: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

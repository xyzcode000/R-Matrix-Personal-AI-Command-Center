"""Write a small PNG with printed text, for the OCR scan e2e check.

Usage: python make_scan.py <output.png>
"""

import sys

from PIL import Image, ImageDraw, ImageFont

LINES = [
    "Mountain View Library",
    "Library card number: 4471 2290",
    "Valid until 31 December 2027",
]


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: make_scan.py <output.png>")
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 40)
    except OSError:
        font = ImageFont.load_default()
    image = Image.new("RGB", (1000, 420), "white")
    draw = ImageDraw.Draw(image)
    y = 60
    for line in LINES:
        draw.text((60, y), line, fill="black", font=font)
        y += 100
    image.save(sys.argv[1])


if __name__ == "__main__":
    main()

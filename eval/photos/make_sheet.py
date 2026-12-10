"""Printable problem sheet for the real-handwriting set: python eval/photos/make_sheet.py -> eval/photos/sheet.pdf

Two A4 pages, six problems each, with room to work. Uses Pillow (already a dependency) to write the PDF.
"""

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
FONTS = HERE.parent / "fonts"
W, H = 1240, 1754  # A4 at 150 dpi


def font(size):
    for name in ("arial.ttf", "DejaVuSans.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def pretty(p: str) -> str:
    return p.replace("^2", "²").replace("^5", "⁵").replace("<=", "≤").replace("sqrt(x + 7)", "√(x + 7)")


def main():
    probs = json.loads((HERE / "problems.json").read_text(encoding="utf-8"))
    big, mid, small = font(34), font(26), font(20)
    pages = []
    for page in range(2):
        img = Image.new("RGB", (W, H), "white")
        d = ImageDraw.Draw(img)
        d.text((80, 60), f"Redline: real handwriting set, page {page + 1} of 2", font=big, fill="black")
        d.text(
            (80, 112),
            "Solve each problem by hand, one step per line, the way you normally would. Mistakes are welcome.\n"
            "Do NOT write your name or anything personal. Writer code (ask the organiser): ______",
            font=small,
            fill=(60, 60, 60),
        )
        top, box_h = 200, (H - 260) // 6
        for i, p in enumerate(probs[page * 6 : page * 6 + 6]):
            y = top + i * box_h
            d.rectangle([70, y, W - 70, y + box_h - 16], outline=(170, 170, 170), width=2)
            d.text((90, y + 14), f"{p['id']}.  {pretty(p['problem'])}", font=mid, fill="black")
            for ly in range(y + 70, y + box_h - 30, 44):
                d.line([(100, ly), (W - 100, ly)], fill=(215, 225, 240), width=1)
        pages.append(img)
    out = HERE / "sheet.pdf"
    pages[0].save(out, save_all=True, append_images=pages[1:], resolution=150)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()

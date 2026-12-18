"""One sheet per view for the checkpoints: labelled panels side by side (drawing crop, guide, render, v1 render).

python -m wenart2.sheet --title "real10 salon" --out sheet.png "drawing=crop.png" "guide=clay.png" "v2=render.png"
A panel whose file is missing is drawn as an empty box with "none", so a sheet always has the same columns.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

PANEL_H = 720
PAD = 16
BAR = 44


def _font(size: int):
    for name in ("DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def make_sheet(title: str, panels: list[tuple[str, str | None]], out: str, note: str = "", rows: int = 1) -> Path:
    """Write the sheet PNG. ``panels`` are (label, image path or None); ``rows`` splits them over lines."""
    tiles = []
    for label, path in panels:
        if path and Path(path).is_file():
            im = Image.open(path).convert("RGB")
            im = im.resize((max(1, round(im.width * PANEL_H / im.height)), PANEL_H), Image.LANCZOS)
        else:
            im = Image.new("RGB", (round(PANEL_H * 1.5), PANEL_H), (235, 235, 235))
            ImageDraw.Draw(im).text((24, 24), "none", fill=(120, 120, 120), font=_font(28))
        tiles.append((label, im))
    per_row = -(-len(tiles) // rows)
    lines = [tiles[i:i + per_row] for i in range(0, len(tiles), per_row)]
    width = max(sum(im.width for _, im in line) + PAD * (len(line) + 1) for line in lines)
    height = BAR + (BAR if note else 0) + len(lines) * (PANEL_H + BAR + PAD) + PAD
    sheet = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(sheet)
    draw.text((PAD, 8), title, fill="black", font=_font(28))
    y = BAR
    if note:
        draw.text((PAD, y + 6), note, fill=(70, 70, 70), font=_font(20))
        y += BAR
    for line in lines:
        x = PAD
        for label, im in line:
            draw.text((x, y + 8), label, fill=(30, 30, 30), font=_font(22))
            sheet.paste(im, (x, y + BAR))
            x += im.width + PAD
        y += PANEL_H + BAR + PAD
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)
    return out_path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--title", required=True)
    ap.add_argument("--note", default="")
    ap.add_argument("--rows", type=int, default=1)
    ap.add_argument("--out", required=True)
    ap.add_argument("panels", nargs="+", help="label=path (an empty path draws an empty box)")
    a = ap.parse_args(argv)
    panels = [(p.split("=", 1)[0], p.split("=", 1)[1] or None) for p in a.panels]
    print(make_sheet(a.title, panels, a.out, a.note, a.rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

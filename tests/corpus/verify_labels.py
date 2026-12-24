"""Check the corpus labels against pixels, without using any ScriptProof code.

Each PDF is rendered with PDFium and compared with the same word drawn by Pillow through Raqm
(HarfBuzz and FriBidi). "Off" is the ink that has no matching ink close by, measured in em squares.

    python -m tests.corpus.verify_labels [--sheet sheet.png]
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from .build import OUT, PLAIN
from .fonts import font
from .makers import SIZE

SCALE = 4
NEAR = 5  # a square of 5 pixels: two pixels each way at 96 pixels per em
SAME = 0.008  # what kerning differences and pixel rounding leave behind
RTL = ("Arabic", "Nastaliq", "Persian", "Hebrew")
# Right letters, other spacing. Each of these pictures was looked at.
SPACING = {
    ("reportlab-reshaper", "Arabic"): "no kerning in the hand-joined text",
    ("reportlab-reshaper", "Persian"): "no kerning in the hand-joined text",
    ("matplotlib-reshaper", "Arabic"): "no kerning in the hand-joined text",
    ("matplotlib-reshaper", "Persian"): "no kerning in the hand-joined text",
    ("reportlab-bidi", "Hebrew"): "no kerning without shaping",
    ("matplotlib-raw", "Arabic"): "wider spaces around the number",
    ("matplotlib-raw", "Nastaliq"): "uneven spaces between words",
    **{(way, script): "no kerning without shaping" for way in (*PLAIN, "matplotlib-raw") for script in ("Latin", "Chinese")},
    ("weasyprint", "Bengali"): "PDFium skips a number that ends a TJ array, which Poppler and the PDF format don't",
    ("weasyprint", "Nastaliq"): "narrower spaces between words",
}
Mask = Image.Image


def crop(im: Image.Image) -> Mask:
    mask = im.convert("L").point(lambda v: 255 if v < 128 else 0)
    box = mask.getbbox()
    return mask.crop(box) if box else Image.new("L", (1, 1))


@lru_cache(maxsize=64)
def reference(text: str, name: str, lang: str, rtl: bool) -> Mask:
    f = ImageFont.truetype(str(font(name)), SIZE * SCALE, layout_engine=ImageFont.Layout.RAQM)
    im = Image.new("L", (2400, 600), 255)
    ImageDraw.Draw(im).text((100, 200), text, font=f, fill=0, language=lang or None, direction="rtl" if rtl else "ltr")
    return crop(im)


def rendered(path: Path) -> Mask:
    import pypdfium2

    page = pypdfium2.PdfDocument(path)[0]
    return crop(page.render(scale=SCALE).to_pil())


def _count(mask: Mask) -> int:
    return mask.histogram()[255]


def off(a: Mask, b: Mask) -> float:
    size = (max(a.width, b.width) + 8, max(a.height, b.height) + 8)
    best = 99.0
    for dx in (0, size[0] - 8 - b.width):  # line up on the left, then on the right
        for dy in (0, size[1] - 8 - b.height):
            pa, pb = Image.new("L", size), Image.new("L", size)
            pa.paste(a, (4 + (size[0] - 8 - a.width if dx else 0), 4 + (size[1] - 8 - a.height if dy else 0)))
            pb.paste(b, (4 + dx, 4 + dy))
            lone = _count(ImageChops.subtract(pa, pb.filter(ImageFilter.MaxFilter(NEAR)))) + _count(
                ImageChops.subtract(pb, pa.filter(ImageFilter.MaxFilter(NEAR))))
            best = min(best, lone / (SIZE * SCALE) ** 2)
    return best


def measure(job: tuple[str, dict[str, Any]]) -> tuple[dict[str, Any], float]:
    folder, row = job
    return row, off(rendered(Path(folder) / row["file"]), reference(row["text"], row["font"], row["lang"], row["script"] in RTL))


def disagreements(folder: Path) -> tuple[list[tuple[dict[str, Any], float]], list[tuple[dict[str, Any], float]]]:
    """All measured rows, and the ones whose picture contradicts the label."""
    rows = [r for r in json.loads((folder / "labels.json").read_text("utf-8")) if r["expected"] != "unchecked"]
    with ProcessPoolExecutor() as pool:
        measured = list(pool.map(measure, [(str(folder), r) for r in rows], chunksize=8))
    wrong = [(r, d) for r, d in measured
             if (d > SAME) != (r["expected"] == "broken" or "SP006" in r["codes"])
             and not (r["expected"] == "ok" and (r["way"], r["script"]) in SPACING)]
    return measured, wrong


def sheet(rows: list[tuple[dict[str, Any], float]], folder: Path, out: Path) -> None:
    im = Image.new("RGB", (1500, 90 * max(1, len(rows))), "white")
    d = ImageDraw.Draw(im)
    for i, (r, v) in enumerate(rows):
        d.text((5, 90 * i + 5), f"{r['way']} {r['script']}/{r['key']} {r['expected']} {v:.3f}", fill="red")
        for x, m in ((300, rendered(folder / r["file"])), (900, reference(r["text"], r["font"], r["lang"], r["script"] in RTL))):
            m = ImageChops.invert(m)
            m.thumbnail((580, 65))
            im.paste(m, (x, 90 * i + 20))
    im.save(out)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("folder", nargs="?", type=Path, default=OUT)
    p.add_argument("--sheet", type=Path)
    a = p.parse_args()
    measured, wrong = disagreements(a.folder)
    for r, v in wrong:
        print(f"{v:.3f} {r['expected']:7} {r['codes']} {r['file']}")
    good = max(d for r, d in measured if r["expected"] == "ok" and "SP006" not in r["codes"]
               and (r["way"], r["script"]) not in SPACING)
    bad = min(d for r, d in measured if r["expected"] == "broken")
    print(f"most ink off in a correct file: {good:.4f} em squares, least in a broken one: {bad:.4f}")
    print(f"{len(measured)} labels checked against pixels, {len(wrong)} disagree")
    if a.sheet:
        sheet(wrong, a.folder, a.sheet)


if __name__ == "__main__":
    main()

"""Draw one word per script with each library, check it, and take a picture of the result."""

from __future__ import annotations

import html
import json
from collections.abc import Callable
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Any

from .check import Checker, Options
from .fonts import Offer, find, installed
from .pdf import read_runs
from .reference import FontShelf
from .scripts import is_rtl, main_script

SIZE = 24  # points


class Missing(Exception):
    """Something the gallery needs is not on this computer. The message is ready to show."""


@dataclass(frozen=True)
class Word:
    script: str
    language: str
    lang: str
    text: str
    meaning: str


# All from Unicode CLDR, which also gives the meaning. Chosen because each goes wrong without shaping,
# or, for the last three, because it doesn't.
WORDS = (
    Word("Devanagari", "Hindi", "hi", "हिन्दी", "Hindi"),
    Word("Bengali", "Bangla", "bn", "ডিসেম্বর", "December"),
    Word("Tamil", "Tamil", "ta", "தமிழ்", "Tamil"),
    Word("Telugu", "Telugu", "te", "తెలుగు", "Telugu"),
    Word("Gujarati", "Gujarati", "gu", "ડિસેમ્બર", "December"),
    Word("Gurmukhi", "Punjabi", "pa", "ਅਪ੍ਰੈਲ", "April"),
    Word("Malayalam", "Malayalam", "ml", "മാർച്ച്", "March"),
    Word("Kannada", "Kannada", "kn", "ಕನ್ನಡ", "Kannada"),
    Word("Sinhala", "Sinhala", "si", "මැදින්", "March"),
    Word("Thai", "Thai", "th", "ญี่ปุ่น", "Japan"),
    Word("Lao", "Lao", "lo", "ຍີ່ປຸ່ນ", "Japan"),
    Word("Khmer", "Khmer", "km", "ខ្មែរ", "Khmer"),
    Word("Myanmar", "Burmese", "my", "မြန်မာ", "Burmese"),
    Word("Arabic", "Arabic", "ar", "العربية", "Arabic"),
    Word("Nastaliq", "Urdu", "ur", "اردو", "Urdu"),
    Word("Persian", "Persian", "fa", "فارسی", "Persian"),
    Word("Hebrew", "Hebrew", "he", "מרץ", "March"),
    Word("Japanese", "Japanese", "ja", "日本語", "Japanese"),
    Word("Chinese", "Chinese", "zh", "中文", "Chinese"),
    Word("Korean", "Korean", "ko", "한국어", "Korean"),
)


def _fpdf2(text: str, font: Path, out: Path, shaped: bool = False) -> None:
    from fpdf import FPDF

    pdf = FPDF(format=(148, 105))
    pdf.add_page()
    pdf.add_font("word", fname=font)
    pdf.set_font("word", size=SIZE)
    pdf.set_text_shaping(shaped)
    pdf.set_y(40)
    pdf.cell(text=text)
    pdf.output(str(out))


def _fpdf2_shaped(text: str, font: Path, out: Path) -> None:
    _fpdf2(text, font, out, shaped=True)


def _reportlab(text: str, font: Path, out: Path, shaped: bool = False) -> None:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont, shapeStr
    from reportlab.pdfgen.canvas import Canvas

    pdfmetrics.registerFont(TTFont(font.stem, str(font)))
    canvas = Canvas(str(out), pagesize=(420, 298))
    canvas.setFont(font.stem, SIZE)
    canvas.drawString(40, 150, shapeStr(text, font.stem, SIZE) if shaped else text)
    canvas.save()


def _reportlab_shaped(text: str, font: Path, out: Path) -> None:
    _reportlab(text, font, out, shaped=True)


def _matplotlib(text: str, font: Path, out: Path) -> None:
    import matplotlib

    matplotlib.use("agg")
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties

    with matplotlib.rc_context({"pdf.fonttype": 42}):
        figure = plt.figure(figsize=(5.8, 4.1))
        figure.text(0.1, 0.5, text, fontproperties=FontProperties(fname=str(font), size=SIZE))
        figure.savefig(out)
        plt.close(figure)


@dataclass(frozen=True)
class Way:
    label: str
    package: str
    note: str  # the call that makes the difference
    draw: Callable[[str, Path, Path], None]
    line: float | None = None  # height of the text line in points, when it is known


WAYS = {
    "fpdf2": Way("fpdf2", "fpdf2", "as it comes", _fpdf2),
    "fpdf2-shaped": Way("fpdf2", "fpdf2", "set_text_shaping(True)", _fpdf2_shaped),
    "reportlab": Way("ReportLab", "reportlab", "as it comes", _reportlab, 150),
    "reportlab-shaped": Way("ReportLab", "reportlab", "shapeStr(text, ...)", _reportlab_shaped, 150),
    "matplotlib": Way("matplotlib", "matplotlib", "as it comes", _matplotlib, 0.5 * 4.1 * 72),
}


def _ink(pdf: Path, em: int) -> tuple[Any, float]:
    """The first page as an ink mask, and where its text stands: the height of the line in pixels."""
    import pypdfium2
    from PIL import ImageOps

    scale = em / SIZE
    page = pypdfium2.PdfDocument(pdf)[0]
    image = ImageOps.invert(page.render(scale=scale).to_pil().convert("L"))
    first = next(g for run in read_runs(pdf) for g in run.glyphs)
    return image, image.height - first.y * scale


def _pictures(files: dict[str, Path], em: int) -> tuple[dict[str, Any], int]:
    """Pictures of the same height with the text on the same line, cut close at the sides, and where that line is."""
    from PIL import Image

    inks = {way: _ink(path, em) for way, path in files.items()}
    lines = {}
    for way, (ink, first) in inks.items():
        if (known := WAYS[way].line) is not None:
            lines[way] = ink.height - known * em / SIZE
        else:  # in shaped text the first glyph can stand above or below the line
            lines[way] = lines.get(way.removesuffix("-shaped"), first)
    boxes = {way: ink.point(lambda v: 255 if v > 40 else 0).getbbox() for way, (ink, _) in inks.items()}
    up = max(max(lines[w] - b[1], 0) for w, b in boxes.items() if b)
    down = max(max(b[3] - lines[w], 0) for w, b in boxes.items() if b)
    margin = em // 16
    out = {}
    for way, (ink, _) in inks.items():
        left, _, right, _ = boxes[way] or (0, 0, em, 0)  # some fonts have empty glyphs until text is shaped
        cut = ink.crop((left - margin, round(lines[way] - up) - margin, right + margin,
                        round(lines[way] - up) + round(up + down) + margin))
        picture = Image.new("LA", cut.size, 0)
        picture.putalpha(cut)
        out[way] = picture
    return out, round(up) + margin


def _fonts(words: tuple[Word, ...], shelf: FontShelf) -> dict[Word, Path]:
    """A font for each word: one that was given, before one of the computer's own."""
    def usable(path: Path) -> bool:  # ReportLab can't embed PostScript outlines, which some of Apple's fonts have
        return (font := shelf.load(path)) is not None and "glyf" in font.tables

    found = {w: next(iter(sorted((path for _, path in installed(offer, shelf) if usable(path)), key=lambda p: p not in shelf.given)), None)
             for w in words if (offer := find(w.script))}
    if missing := [w.script for w, path in found.items() if path is None]:
        raise Missing(f"there are no fonts on this computer for {', '.join(missing)}. "
                      f"Run: scriptproof fonts install {' '.join(missing).lower()}")
    return {w: path for w, path in found.items() if path is not None}


def draw(out: Path, words: tuple[Word, ...], shelf: FontShelf, em: int = 160, fonts: dict[Word, Path] | None = None) -> dict[str, Any]:
    """Make the PDFs, pictures and gallery.json. `em` is the letter size of the pictures in pixels."""
    try:
        versions = {w.package: version(w.package) for w in WAYS.values()}
        import PIL
        import pypdfium2  # noqa: F401

        assert PIL
    except ImportError as e:
        raise Missing(f'the gallery needs the libraries it compares: pip install "scriptproof[gallery]" ({e})') from e
    fonts = fonts or _fonts(words, shelf)
    (out / "pdf").mkdir(parents=True, exist_ok=True)
    (out / "pictures").mkdir(exist_ok=True)
    scripts = []
    for word, font in fonts.items():
        checker = Checker(Options(fonts=[font], use_installed=False))
        files = {way: out / "pdf" / f"{word.script.lower()}-{way}.pdf" for way in WAYS}
        for way, path in files.items():
            WAYS[way].draw(word.text, font, path)
        pictures, line = _pictures(files, em)
        drawn = []
        for way, path in files.items():
            report = checker.check(path)
            name = f"pictures/{path.stem}.png"
            pictures[way].save(out / name, optimize=True)
            worst = next((f for f in report.findings if f.level == "error"), None)
            drawn.append({
                "way": way, "verdict": report.verdict.value, "picture": name, "pdf": f"pdf/{path.name}",
                "blank": pictures[way].getextrema()[1][1] <= 40, "width": pictures[way].width, "height": pictures[way].height,
                "code": worst.code if worst else None, "message": worst.message if worst else None,
                "fix": worst.fix if worst else None})
        scripts.append({
            "script": word.script, "language": word.language, "lang": word.lang, "text": word.text,
            "meaning": word.meaning, "rtl": is_rtl(main_script(word.text)), "font": font.name, "line": line, "drawn": drawn})
    data = {"em": em, "versions": versions, "scripts": scripts}
    (out / "gallery.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", "utf-8")
    return data


SAYS = {"ok": "Right", "broken": "Broken", "unchecked": "Can't check"}
_PAGE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ScriptProof gallery</title>
<style>
  :root {{ color-scheme: light dark; --ink: #10222e; --page: #d8edf4; --sheet: #fff; --bad: #b3261e; --good: #0a6b4b }}
  @media (prefers-color-scheme: dark) {{
    :root {{ --ink: #e3f1f7; --page: #0c212c; --sheet: #14313f; --bad: #ff9c8f; --good: #7fdcb4 }}
    img {{ filter: invert(1) }}
  }}
  body {{ margin: 0; padding: 24px; background: var(--page); color: var(--ink); font: 16px/1.5 system-ui, sans-serif }}
  .wide {{ overflow-x: auto }}
  table {{ border-collapse: separate; border-spacing: 4px }}
  th {{ text-align: left; font-weight: 600; padding: 4px 12px; white-space: nowrap }}
  small {{ display: block; font-weight: 400 }}
  td {{ background: var(--sheet); padding: 12px; vertical-align: bottom; text-align: center }}
  img {{ display: block; margin: 0 auto 8px; height: calc(var(--h) * 1px) }}
  .broken {{ color: var(--bad); font-weight: 600 }} .ok {{ color: var(--good) }}
</style>
<h1>The same word from each library</h1>
<p>Each picture shows what the PDF draws. The verdict under it is what <code>scriptproof check</code> says about that file.
Each is for one word. In a whole line of Arabic, Urdu or Hebrew, shapeStr also turns the numbers around: 1,250 becomes 052,1.</p>
<div class="wide"><table>
<tr><th></th>{head}</tr>
{rows}
</table></div>
<p>{note}</p>
</html>
"""


def page(data: dict[str, Any]) -> str:
    """One page with the whole matrix, without any other file than the pictures."""
    from .fixes import NATIVE_READER

    e = html.escape
    head = "".join(
        f"<th scope='col'>{e(w.label)} {e(data['versions'][w.package])}<small>{e(w.note)}</small></th>" for w in WAYS.values())
    rows = []
    for s in data["scripts"]:
        cells = "".join(
            f"<td><img src='{e(d['picture'])}' alt='{e(alt(s, d))}' style='--h:{d['height'] * 40 / data['em']:.0f}'>"
            f"<span class='{d['verdict']}'>{verdict(d)}</span></td>" for d in s["drawn"])
        rows.append(f"<tr><th scope='row'>{e(s['script'])}<small>“{e(s['meaning'])}” in {e(s['language'])}</small></th>{cells}</tr>")
    return _PAGE.format(head=head, rows="\n".join(rows), note=e(NATIVE_READER))


def verdict(drawn: dict[str, Any]) -> str:
    return SAYS[drawn["verdict"]] + (": nothing is drawn" if drawn["blank"] else "")


def alt(script: dict[str, Any], drawn: dict[str, Any]) -> str:
    how = {"ok": "drawn right", "broken": "drawn wrong", "unchecked": "not checked"}[drawn["verdict"]]
    way = WAYS[drawn["way"]]
    return f"The {script['language']} word for {script['meaning']}, {how} by {way.label}"


def build(out: Path, shelf: FontShelf, only: Offer | None = None) -> dict[str, Any]:
    words = tuple(w for w in WORDS if only is None or w.script == only.name)
    data = draw(out, words, shelf)
    (out / "index.html").write_text(page(data), "utf-8")
    return data

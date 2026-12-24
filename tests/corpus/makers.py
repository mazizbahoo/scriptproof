"""One small function per way of putting a word into a PDF.

Each maker takes a word, its font file and the output path. The names say what the library was asked
to do, which is what decides the label in `build.py`.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable
from pathlib import Path

from .fonts import font
from .strings import WORDS, Word

SIZE = 24


def fpdf2_default(w: Word, path: Path, out: Path, shaped: bool = False) -> None:
    from fpdf import FPDF

    pdf = FPDF(format=(148, 210))
    pdf.add_page()
    pdf.add_font("f", fname=path)
    pdf.set_font("f", size=SIZE)
    pdf.set_text_shaping(shaped)
    pdf.cell(text=w.text)
    pdf.output(str(out))


def fpdf2_shaped(w: Word, path: Path, out: Path) -> None:
    fpdf2_default(w, path, out, shaped=True)


def fpdf2_letters(w: Word, path: Path, out: Path) -> None:
    """Every character placed by its own command, as some report generators do."""
    from fpdf import FPDF

    pdf = FPDF(format=(148, 210))
    pdf.add_page()
    pdf.add_font("f", fname=path)
    pdf.set_font("f", size=SIZE)
    x = 15.0
    for ch in w.text:
        pdf.text(x, 30, ch)
        x += pdf.get_string_width(ch)
    pdf.output(str(out))


def _reportlab(path: Path, out: Path, pieces: list[str]) -> None:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen.canvas import Canvas

    name = path.stem
    pdfmetrics.registerFont(TTFont(name, str(path)))
    c = Canvas(str(out), pagesize=(420, 595))
    c.setFont(name, SIZE)
    x = 40.0
    for piece in pieces:
        c.drawString(x, 500, piece)
        data = getattr(piece, "__shapeData__", None)
        x += (
            sum(d.x_advance for d in data) * SIZE / 1000
            if data
            else pdfmetrics.stringWidth(piece, name, SIZE)
        )
    c.save()


def reportlab_default(w: Word, path: Path, out: Path) -> None:
    _reportlab(path, out, [w.text])


def reportlab_shaped(w: Word, path: Path, out: Path) -> None:
    """Shape each part separately, in reading order, because ReportLab shapes one script at a time."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont, shapeStr

    pdfmetrics.registerFont(TTFont(path.stem, str(path)))
    words = w.text.split(" ")
    if w.rtl:
        words.reverse()
    pieces: list[str] = []
    for i, word in enumerate(words):
        if i:
            pieces.append(" ")
        pieces.append(shapeStr(word, path.stem, SIZE))
    _reportlab(path, out, pieces)


def reportlab_reshaper(w: Word, path: Path, out: Path) -> None:
    """The well-known workaround, which does look right in a library that never shapes."""
    import arabic_reshaper
    from bidi.algorithm import get_display

    _reportlab(path, out, [get_display(arabic_reshaper.reshape(w.text))])


def reportlab_bidi(w: Word, path: Path, out: Path) -> None:
    """Hebrew turned around by hand, which is right for the letters but leaves vowel points loose."""
    from bidi.algorithm import get_display

    _reportlab(path, out, [get_display(w.text)])


def _matplotlib(text: str, path: Path | None, out: Path, fonttype: int = 42) -> None:
    import matplotlib

    matplotlib.use("agg")
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties

    with matplotlib.rc_context({"pdf.fonttype": fonttype}), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fig = plt.figure(figsize=(5, 2))
        fp = FontProperties(fname=str(path), size=SIZE) if path else FontProperties(size=SIZE)
        fig.text(0.05, 0.5, text, fontproperties=fp)
        fig.savefig(out)
        plt.close(fig)


def matplotlib_raw(w: Word, path: Path, out: Path) -> None:
    _matplotlib(w.text, path, out)


def matplotlib_type3(w: Word, path: Path, out: Path) -> None:
    _matplotlib(w.text, path, out, fonttype=3)


def matplotlib_reshaper(w: Word, path: Path, out: Path) -> None:
    import arabic_reshaper
    from bidi.algorithm import get_display

    _matplotlib(get_display(arabic_reshaper.reshape(w.text)), path, out)


def matplotlib_no_font(w: Word, path: Path, out: Path) -> None:
    _matplotlib(w.text, None, out)


def fpdf2_no_font(w: Word, path: Path, out: Path) -> None:
    fpdf2_default(w, font("NotoSans"), out)


def reportlab_no_font(w: Word, path: Path, out: Path) -> None:
    _reportlab(font("NotoSans"), out, [w.text])


def _family(path: Path) -> str:
    from fontTools.ttLib import TTFont

    names = TTFont(path)["name"]
    return str(names.getDebugName(16) or names.getDebugName(1))


def cairo_plain(w: Word, path: Path, out: Path) -> None:
    """Cairo's simple text call, which draws one glyph per character."""
    import cairo

    surface = cairo.PDFSurface(str(out), 420, 595)
    c = cairo.Context(surface)
    c.select_font_face(_family(path))
    c.set_font_size(SIZE)
    c.move_to(40, 100)
    c.show_text(w.text)
    surface.finish()


def weasyprint(w: Word, path: Path, out: Path) -> None:
    import logging

    from weasyprint import HTML

    logging.getLogger("weasyprint").setLevel(logging.ERROR)
    logging.getLogger("fontTools").setLevel(logging.ERROR)
    HTML(string=html(w, path)).write_pdf(str(out))


def html(w: Word, path: Path) -> str:
    return (
        f'<!doctype html><html lang="{w.lang}" dir="{"rtl" if w.rtl else "ltr"}"><meta charset="utf-8">'
        f"<style>@font-face{{font-family:T;src:url('{path.as_uri()}')}}"
        f"@page{{size:A5;margin:1cm}}body{{font:{SIZE}pt/2.2 T}}</style><p>{w.text}</p></html>"
    )


def fodt(w: Word, path: Path) -> str:
    """A flat OpenDocument file for LibreOffice."""
    fam = _family(path)
    fonts = f'fo:font-family="{fam}" style:font-family-asian="{fam}" style:font-family-complex="{fam}"'
    size = f'fo:font-size="{SIZE}pt" style:font-size-asian="{SIZE}pt" style:font-size-complex="{SIZE}pt"'
    lang = f'fo:language="{w.lang}" style:language-asian="{w.lang}" style:language-complex="{w.lang}"'
    mode = 'style:writing-mode="rl-tb" fo:text-align="start"' if w.rtl else ""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
        'office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.text">'
        '<office:automatic-styles><style:style style:name="P" style:family="paragraph">'
        f"<style:paragraph-properties {mode}/><style:text-properties {fonts} {size} {lang}/>"
        "</style:style></office:automatic-styles><office:body><office:text>"
        f'<text:p text:style-name="P">{w.text}</text:p></office:text></office:body></office:document>'
    )


def pillow_image(w: Word, path: Path, out: Path) -> None:
    """A picture of text inside a PDF: there is nothing to read."""
    from PIL import Image, ImageDraw, ImageFont

    im = Image.new("RGB", (900, 200), "white")
    ImageDraw.Draw(im).text((40, 60), w.text, font=ImageFont.truetype(str(path), 48), fill="black")
    im.save(out)


Maker = Callable[[Word, Path, Path], None]
MAKERS: dict[str, Maker] = {
    f.__name__.replace("_", "-"): f
    for f in (
        fpdf2_default, fpdf2_shaped, fpdf2_letters, fpdf2_no_font, reportlab_default,
        reportlab_shaped, reportlab_reshaper, reportlab_bidi, reportlab_no_font, matplotlib_raw, matplotlib_type3,
        matplotlib_reshaper, matplotlib_no_font, cairo_plain, weasyprint, pillow_image,
    )
}


def word(script: str, key: str) -> Word:
    return next(w for w in WORDS if (w.script, w.key) == (script, key))

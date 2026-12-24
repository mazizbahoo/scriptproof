"""Two small PDFs with the same words: one drawn letter by letter, one shaped."""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

import pikepdf

from .fontfile import LoadedFont
from .shaping import Glyph, nominal, shape

LINES = ("हिन्दी", "बिक्री रसीद", "कुल राशि")  # Hindi, sales receipt, total amount


def demo_font() -> bytes:
    return files("scriptproof").joinpath("data/demo.ttf").read_bytes()


def write_pdf(path: Path, data: bytes, lines: tuple[str, ...], script: str, shaped: bool, size: float = 40) -> None:
    """Write lines of text in one font, with or without shaping, the way PDF libraries do."""
    font = LoadedFont(data)
    page_text: list[str] = []
    letters: dict[int, str] = {}
    widths: dict[int, float] = {}
    height = size * (1.7 * len(lines) + 0.7)
    y = height + size * 0.3
    for line in lines:
        y -= size * 1.7
        glyphs = shape(font, line, script) if shaped else nominal(font, line)
        x = size
        for i, g in enumerate(glyphs):
            if text := _text_of(glyphs, i, line):
                letters.setdefault(g.gid, text)
            widths[g.gid] = font.hb.get_glyph_h_advance(g.gid) * 1000 / font.upem
            page_text.append(
                f"1 0 0 1 {x + g.dx * size / 1000:.3f} {y + g.dy * size / 1000:.3f} Tm <{g.gid:04X}> Tj")
            x += g.advance * size / 1000
    pdf = pikepdf.new()
    N, D = pikepdf.Name, pikepdf.Dictionary
    name = N("/" + font.ps_name)
    descriptor = pdf.make_indirect(D(
        Type=N.FontDescriptor, FontName=name, Flags=4, FontBBox=[-1000, -500, 2000, 1200], ItalicAngle=0,
        Ascent=900, Descent=-400, CapHeight=700, StemV=80, FontFile2=pdf.make_stream(data, Length1=len(data))))
    inner = pdf.make_indirect(D(
        Type=N.Font, Subtype=N.CIDFontType2, BaseFont=name, CIDToGIDMap=N.Identity, FontDescriptor=descriptor,
        CIDSystemInfo=D(Registry=pikepdf.String("Adobe"), Ordering=pikepdf.String("Identity"), Supplement=0),
        W=[item for gid, width in sorted(widths.items()) for item in (gid, [round(width, 2)])]))
    outer = pdf.make_indirect(D(
        Type=N.Font, Subtype=N.Type0, BaseFont=name, Encoding=N("/Identity-H"), DescendantFonts=[inner],
        ToUnicode=pdf.make_stream(_to_unicode(letters))))
    page = pdf.add_blank_page(page_size=(size * 9, height))
    page.obj.Resources = D(Font=D(F1=outer))
    page.obj.Contents = pdf.make_stream(f"BT /F1 {size} Tf\n{chr(10).join(page_text)}\nET".encode())
    pdf.docinfo["/Producer"] = "ScriptProof demo"
    pdf.save(path)


def _text_of(glyphs: list[Glyph], i: int, line: str) -> str:
    """The characters a glyph stands for. In a group of glyphs, the first one stands for all of them."""
    start = glyphs[i].cluster
    if i and glyphs[i - 1].cluster == start:
        return ""
    after = [g.cluster for g in glyphs if g.cluster > start]
    return line[start : min(after, default=len(line))]


def _to_unicode(letters: dict[int, str]) -> bytes:
    rows = "\n".join(f"<{gid:04X}> <{text.encode('utf-16-be').hex().upper()}>" for gid, text in sorted(letters.items()))
    return (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        "/CMapName /Adobe-Identity-UCS def /CMapType 2 def\n"
        "1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
        f"{len(letters)} beginbfchar\n{rows}\nendbfchar\n"
        "endcmap CMapName currentdict /CMap defineresource pop end end"
    ).encode()


def make(folder: Path) -> tuple[Path, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    broken, fixed = folder / "broken.pdf", folder / "fixed.pdf"
    write_pdf(broken, demo_font(), LINES, "Deva", shaped=False)
    write_pdf(fixed, demo_font(), LINES, "Deva", shaped=True)
    return broken, fixed

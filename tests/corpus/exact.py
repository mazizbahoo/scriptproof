"""A PDF with exactly the glyphs and places HarfBuzz gives, as Chrome and WeasyPrint write them.

Works without either of them, so the cases that need a certain font run everywhere.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import pikepdf

from scriptproof.fontfile import LoadedFont
from scriptproof.scripts import split_runs
from scriptproof.shaping import Glyph, shape

SIZE = 24


def shaped(path: Path, text: str) -> list[Glyph]:
    """One run of text. Glyphs are in the order they stand in, from the left."""
    f = LoadedFont.open(path)
    runs = [shape(f, r.text, r.script, r.direction) for r in split_runs(text)]
    rtl = any(r.direction == "rtl" for r in split_runs(text))
    return [g for run in (reversed(runs) if rtl else runs) for g in run]


def exact_pdf(path: Path, text: str, out: Path, glyphs: Iterable[Glyph] | None = None, producer: str = "",
              named: bool = True) -> Path:
    """Draws `glyphs`, or the shaped text. With `named`, the file says which character each plain glyph is."""
    f = LoadedFont.open(path)
    drawn = list(glyphs if glyphs is not None else shaped(path, text))
    names: dict[int, str] = {}
    for code, gid in sorted(f.cmap.items()):
        names.setdefault(gid, chr(code))
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(900, 200))
    N, D = pikepdf.Name, pikepdf.Dictionary
    called = N("/ABCDEF+" + (f.ps_name or path.stem))
    rows = [f"<{g:04x}> <{t.encode('utf-16-be').hex()}>" for g, t in names.items() if g in {x.gid for x in drawn}]
    table = pdf.make_stream(f"begincmap\n{len(rows)} beginbfchar\n{chr(10).join(rows)}\nendbfchar\nendcmap".encode())
    descendant = D(Type=N.Font, Subtype=N.CIDFontType2, BaseFont=called, DW=0, CIDToGIDMap=N.Identity,
                   W=[x for g in {x.gid for x in drawn} for x in (g, [round(f.advance(g), 3)])],
                   CIDSystemInfo=D(Registry=pikepdf.String("Adobe"), Ordering=pikepdf.String("Identity"), Supplement=0),
                   FontDescriptor=D(Type=N.FontDescriptor, FontName=called, Flags=4,
                                    FontFile2=pdf.make_stream(path.read_bytes())))
    page.obj.Resources = D(Font=D(F=D(Type=N.Font, Subtype=N.Type0, BaseFont=called, Encoding=N("/Identity-H"),
                                      DescendantFonts=[descendant])))
    if named:
        page.obj.Resources.Font.F.ToUnicode = table
    pen, commands, height, at = 0.0, [], None, 0.0
    for g in drawn:  # one command for each stretch of glyphs at the same height, moved by numbers in between
        x = pen + g.dx
        if g.dy != height:
            commands.append(f"{']TJ' if commands else ''} 1 0 0 1 {20 + x * SIZE / 1000:.4f} {100 + g.dy * SIZE / 1000:.4f} Tm [")
            height, at = g.dy, x
        elif abs(at - x) > 0.01:
            commands.append(f"{at - x:.3f}")
            at = x
        commands.append(f"<{g.gid:04x}>")
        at += f.advance(g.gid)
        pen += g.advance
    commands.append("]TJ")
    page.obj.Contents = pdf.make_stream(f"BT /F {SIZE} Tf {' '.join(commands)} ET".encode())
    if producer:
        pdf.docinfo["/Producer"] = producer
    pdf.save(out)
    return out


def box_pdf(path: Path, text: str, out: Path) -> Path:
    """Every character is drawn with glyph 0, the box, and the file still says which one was meant."""
    f = LoadedFont.open(path)
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(900, 200))
    N, D = pikepdf.Name, pikepdf.Dictionary
    called = N("/ABCDEF+" + (f.ps_name or path.stem))
    rows = [f"<{i:04x}> <{c.encode('utf-16-be').hex()}>" for i, c in enumerate(text, 1)]
    descendant = D(Type=N.Font, Subtype=N.CIDFontType2, BaseFont=called, DW=round(f.advance(0)),
                   CIDToGIDMap=pdf.make_stream(bytes(2 * len(text) + 2)),
                   CIDSystemInfo=D(Registry=pikepdf.String("Adobe"), Ordering=pikepdf.String("Identity"), Supplement=0),
                   FontDescriptor=D(Type=N.FontDescriptor, FontName=called, Flags=4,
                                    FontFile2=pdf.make_stream(path.read_bytes())))
    page.obj.Resources = D(Font=D(F=D(
        Type=N.Font, Subtype=N.Type0, BaseFont=called, Encoding=N("/Identity-H"), DescendantFonts=[descendant],
        ToUnicode=pdf.make_stream(f"begincmap\n{len(rows)} beginbfchar\n{chr(10).join(rows)}\nendbfchar\nendcmap".encode()))))
    codes = "".join(f"{i:04x}" for i in range(1, len(text) + 1))
    page.obj.Contents = pdf.make_stream(f"BT /F {SIZE} Tf 20 100 Td <{codes}> Tj ET".encode())
    pdf.save(out)
    return out

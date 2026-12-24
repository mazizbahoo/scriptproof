"""A PDF whose font has PostScript outlines, made from a TrueType test font.

None of the test fonts come in this form, but Adobe, Apple and many Indian foundry fonts do.
"""

from __future__ import annotations

import io
from pathlib import Path

import pikepdf
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.qu2cuPen import Qu2CuPen
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.ttLib import TTFont, newTable

from .fonts import CACHE


def to_cff(path: Path) -> Path:
    # Kept apart from the other test fonts, or programs that look fonts up by name would find both.
    out = CACHE / "cff" / f"{path.stem}.otf"
    if out.exists():
        return out
    out.parent.mkdir(exist_ok=True)
    f = TTFont(path)
    glyphs, order, widths = f.getGlyphSet(), f.getGlyphOrder(), f["hmtx"].metrics
    strings = {}
    for name in order:
        pen = T2CharStringPen(widths[name][0], glyphs)
        glyphs[name].draw(Qu2CuPen(pen, 0.5, all_cubic=True))
        strings[name] = pen.getCharString()
    fb = FontBuilder(font=f)
    fb.isTTF = False
    del f["glyf"], f["loca"]
    f.sfntVersion = "OTTO"
    f["maxp"] = newTable("maxp")
    f["maxp"].tableVersion, f["maxp"].numGlyphs = 0x00005000, len(order)
    fb.setupCFF("TestCFF-Regular", {}, strings, {})
    f.save(out)
    return out


def cff_pdf(path: Path, text: str, out: Path, cid_keyed: bool) -> tuple[Path, Path]:
    from fontTools import subset

    from scriptproof.fontfile import LoadedFont
    from scriptproof.shaping import shape

    source = to_cff(path)
    glyphs = shape(LoadedFont.open(source), text, "Deva")
    options = subset.Options(layout_features=[], notdef_outline=True, desubroutinize=True)
    f = TTFont(source)
    order = f.getGlyphOrder()
    s = subset.Subsetter(options)
    s.populate(glyphs=[order[g.gid] for g in glyphs])
    s.subset(f)
    new = f.getGlyphOrder()
    codes = [new.index(order[g.gid]) for g in glyphs]
    if cid_keyed:
        top = f["CFF "].cff.topDictIndex[0]
        cids = [0, *(100 + i for i in range(1, len(new)))]
        names = [f"cid{c:05d}" if c else ".notdef" for c in cids]
        strings = top.CharStrings.charStrings
        top.CharStrings.charStrings = {n: strings[o] for n, o in zip(names, new, strict=True)}
        from fontTools.cffLib import FDArrayIndex, FDSelect, FontDict

        top.ROS = ("Adobe", "Identity", 0)
        fd = FontDict()
        fd.setCFF2(False)
        fd.Private = top.Private
        array = FDArrayIndex()
        array.append(fd)
        select = FDSelect()
        select.format = 0
        select.gidArray = [0] * len(new)
        top.FDArray, top.FDSelect = array, select
        top.CharStrings.fdArray, top.CharStrings.fdSelect = array, select
        for i in range(len(new)):
            top.CharStrings.charStringsIndex[i].fdSelectIndex = 0
        del top.Private
        top.charset = names
        f.setGlyphOrder(names)
        codes = [cids[c] for c in codes]
    cff = io.BytesIO()
    f["CFF "].cff.compile(cff, f)
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(300, 300))
    N, D = pikepdf.Name, pikepdf.Dictionary
    program = pdf.make_stream(cff.getvalue(), Subtype=N.CIDFontType0C)
    descendant = D(Type=N.Font, Subtype=N.CIDFontType0, BaseFont=N("/ABCDEF+TestCFF-Regular"), DW=600,
                   CIDSystemInfo=D(Registry=pikepdf.String("Adobe"), Ordering=pikepdf.String("Identity"), Supplement=0),
                   FontDescriptor=D(Type=N.FontDescriptor, FontName=N("/ABCDEF+TestCFF-Regular"), Flags=4, FontFile3=program))
    page.obj.Resources = D(Font=D(F=D(Type=N.Font, Subtype=N.Type0, BaseFont=N("/ABCDEF+TestCFF-Regular"),
                                      Encoding=N("/Identity-H"), DescendantFonts=[descendant])))
    page.obj.Contents = pdf.make_stream(
        b"BT /F 24 Tf 20 200 Td <" + b"".join(b"%04x" % c for c in codes) + b"> Tj ET")
    pdf.save(out)
    return out, source

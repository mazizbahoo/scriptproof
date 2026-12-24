"""How a byte in a PDF leads to a glyph. A wrong turn here makes a good letter look like a missing one."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pikepdf
import pytest
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

from scriptproof.check import Options, check_pdf
from scriptproof.model import Report
from scriptproof.pdf import UnreadablePdf, read_runs
from tests.corpus.fonts import font
from tests.unit.test_reading import make

N, D = pikepdf.Name, pikepdf.Dictionary
LETTERS = {".notdef": None, "A": "A", "quoteright": "’", "fi": "ﬁ", "adieresis": "ä", "Asmall": "B"}


def drawn(names: dict[str, str | None], cff: bool = True, cmap: dict[int, str] | None = None) -> bytes:
    """A small font with these glyph names, drawn like these characters of Noto Sans."""
    source = TTFont(font("NotoSans"))
    chars, glyphs = source.getBestCmap(), source.getGlyphSet()
    made: dict[str, Any] = {}
    for name, char in names.items():
        whole = DecomposingRecordingPen(glyphs)
        glyphs[chars[ord(char)] if char else ".notdef"].draw(whole)
        pen: Any = T2CharStringPen(600, glyphs) if cff else TTGlyphPen(None)
        whole.replay(pen)
        made[name] = pen.getCharString() if cff else pen.glyph()
    fb = FontBuilder(source["head"].unitsPerEm, isTTF=not cff)
    fb.setupGlyphOrder(list(names))
    fb.setupCharacterMap(cmap or {})
    if cff:
        fb.setupCFF("Test", {}, made, {})
    else:
        fb.setupGlyf(made)
    fb.setupHorizontalMetrics({n: (600, 0) for n in names})
    fb.setupHorizontalHeader()
    fb.setupPost()
    out = io.BytesIO()
    fb.save(out)
    return out.getvalue()


def bare(data: bytes) -> bytes:
    """Only the CFF table."""
    return TTFont(io.BytesIO(data)).getTableData("CFF ")


def simple(tmp_path: Path, codes: bytes, program: bytes, encoding: Any, kind: str = "Type1", flags: int = 32) -> Path:
    pdf = pikepdf.new()
    stream = pdf.make_stream(program)
    if kind == "Type1":
        stream.Subtype = N.Type1C
    descriptor = D(Type=N.FontDescriptor, FontName=N("/ABCDEF+Test"), Flags=flags)
    descriptor[f"/FontFile{3 if kind == 'Type1' else 2}"] = stream
    f = D(Type=N.Font, Subtype=N("/" + kind), BaseFont=N("/ABCDEF+Test"), FirstChar=0, Widths=[600] * 256,
          FontDescriptor=descriptor)
    if encoding is not None:
        f.Encoding = encoding
    return make(tmp_path, b"BT /F 20 Tf 20 200 Td <" + codes.hex().encode() + b"> Tj ET", D(Font=D(F=f)), pdf)


def composite(tmp_path: Path, codes: bytes, program: bytes, encoding: Any, pdf: pikepdf.Pdf, truetype: bool = False,
              to_unicode: dict[int, str] | None = None, name: str = "Test") -> Path:
    stream = pdf.make_stream(program)
    if not truetype:
        stream.Subtype = N.OpenType if program[:4] == b"OTTO" else N.CIDFontType0C
    descriptor = D(Type=N.FontDescriptor, FontName=N(f"/ABCDEF+{name}"), Flags=4)
    descriptor["/FontFile2" if truetype else "/FontFile3"] = stream
    below = D(Type=N.Font, Subtype=N.CIDFontType2 if truetype else N.CIDFontType0, BaseFont=N(f"/ABCDEF+{name}"), DW=600,
              CIDSystemInfo=D(Registry=pikepdf.String("Adobe"), Ordering=pikepdf.String("Identity"), Supplement=0),
              FontDescriptor=descriptor)
    f = D(Type=N.Font, Subtype=N.Type0, BaseFont=N(f"/ABCDEF+{name}"), Encoding=encoding, DescendantFonts=[below])
    if to_unicode:
        rows = "".join(f"<{c:04x}> <{t.encode('utf-16-be').hex()}>\n" for c, t in to_unicode.items())
        f.ToUnicode = pdf.make_stream(f"begincmap\n{len(to_unicode)} beginbfchar\n{rows}endbfchar\nendcmap".encode())
    return make(tmp_path, b"BT /F 20 Tf 20 200 Td <" + codes.hex().encode() + b"> Tj ET", D(Font=D(F=f)), pdf)


def gids(path: Path) -> list[int | None]:
    return [g.gid for r in read_runs(path) for g in r.glyphs]


def codes(report: Report) -> list[str]:
    return [f.code for f in report.findings]


@pytest.mark.parametrize("encoding, text", [
    (N.WinAnsiEncoding, b"A\x92\xe4"),
    (N.MacRomanEncoding, b"A\xd5\x8a"),
    (D(Type=N.Encoding, BaseEncoding=N.WinAnsiEncoding, Differences=[1, N("/fi")]), b"A\x92\xe4"),
    (D(Type=N.Encoding, Differences=[1, N("/quoteright"), N("/adieresis")]), b"A\x01\x02"),
])
@pytest.mark.parametrize("kind", ["Type1", "TrueType"])
def test_named_encodings_find_the_glyph_by_its_name(tmp_path: Path, kind: str, encoding: Any, text: bytes) -> None:
    """Acrobat, Quartz and LaTeX write quotes, dashes and ligatures this way."""
    program = drawn(LETTERS, cff=kind == "Type1", cmap={65: "A"})
    out = simple(tmp_path, text, bare(program) if kind == "Type1" else program, encoding, kind)
    assert gids(out) == [1, 2, 4]
    assert check_pdf(out).verdict.value == "ok"


def test_a_truetype_font_without_a_table_of_characters(tmp_path: Path) -> None:
    f = TTFont(io.BytesIO(drawn(LETTERS, cff=False)))
    del f["cmap"]
    data = io.BytesIO()
    f.save(data)
    assert gids(simple(tmp_path, b"A\x92", data.getvalue(), N.WinAnsiEncoding, "TrueType")) == [1, 2]
    assert gids(simple(tmp_path, b"\x01\x02", data.getvalue(), None, "TrueType", flags=4)) == [1, 2]


def test_a_command_inside_a_list_of_letters_is_a_damaged_page(tmp_path: Path) -> None:
    with pytest.raises(UnreadablePdf, match="page 1"):
        list(read_runs(make(tmp_path, b"BT /F 10 Tf [(A) Tj (B)] TJ ET")))


def test_a_name_the_font_does_not_have_is_missing(tmp_path: Path) -> None:
    out = simple(tmp_path, b"A\xe9", bare(drawn(LETTERS)), N.WinAnsiEncoding)
    assert gids(out) == [1, 0]
    assert codes(check_pdf(out)) == ["SP002"]


def test_an_expert_font_is_not_judged_by_standard_names(tmp_path: Path) -> None:
    """The code for "a" draws a small capital, whose name only the expert table knows."""
    f = TTFont(io.BytesIO(drawn(LETTERS)))
    f["CFF "].cff.topDictIndex[0].Encoding = "ExpertEncoding"
    data = io.BytesIO()
    f.save(data)
    out = simple(tmp_path, b"a", bare(data.getvalue()), None, flags=4)
    assert gids(out) == [None]
    assert "SP002" not in codes(check_pdf(out))


def test_an_encoding_written_inside_the_file_is_read(tmp_path: Path) -> None:
    """Haru writes UTF-8 codes with a table of its own."""
    pdf = pikepdf.new()
    table = pdf.make_stream(
        b"/CIDInit /ProcSet findresource begin\nbegincmap\n/CMapName /Own def\n2 begincodespacerange\n<00> <7F>\n"
        b"<C280> <DFBF>\nendcodespacerange\n2 begincidrange\n<41> <42> 1\n<C3A4> <C3A5> 4\nendcidrange\n"
        b"1 begincidchar\n<C480> 3\nendcidchar\nendcmap\n",
        Type=N.CMap, CMapName=N("/Own"))
    out = composite(tmp_path, b"A\xc3\xa4\xc4\x80", drawn(LETTERS, cff=False, cmap={65: "A"}), table, pdf, truetype=True)
    assert gids(out) == [1, 4, 3]


def keyed(names: dict[str, str | None], cids: list[int]) -> bytes:
    """The same font with numbers for names."""
    from fontTools.cffLib import FDArrayIndex, FDSelect, FontDict

    f = TTFont(io.BytesIO(drawn(names)))
    top = f["CFF "].cff.topDictIndex[0]
    called = [f"cid{c:05d}" if c else ".notdef" for c in cids]
    strings = top.CharStrings.charStrings
    top.CharStrings.charStrings = {n: strings[o] for n, o in zip(called, names, strict=True)}
    top.ROS = ("Adobe", "Identity", 0)
    fd = FontDict()
    fd.setCFF2(False)
    fd.Private = top.Private
    array, select = FDArrayIndex(), FDSelect()
    array.append(fd)
    select.format, select.gidArray = 0, [0] * len(cids)
    top.FDArray, top.FDSelect = array, select
    top.CharStrings.fdArray, top.CharStrings.fdSelect = array, select
    for i in range(len(cids)):
        top.CharStrings.charStringsIndex[i].fdSelectIndex = 0
    del top.Private
    top.charset = called
    f.setGlyphOrder(called)
    out = io.BytesIO()
    f.save(out)
    return out.getvalue()


def test_glyph_numbers_of_a_keyed_opentype_font(tmp_path: Path) -> None:
    program = keyed({".notdef": None, "A": "A", "B": "B"}, [0, 700, 43281])
    out = composite(tmp_path, b"\x02\xbc\xa9\x11", program, N("/Identity-H"), pikepdf.new())
    assert gids(out) == [1, 2]


def test_a_letter_stored_as_glyph_0_is_not_a_missing_one(tmp_path: Path) -> None:
    """Some programs put a real letter first, where other fonts keep the box for missing ones."""
    program = keyed({".notdef": "ﬀ", "A": "A"}, [0, 1])
    out = composite(tmp_path, b"\0\0\0\1", bare(program), N("/Identity-H"), pikepdf.new(), to_unicode={0: "ﬀ", 1: "A"})
    assert codes(check_pdf(out)) == []


def test_a_box_for_a_named_character_is_still_missing(tmp_path: Path) -> None:
    program = keyed({".notdef": None, "A": "A"}, [0, 1])
    out = composite(tmp_path, b"\0\0\0\1", bare(program), N("/Identity-H"), pikepdf.new(), to_unicode={0: "ﬀ", 1: "A"})
    assert codes(check_pdf(out)) == ["SP002"]


def test_an_unusual_mark_for_missing_letters_is_known_from_the_full_font(tmp_path: Path) -> None:
    """Tiro fonts draw a question mark in an oval, which has no frame of straight lines."""
    names = {".notdef": "?", "A": "A"}
    out = composite(tmp_path, b"\0\0\0\1", bare(keyed(names, [0, 1])), N("/Identity-H"), pikepdf.new(),
                    to_unicode={0: "ﬀ", 1: "A"})
    full = TTFont(io.BytesIO(drawn(names, cmap={65: "A"})))
    builder = FontBuilder(font=full)
    builder.setupNameTable({"familyName": "Test", "styleName": "Regular", "psName": "Test"})
    full.save(tmp_path / "Test.otf")
    options = Options(fonts=[tmp_path / "Test.otf"], use_installed=False)
    assert codes(check_pdf(out, options)) == ["SP002"]


def test_one_mark_for_two_letters_is_a_mark_for_missing_ones(tmp_path: Path) -> None:
    out = simple(tmp_path, b"A\xe9\xe8", bare(drawn({**LETTERS, ".notdef": "?"})), N.WinAnsiEncoding)
    assert codes(check_pdf(out)) == ["SP002"]


@pytest.mark.parametrize("name, hidden", [("HiddenHorzOCR", True), ("GlyphLessFont", True), ("Test", False)])
def test_the_layer_that_scanners_add_for_searching_is_not_drawn(tmp_path: Path, name: str, hidden: bool) -> None:
    """The words they read lie over the picture, in a font known by its name that draws nothing."""
    program = bare(drawn({".notdef": " "}))
    out = composite(tmp_path, b"\0A\0B", program, N("/Identity-H"), pikepdf.new(), to_unicode={65: "A", 66: "B"}, name=name)
    assert ("SP002" not in codes(check_pdf(out))) == hidden


# Files that are odd or damaged


def one_page(out: Path, fonts: dict[str, Any], content: bytes) -> Path:
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(300, 100))
    page.obj.Resources = D(Font=D(**{k: pdf.make_indirect(v()) for k, v in fonts.items()}))
    page.obj.Contents = pdf.make_stream(content)
    pdf.save(out)
    return out


def helvetica() -> Any:
    return D(Type=N.Font, Subtype=N.Type1, BaseFont=N.Helvetica)


def test_an_unreadable_command_is_skipped(tmp_path: Path) -> None:
    out = one_page(tmp_path / "t.pdf", {"F1": helvetica}, b"BT /F1 24 Tf 20 40 Td \xa6\xff (Good) Tj ET")
    assert check_pdf(out).verdict.value == "ok"


def test_text_in_a_font_that_cannot_be_loaded_is_not_judged_with_the_one_before(tmp_path: Path) -> None:
    def broken() -> Any:
        return D(Type=N.Font, Subtype=N.Type0, BaseFont=N.Odd, Encoding=N("/Identity-H"), DescendantFonts=pikepdf.Array([]))

    out = one_page(tmp_path / "t.pdf", {"F1": helvetica, "F2": broken}, b"BT /F1 24 Tf 20 40 Td (Good) Tj /F2 24 Tf <0001> Tj ET")
    report = check_pdf(out)
    assert (report.verdict.value, codes(report)) == ("unchecked", ["SP007"])
    assert "Odd" in report.findings[0].message


@pytest.mark.parametrize("matrix", [[1, 0, 0, 1, 0, 0], [1e-9, 0, 0, 1e-9, 0, 0], [-0.001, 0, 0, 0.001, 0, 0]])
def test_a_font_with_an_impossible_size_is_no_crash(tmp_path: Path, matrix: list[float]) -> None:
    from fontTools.cffLib import CFFFontSet

    data = bare(drawn(LETTERS))
    source = TTFont(io.BytesIO(drawn(LETTERS)))
    fonts: CFFFontSet = source["CFF "].cff
    fonts.topDictIndex[0].FontMatrix = matrix
    out = io.BytesIO()
    source.save(out)
    assert bare(out.getvalue()) != data
    made = simple(tmp_path, b"A", bare(out.getvalue()), N.WinAnsiEncoding)
    assert check_pdf(made).verdict.value in ("ok", "unchecked")


def test_forms_inside_forms_without_end(tmp_path: Path) -> None:
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(300, 100))
    inner = pdf.make_stream(b"BT /F1 24 Tf (Deep) Tj ET", Type=N.XObject, Subtype=N.Form, BBox=[0, 0, 9, 9])
    inner.Resources = D(Font=D(F1=helvetica()))
    for _ in range(1500):
        inner = pdf.make_stream(b"/X Do", Type=N.XObject, Subtype=N.Form, BBox=[0, 0, 9, 9], Resources=D(XObject=D(X=inner)))
    page.obj.Resources = D(XObject=D(X=inner))
    page.obj.Contents = pdf.make_stream(b"/X Do")
    pdf.save(tmp_path / "t.pdf")
    with pytest.raises(UnreadablePdf, match="inside each other"):
        check_pdf(tmp_path / "t.pdf")


def test_a_font_with_a_damaged_table_name(tmp_path: Path) -> None:
    data = bytearray(font("NotoSansThai").read_bytes())
    at = data.index(b"GSUB")
    data[at + 1] = 0xF5
    (tmp_path / "odd.ttf").write_bytes(data)
    from tests.corpus.exact import exact_pdf

    out = exact_pdf(font("NotoSansThai"), "ไทย", tmp_path / "t.pdf")
    with pikepdf.open(out) as pdf:
        descendant = pdf.pages[0].Resources.Font.F.DescendantFonts[0]
        descendant.FontDescriptor.FontFile2 = pdf.make_stream(bytes(data))
        pdf.save(tmp_path / "odd.pdf")
    assert check_pdf(tmp_path / "odd.pdf", Options(use_installed=False)).verdict.value in ("ok", "unchecked")

"""Reading PDFs: every library stores text differently, and all must give the same glyphs."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pikepdf
import pytest

from scriptproof.fontfile import LoadedFont
from scriptproof.pdf import DrawnRun, read_runs
from scriptproof.scripts import split_runs
from scriptproof.shaping import nominal, shape
from tests.corpus.build import LIBRARY_BUGS, MATPLOTLIB_SHAPES, PLAIN, SHAPED
from tests.corpus.fonts import font
from tests.corpus.samples import SAMPLES, WAYS


def keys_drawn(runs: list[DrawnRun]) -> Counter[str]:
    found: Counter[str] = Counter()
    for run in runs:
        for g in run.glyphs:
            assert run.font.program is not None and g.gid is not None
            if key := run.font.program.outline_key(g.gid):
                found[key] += 1
    return found


def keys_wanted(text: str, name: str, shaped: bool) -> Counter[str]:
    f = LoadedFont.open(font(name))
    glyphs = (
        [g for r in split_runs(text) for g in shape(f, r.text, r.script, r.direction)]
        if shaped
        else nominal(f, text)
    )
    return Counter(k for g in glyphs if (k := f.outline_key(g.gid)))


def test_every_library_gives_back_the_glyphs_it_drew(corpus: Path, labels: list[dict[str, Any]]) -> None:
    wrong, seen = [], Counter()
    for r in labels:
        way = r["way"]
        if way not in PLAIN | SHAPED or (way, r["script"], r["key"]) in LIBRARY_BUGS:
            continue
        plain = way in PLAIN or (way == "matplotlib-raw" and not MATPLOTLIB_SHAPES)
        seen[way] += 1
        if keys_drawn(list(read_runs(corpus / r["file"]))) != keys_wanted(r["text"], r["font"], not plain):
            wrong.append(r["file"])
    assert seen["fpdf2-default"] > 60 and seen["reportlab-default"] > 60 and seen["matplotlib-raw"] > 60
    assert wrong == []


def test_sample_files_from_other_programs() -> None:
    """Files kept in the repo, for machines without Chromium, LibreOffice, Cairo or WeasyPrint."""
    rows = json.loads((SAMPLES / "labels.json").read_text("utf-8"))
    assert {r["way"] for r in rows} == set(WAYS)
    wrong = [r["file"] for r in rows if keys_drawn(list(read_runs(SAMPLES / r["file"])))
             != keys_wanted(r["text"], r["font"], r["way"] != "cairo-plain")]
    assert wrong == []


def test_letters_that_old_matplotlib_stores_as_drawings(tmp_path: Path) -> None:
    pdf = pikepdf.new()
    drawing = pdf.make_stream(b"0 0 500 500 re f", Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Form, BBox=[0, 0, 500, 500])
    out = make(tmp_path, b"q 1 0 0 1 18 72 cm q 0.024 0 0 0.024 0 0 cm /F1-NotoSansDevanagari-Regular-uni0939 Do Q "
               b"q 0.024 0 0 0.024 12 0 cm /F1-NotoSansDevanagari-Regular-uni093F Do Q Q",
               pikepdf.Dictionary(XObject=pikepdf.Dictionary({
                   "/F1-NotoSansDevanagari-Regular-uni0939": drawing, "/F1-NotoSansDevanagari-Regular-uni093F": drawing})), pdf)
    runs = list(read_runs(out))
    assert [(g.text, g.x, g.y) for r in runs for g in r.glyphs] == [("ह", 18, 72), ("ि", 30, 72)]
    assert {(r.font.name, r.font.kind, round(r.size, 3)) for r in runs} == {("NotoSansDevanagari-Regular", "Type3", 24)}


def make(tmp_path: Path, content: bytes, resources: pikepdf.Dictionary | None = None, pdf: pikepdf.Pdf | None = None) -> Path:
    pdf = pdf or pikepdf.new()
    page = pdf.add_blank_page(page_size=(300, 300))
    page.obj.Contents = pdf.make_stream(content)
    page.obj.Resources = resources or pikepdf.Dictionary(Font=pikepdf.Dictionary(F=pikepdf.Dictionary(
        Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica,
        Encoding=pikepdf.Name.WinAnsiEncoding, FirstChar=65, Widths=[500, 600, 700])))
    out = tmp_path / "t.pdf"
    pdf.save(out)
    return out


def places(path: Path) -> list[tuple[str, float, float]]:
    return [(g.text or "?", round(g.x, 3), round(g.y, 3)) for r in read_runs(path) for g in r.glyphs]


def test_positions_follow_every_text_operator(tmp_path: Path) -> None:
    # Widths are A 500, B 600, C 700 thousandths; the font size is 10.
    out = make(tmp_path, b"BT /F 10 Tf 12 TL 20 200 Td (AB) Tj (C) ' 3 1 (AA) \" ET")
    assert places(out) == [
        ("A", 20, 200), ("B", 25, 200),
        ("C", 20, 188),
        ("A", 20, 176), ("A", 26, 176),  # one extra unit after each character
    ]


def test_kerning_scaling_and_rise_move_the_glyphs(tmp_path: Path) -> None:
    out = make(tmp_path, b"BT /F 10 Tf 50 Tz 0 100 Td [(A) -200 (B)] TJ 100 Tz 4 Ts (C) Tj ET")
    assert places(out) == [("A", 0, 100), ("B", 3.5, 100), ("C", 6.5, 104)]


def test_matrices_stack_and_unwind(tmp_path: Path) -> None:
    out = make(tmp_path, b"q 2 0 0 2 10 10 cm BT /F 10 Tf 1 0 0 1 5 5 Tm (A) Tj ET Q BT /F 10 Tf 1 1 Td (B) Tj ET")
    assert places(out) == [("A", 20, 20), ("B", 1, 1)]


def test_text_inside_a_form_is_read(tmp_path: Path) -> None:
    pdf = pikepdf.new()
    helv = pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                              BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding)
    form = pdf.make_stream(b"BT /G 10 Tf 0 0 Td (A) Tj ET", Type=pikepdf.Name.XObject,
                           Subtype=pikepdf.Name.Form, BBox=[0, 0, 100, 100], Matrix=[1, 0, 0, 1, 7, 9],
                           Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(G=helv)))
    out = make(tmp_path, b"q 1 0 0 1 100 0 cm /X Do Q", pikepdf.Dictionary(XObject=pikepdf.Dictionary(X=form)), pdf)
    assert places(out) == [("A", 107, 9)]


def test_a_form_that_draws_itself_does_not_hang(tmp_path: Path) -> None:
    pdf = pikepdf.new()
    form = pdf.make_stream(b"/X Do", Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Form, BBox=[0, 0, 9, 9])
    form.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(X=form))
    assert places(make(tmp_path, b"/X Do", form.Resources, pdf)) == []


def test_invisible_text_is_marked(tmp_path: Path) -> None:
    out = make(tmp_path, b"BT /F 10 Tf 3 Tr (A) Tj 0 Tr (B) Tj ET")
    assert [(r.text, r.visible) for r in read_runs(out)] == [("A", False), ("B", True)]


def test_compact_fonts_are_read(tmp_path: Path) -> None:
    """OpenType fonts with PostScript outlines, which are stored as a bare CFF table."""
    from tests.corpus.cff import cff_pdf

    path = font("NotoSansDevanagari")
    text = "हिन्दी"
    for keyed in (False, True):
        out, source = cff_pdf(path, text, tmp_path / f"cff{keyed}.pdf", cid_keyed=keyed)
        f = LoadedFont.open(source)
        want = [f.outline_key(g.gid) for g in shape(f, text, "Deva")]
        (run,) = read_runs(out)
        assert run.font.program is not None
        assert [run.font.program.outline_key(g.gid or 0) for g in run.glyphs] == want


def test_type_1_fonts_are_read() -> None:
    """LibreOffice turns fonts with PostScript outlines into Type 1. Made with the font from cff.py."""
    from tests.corpus.cff import to_cff

    f = LoadedFont.open(to_cff(font("NotoSansDevanagari")))
    want = [g.gid for g in shape(f, "हिन्दी", "Deva")]
    runs = [r for r in read_runs(SAMPLES / "other" / "libreoffice-type1.pdf")]
    glyphs = [(r.font.program, g.gid) for r in runs for g in r.glyphs][-len(want):]
    assert all(p is not None and g for p, g in glyphs)
    assert [f.find(p, g) for p, g in glyphs if p and g] == want


def test_a_glyph_is_still_found_when_its_curves_were_rewritten() -> None:
    """The same letter as quadratic and as cubic curves has different points but the same shape."""
    from tests.corpus.cff import to_cff

    old = LoadedFont.open(font("NotoSansDevanagari"))
    new = LoadedFont.open(to_cff(font("NotoSansDevanagari")))
    gids = [old.cmap[ord(c)] for c in "कखगघ"]
    assert [old.outline_key(g) for g in gids] != [new.outline_key(g) for g in gids]
    assert [new.find(old, g) for g in gids] == gids


def test_different_letters_are_not_taken_for_each_other() -> None:
    f = LoadedFont.open(font("NotoSansThai"))
    other = LoadedFont.open(font("NotoSansLao"))
    assert f.find(other, other.cmap[ord("ລ")]) is None


def test_a_font_that_is_not_embedded_still_gives_its_text(tmp_path: Path) -> None:
    fd = pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type0, BaseFont=pikepdf.Name("/STSong-Light"),
                            Encoding=pikepdf.Name("/UniGB-UCS2-H"), DescendantFonts=[pikepdf.Dictionary(
                                Type=pikepdf.Name.Font, Subtype=pikepdf.Name.CIDFontType0,
                                BaseFont=pikepdf.Name("/STSong-Light"),
                                CIDSystemInfo=pikepdf.Dictionary(Registry=pikepdf.String("Adobe"), Ordering=pikepdf.String("GB1"), Supplement=4))])
    out = make(tmp_path, b"BT /F 10 Tf <4E2D6587> Tj ET", pikepdf.Dictionary(Font=pikepdf.Dictionary(F=fd)))
    (run,) = read_runs(out)
    assert run.text == "中文" and run.font.program is None


@pytest.mark.parametrize("text, want", [
    ("Invoice 1024: हिन्दी", [("Invoice 1024: ", "Latn", "ltr"), ("हिन्दी", "Deva", "ltr")]),
    ("فاتورة 1024 ريال", [("فاتورة ", "Arab", "rtl"), ("1024", "Arab", "ltr"), (" ريال", "Arab", "rtl")]),
    ("می\u200cشود", [("می\u200cشود", "Arab", "rtl")]),
    ("مُحَمَّد", [("مُحَمَّد", "Arab", "rtl")]),
    ("ශ්\u200dරී", [("ශ්\u200dරී", "Sinh", "ltr")]),
    ("(हिन्दी)", [("(हिन्दी)", "Deva", "ltr")]),
    ("12.5", [("12.5", "Zyyy", "ltr")]),
    ("", []),
])
def test_text_is_split_by_script(text: str, want: list[tuple[str, str, str]]) -> None:
    assert [(r.text, r.script, r.direction) for r in split_runs(text)] == want

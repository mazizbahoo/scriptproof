"""The words around a finding: what was quoted, what it says, and whether its fix can work."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from scriptproof.check import Options, check_pdf
from scriptproof.cli import _Printer, show
from scriptproof.fontfile import LoadedFont
from scriptproof.model import Finding, Report
from tests.corpus.fonts import font, original


def look(path: Path, *names: str, expect: str | None = None) -> Report:
    return check_pdf(path, Options(fonts=[font(n) for n in names], use_installed=False, expect=expect))


def codes(report: Report) -> list[str]:
    return [f.code for f in report.findings]


def by_reportlab(name: str, texts: list[str], out: Path, shaped: bool) -> Path:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont, shapeStr
    from reportlab.pdfgen.canvas import Canvas

    pdfmetrics.registerFont(TTFont(name, str(font(name))))
    c = Canvas(str(out), pagesize=(600, 60 + 40 * len(texts)))
    c.setFont(name, 20)
    for i, text in enumerate(texts):
        c.drawString(20, 30 + 40 * i, shapeStr(text, name, 20) if shaped else text)
    c.save()
    return out


def by_fpdf2(texts: list[tuple[str, str]], out: Path, shaping: bool, fallback: str = "", **how: str) -> Path:
    from fpdf import FPDF

    pdf = FPDF()
    for name in {n for n, _ in texts} | ({fallback} - {""}):
        pdf.add_font(name, "", str(font(name)))
    if fallback:
        pdf.set_fallback_fonts([fallback])
    pdf.add_page()
    if shaping:
        pdf.set_text_shaping(True, **how)  # type: ignore[arg-type]
    for name, text in texts:
        pdf.set_font(name, size=16)
        pdf.multi_cell(0, 10, text, new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(out))
    return out


# Numbers and Latin words that ReportLab turns around










def test_hand_joined_text_that_looks_right_is_not_sent_to_shape_str(tmp_path: Path) -> None:
    from arabic_reshaper import reshape
    from bidi import get_display

    text = get_display(reshape("المبلغ الإجمالي 1,299.50 ريال"))
    out = by_reportlab("NotoNaskhArabic", [text], tmp_path / "t.pdf", shaped=False)
    (finding,) = look(out, "NotoNaskhArabic").findings
    assert finding.code == "SP004"
    assert "looks right" in finding.fix and "turns the numbers" in finding.fix and "pass the plain text to shapeStr" not in finding.fix


# Fixes that were applied already


def test_thai_after_shape_str_is_not_sent_to_shape_str(tmp_path: Path) -> None:
    out = by_reportlab("Sarabun", ["support@example.com ปู่ย่าน้ำแข็ง ญี่ปุ่น"], tmp_path / "t.pdf", shaped=True)
    report = look(out, "Sarabun")
    assert report.findings
    for finding in report.findings:
        assert "one script at a time" in finding.fix and "canvas.drawString" not in finding.fix




def test_accents_typed_as_marks_get_their_own_words(tmp_path: Path) -> None:
    text = "Ki\u0301nh gu\u031b\u0309i quy\u0301 kha\u0301ch"
    for make in (lambda out: by_fpdf2([("NotoSans", text)], out, shaping=False),
                 lambda out: by_reportlab("NotoSans", [text], out, shaped=False)):
        (finding,) = look(make(tmp_path / "t.pdf"), "NotoSans").findings
        assert finding.code == "SP001" and "ccents" in finding.message and "owel signs" not in finding.message
        assert 'unicodedata.normalize("NFC", text)' in finding.fix


def test_accents_in_a_font_that_is_not_here_are_no_reason_to_give_up(tmp_path: Path) -> None:
    out = by_fpdf2([("NotoSans", "cafe\u0301")], tmp_path / "t.pdf", shaping=False)
    assert look(out).verdict.value == "ok"


# Letters that the font lacks






def test_a_simple_line_that_lacks_one_sign_is_not_called_too_short(tmp_path: Path) -> None:
    out = by_reportlab("NotoSans", ["Итого к оплате 12 990 \U0001e950."], tmp_path / "t.pdf", shaped=False)
    assert codes(look(out, "NotoSans")) == ["SP002"]


def test_boxes_are_not_also_called_unshaped(tmp_path: Path) -> None:
    """Every letter is a box. Shaping would give the same boxes."""
    from tests.corpus.exact import box_pdf

    report = look(box_pdf(font("NotoSans"), "ยอดขาย", tmp_path / "t.pdf"), "NotoSans", "NotoSansThai")
    assert codes(report) == ["SP002"]


# Finding the font


def test_bold_from_a_variable_font_is_recognised(tmp_path: Path) -> None:
    """The styles of a variable font have letters that differ by a hair, and rounding hides which is which."""
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont

    source = original("NotoSansDevanagari")
    tt = TTFont(source)
    instantiateVariableFont(tt, {"wght": 700, "wdth": 100}, inplace=True)
    tt.save(tmp_path / "bold.ttf")
    bold, style = LoadedFont.open(tmp_path / "bold.ttf"), LoadedFont.open(source, 0, {"wght": 700, "wdth": 100})
    lost = [chr(c) for c, g in bold.cmap.items() if bold.outline_key(g) and style.find(bold, g) is None]
    assert lost == []


def test_a_font_to_look_for_is_named_as_its_file_is(tmp_path: Path) -> None:
    out = by_fpdf2([("NotoNastaliqUrdu", "اردو میں رسید")], tmp_path / "t.pdf", shaping=True)
    (finding,) = look(out).findings
    assert finding.code == "SP007" and "--font PATH" in finding.fix
    assert "scriptproof fonts install nastaliq" in finding.fix and "--font" in finding.fix


def test_right_to_left_text_is_quoted_as_it_reads(tmp_path: Path) -> None:
    text = "الفاتورة جاهزة"
    out = by_fpdf2([("NotoNaskhArabic", text)], tmp_path / "t.pdf", shaping=True)
    (finding,) = look(out).findings
    assert finding.text == text
    wrong = by_fpdf2([("NotoNaskhArabic", "الفاتورة جاهزة")], tmp_path / "w.pdf", shaping=False)
    assert "الفاتورة" in look(wrong).findings[0].text




def test_urdu_that_almost_vanishes_is_described(tmp_path: Path) -> None:
    out = by_fpdf2([("NotoNastaliqUrdu", "اردو میں رسید")], tmp_path / "t.pdf", shaping=False)
    (finding,) = look(out, "NotoNastaliqUrdu").findings
    assert finding.code == "SP001" and "almost nothing" in finding.message


# How it is printed


def test_a_remark_after_a_code_sample_is_not_part_of_it() -> None:
    stream = io.StringIO()
    report = Report("a.pdf", None, findings=[
        Finding("SP001", "error", 1, "x", "Thai", "Message.", "Do this:\nimport x\nx.go()\n\nThen look again.", {})])
    show(report, _Printer(stream))
    out = stream.getvalue().splitlines()
    assert "      x.go()" in out and "    Then look again." in out


# Fonts with a name in an old Chinese encoding


@pytest.mark.parametrize("missing", [False, True])
def test_a_font_name_that_is_not_unicode_is_no_reason_to_skip_its_text(tmp_path: Path, missing: bool) -> None:
    import pikepdf

    out = by_fpdf2([("Hind", "हिन्दी")], tmp_path / "t.pdf", shaping=False)
    data = out.read_bytes()
    assert b"/MPDFAA+Hind" in data
    name = b"/" + b"".join(b"#%02X" % b for b in "黑体".encode("gb18030"))
    with pikepdf.open(io.BytesIO(data.replace(b"/MPDFAA+Hind-Regular", name.ljust(20)).replace(b"/MPDFAA+Hind", name.ljust(12)))) as pdf:
        pdf.save(tmp_path / "g.pdf")
    report = look(tmp_path / "g.pdf", *([] if missing else ["Hind"]))
    assert "no font" not in " ".join(f.message for f in report.findings)
    assert [(f.code, f.level) for f in report.findings] == [("SP007", "info") if missing else ("SP001", "error")]

"""Numbers and Latin words in right-to-left lines. ReportLab's shapeStr turns them around with the rest."""

from __future__ import annotations

from pathlib import Path

import pytest

from scriptproof.check import Options, check_pdf
from scriptproof.model import Report
from scriptproof.order import direction
from tests.corpus.build import available
from tests.corpus.exact import exact_pdf
from tests.corpus.fonts import font
from tests.unit.test_marks import by_fpdf2


def by_reportlab(name: str, out: Path, *pieces: str) -> Path:
    """The pieces next to each other from the left, each shaped by a call of its own."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont, shapeStr
    from reportlab.pdfgen.canvas import Canvas

    pdfmetrics.registerFont(TTFont(name, str(font(name))))
    canvas, x = Canvas(str(out)), 60.0
    canvas.setFont(name, 24)
    for piece in pieces:
        shaped = shapeStr(piece, name, 24, force=True)
        canvas.drawString(x, 700, shaped)
        x += sum(d.x_advance for d in shaped.__shapeData__) * 24 / 1000
    canvas.save()
    return out


def look(path: Path, name: str, expect: str | None = None) -> Report:
    return check_pdf(path, Options(fonts=[font(name)], use_installed=False, expect=expect))


def codes(report: Report) -> list[str]:
    return [f.code for f in report.findings]


@pytest.mark.parametrize("number, answer", [
    ("1,250", "right"), ("052,1", "turned"), ("000,1", "turned"), ("1,250.00", "right"), ("00.052,1", "turned"),
    ("1.250,75", None), ("57,052.1", None), ("1,25,000", "right"), ("000,52,1", "turned"),
    ("24/12/2026", "right"), ("6202/21/42", "turned"), ("2026-12-24", "right"), ("42-21-6202", "turned"),
    ("1250", None), ("0521", None), ("0300", None), ("12.50", None), ("05.21", None), ("573,42", None),
    ("99.573,42", None), ("14:30", None), ("052-1234567", None), ("10.0.0.1", None), ("7", None), ("PDF", None),
    ("۱۲۵۰", None), ("٠٥٢٬١", "turned"), ("١٬٢٥٠", "right"),
])
def test_what_a_number_says_about_its_direction(number: str, answer: str | None) -> None:
    assert direction(number) == answer


@pytest.mark.parametrize("name, text, drawn, meant", [
    ("Amiri", "المبلغ 1,250 ريال", "052,1", "1,250"),
    ("Amiri", "المبلغ 24,375.50", "05.573,42", "24,375.50"),
    ("NotoSansHebrew", "תאריך 24/12/2026", "6202/21/42", "24/12/2026"),
    ("NotoNastaliqUrdu", "کل رقم 1,250 روپے", "052,1", "1,250"),
])
def test_a_number_that_shapestr_turned_around_is_an_error(tmp_path: Path, name: str, text: str, drawn: str, meant: str) -> None:
    report = look(by_reportlab(name, tmp_path / "t.pdf", text), name)
    assert report.verdict.value == "broken"
    (finding,) = [f for f in report.findings if f.level == "error"]
    assert finding.code == "SP003"
    assert finding.text == meant  # findings give text in typing order
    assert f"{drawn} should be {meant}" in finding.message
    assert "shapeStr" in finding.fix


@pytest.mark.parametrize("name, text", [
    ("Amiri", "رقم الطلب 1257"), ("Amiri", "فاتورة PDF جديدة"), ("NotoSansHebrew", "סכום 1257 לתשלום"),
    ("NotoNastaliqUrdu", "کل رقم 1257 روپے"), ("Vazirmatn", "مبلغ ۱۲۵۷ ریال"),
])
def test_a_number_that_may_be_turned_around_is_not_called_ok(tmp_path: Path, name: str, text: str) -> None:
    out = by_reportlab(name, tmp_path / "t.pdf", text)
    report = look(out, name)
    assert (report.verdict.value, codes(report)) == ("unchecked", ["SP007"])
    assert "--expect" in report.findings[0].fix
    told = look(out, name, text)
    assert told.verdict.value == "broken"
    assert "SP003" in codes(told) and "SP005" not in codes(told)


def test_the_same_line_drawn_in_pieces_is_fine(tmp_path: Path) -> None:
    for i, pieces in enumerate((("ريال", " ", "1,250", " ", "المبلغ"), ("1257", " ", "رقم الطلب"), ("جديدة", " ", "PDF", " ", "فاتورة"))):
        report = look(by_reportlab("Amiri", tmp_path / f"{i}.pdf", *pieces), "Amiri")
        assert (report.verdict.value, codes(report)) == ("ok", [])


def test_one_number_that_runs_the_right_way_speaks_for_the_rest(tmp_path: Path) -> None:
    """Someone who turned the text around with care, as with python-bidi, and had it drawn as one piece."""
    from bidi.algorithm import get_display
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen.canvas import Canvas

    pdfmetrics.registerFont(TTFont("NotoSansHebrew", str(font("NotoSansHebrew"))))
    canvas = Canvas(str(tmp_path / "t.pdf"))
    canvas.setFont("NotoSansHebrew", 24)
    canvas.drawString(60, 700, str(get_display("סכום 1,250 לתשלום")))
    canvas.drawString(60, 600, str(get_display("הזמנה 1257 לתשלום")))
    canvas.save()
    report = look(tmp_path / "t.pdf", "NotoSansHebrew")
    assert (report.verdict.value, codes(report)) == ("ok", [])


@pytest.mark.parametrize("text", [
    "المبلغ 1,250 ريال", "رقم الطلب 1257", "تاريخ 2026-12-24", "تاريخ 24/12/2026", "هاتف 052-1234567", "فاتورة PDF جديدة"])
def test_other_programs_get_no_complaint_about_good_numbers(tmp_path: Path, text: str) -> None:
    for out in (by_fpdf2("Amiri", text, tmp_path / "f.pdf"), exact_pdf(font("Amiri"), text, tmp_path / "e.pdf")):
        assert (look(out, "Amiri").verdict.value, codes(look(out, "Amiri"))) == ("ok", [])
        told = look(out, "Amiri", text)
        assert (told.verdict.value, codes(told)) == ("ok", [])


def test_text_turned_around_with_a_slice(tmp_path: Path) -> None:
    """`text[::-1]` puts Hebrew letters right and every number wrong."""
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.add_font("F", fname=font("NotoSansHebrew"))
    pdf.set_font("F", size=24)
    pdf.cell(text="סכום לתשלום 1,250.00"[::-1])
    pdf.output(str(tmp_path / "t.pdf"))
    report = look(tmp_path / "t.pdf", "NotoSansHebrew")
    assert codes(report) == ["SP003"]
    assert "[::-1]" in report.findings[0].fix


def test_expected_numbers_drawn_backwards_are_named_as_that(tmp_path: Path) -> None:
    """Without punctuation only the given text shows it. Its digits used to be found from the wrong side."""
    out = by_reportlab("Vazirmatn", tmp_path / "t.pdf", "مبلغ ۱۲۵۷ ریال")
    report = look(out, "Vazirmatn", "مبلغ ۱۲۵۷ ریال")
    (finding,) = [f for f in report.findings if f.level == "error"]
    assert finding.code == "SP003" and "۷۵۲۱ should be ۱۲۵۷" in finding.message


def test_the_advice_to_use_shapestr_warns_about_numbers(tmp_path: Path) -> None:
    """Following the advice for unshaped text must not break the numbers next to it."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen.canvas import Canvas

    pdfmetrics.registerFont(TTFont("Amiri", str(font("Amiri"))))
    for text, warned in (("المبلغ 1,250 ريال", True), ("فاتورة جديدة", False)):
        canvas = Canvas(str(tmp_path / "t.pdf"))
        canvas.setFont("Amiri", 24)
        canvas.drawString(60, 700, text)
        canvas.save()
        (finding,) = look(tmp_path / "t.pdf", "Amiri").findings
        assert finding.code == "SP001" and "shapeStr" in finding.fix
        assert ("numbers" in finding.fix) is warned


def paragraph(name: str, text: str, out: Path) -> Path:
    """ReportLab's Paragraph shapes each word well and sets the words from left to right."""
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate

    pdfmetrics.registerFont(TTFont(name, str(font(name))))
    style = ParagraphStyle("body", fontName=name, fontSize=20, leading=40, shaping=1)
    SimpleDocTemplate(str(out)).build([Paragraph(text, style)])
    return out


@pytest.mark.parametrize("name, text", [
    ("Amiri", "المبلغ 1,250 ريال"), ("Amiri", "المبلغ 1,250"), ("NotoSansHebrew", "סכום 1257 לתשלום"),
    ("Amiri", "المبلغ الإجمالي للفاتورة"),
])
def test_words_in_the_wrong_order_around_a_number(tmp_path: Path, name: str, text: str) -> None:
    out = paragraph(name, text, tmp_path / "t.pdf")
    assert codes(look(out, name, text)) == ["SP003"]


@pytest.mark.parametrize("text", [
    "المبلغ 1,250 ريال", "المبلغ: 1,250", "Total المبلغ 1,250 USD", "1,250 ريال", "من 5 إلى 12 يوم 5", "فاتورة PDF جديدة"])
def test_words_in_the_right_order_around_a_number(tmp_path: Path, text: str) -> None:
    """In a line that is mostly English, Arabic words before and after a Latin one run from left to right."""
    if not available()["weasyprint"]:
        pytest.skip("WeasyPrint or Pango is not installed")
    from weasyprint import HTML

    for way in ("rtl", "ltr"):
        out = tmp_path / f"{way}.pdf"
        HTML(string=f"<html dir={way}><style>@font-face{{font-family:T;src:url({font('Amiri').as_uri()})}}"
                    f"body{{font:20px T}}</style><p>{text}").write_pdf(str(out))
        told = look(out, "Amiri", text)
        assert (told.verdict.value, codes(told)) == ("ok", []), way


@pytest.mark.parametrize("producer, level", [
    ("Skia/PDF m140", None), ("WeasyPrint 70.0", None), ("LibreOffice 25.2", None), ("SomeWriter 1.0", "warning"),
    ("ReportLab PDF Library", "error")])
def test_a_code_with_a_zero_in_front_is_no_proof(tmp_path: Path, producer: str, level: str | None) -> None:
    """052,5 can be 5,250 turned around or a part number. Browsers and word processors set numbers right by themselves."""
    out = exact_pdf(font("Amiri"), "قطعة 052,5 جديدة", tmp_path / "t.pdf", producer=producer)
    assert [f.level for f in look(out, "Amiri").findings if f.code == "SP003"] == ([level] if level else [])


def test_an_amount_that_cannot_be_read_forwards_is_proof_whoever_made_the_file(tmp_path: Path) -> None:
    out = exact_pdf(font("Amiri"), "المبلغ 00.052,1 ريال", tmp_path / "t.pdf", producer="SomeWriter 1.0")
    assert [(f.code, f.level) for f in look(out, "Amiri").findings] == [("SP003", "error")]


def test_numbers_that_run_both_ways_give_a_warning(tmp_path: Path) -> None:
    out = exact_pdf(font("Amiri"), "المبلغ 1,250 ريال رقم 052,5", tmp_path / "t.pdf", producer="SomeWriter 1.0")
    assert [(f.code, f.level) for f in look(out, "Amiri").findings] == [("SP003", "warning")]

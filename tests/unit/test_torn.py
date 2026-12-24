"""fpdf2 with shaping leaves out what its font lacks and then tears the next word apart."""

from __future__ import annotations

from pathlib import Path

import pytest

from scriptproof.check import Options, check_pdf
from scriptproof.model import Report
from tests.corpus.fonts import font


def by_fpdf2(name: str, text: str, out: Path, *more: str) -> Report:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    for f in (name, *more):
        pdf.add_font(f, fname=font(f))
    pdf.set_font(name, size=24)
    pdf.set_text_shaping(True)
    pdf.set_fallback_fonts(list(more))
    pdf.cell(text=text)
    pdf.output(str(out))
    return check_pdf(out, Options(fonts=[font(f) for f in (name, *more)], use_installed=False))


@pytest.mark.parametrize("name, text, torn", [
    ("NotoSans", "Total → हिन्दी", "हिन्दी"),
    ("NotoSansThai", "ใบเสร็จ 日本 รับเงิน", "รับเงิน"),
    ("NotoSansDevanagari", "हिन्दी தமிழ் Tamil", "Tamil"),
    ("Hind", "ABC עברית कुल", "कुल"),
])
def test_a_word_torn_apart_after_missing_letters_is_broken(tmp_path: Path, name: str, text: str, torn: str) -> None:
    report = by_fpdf2(name, text, tmp_path / "t.pdf")
    assert [(f.code, f.level, f.text) for f in report.findings if f.level != "info"] == [("SP002", "error", torn)]
    assert "set_fallback_fonts" in report.findings[0].fix


def test_the_advice_mends_it(tmp_path: Path) -> None:
    report = by_fpdf2("NotoSansDevanagari", "हिन्दी தமிழ் Tamil", tmp_path / "t.pdf", "NotoSansTamil")
    assert (report.verdict.value, report.findings) == ("ok", [])


@pytest.mark.parametrize("name, text", [
    ("TiroKannada", "ವಿದ್ಯಾರ್ಥಿಗಳು ಕೃಷ್ಣಾ"), ("YatraOne", "विद्यार्थियों अप्रैल"), ("NotoSansBengali", "বিক্রয় চালান"),
    ("Gulzar", "کل رقم 1,250 روپے"), ("NotoSans", "AVAVA To. 1,250.00 fi"),
])
def test_wide_places_that_the_font_asks_for_are_fine(tmp_path: Path, name: str, text: str) -> None:
    report = by_fpdf2(name, text, tmp_path / "t.pdf")
    assert (report.verdict.value, report.findings) == ("ok", [])


def test_spaced_out_letters_are_fine(tmp_path: Path) -> None:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.add_font("F", fname=font("NotoSans"))
    pdf.set_font("F", size=24)
    pdf.set_text_shaping(True)
    pdf.set_char_spacing(12)
    pdf.cell(text="AVATAR To")
    pdf.output(str(tmp_path / "t.pdf"))
    assert check_pdf(tmp_path / "t.pdf").findings == []


@pytest.mark.parametrize("angle, text, codes", [
    (0, "Total:\tहिन्दी", ["SP002"]), (90, "Total → हिन्दी", ["SP002"]), (90, "हिन्दी Total 1250", []), (35, "विद्यार्थियों 1,250", [])])
def test_tabs_and_turned_pages(tmp_path: Path, angle: int, text: str, codes: list[str]) -> None:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.add_font("F", fname=font("NotoSansDevanagari"))
    pdf.set_font("F", size=24)
    pdf.set_text_shaping(True)
    pdf.set_xy(60, 100)
    with pdf.rotation(angle):
        pdf.cell(text=text)
    pdf.output(str(tmp_path / "t.pdf"))
    options = Options(fonts=[font("NotoSansDevanagari")], use_installed=False)
    assert [f.code for f in check_pdf(tmp_path / "t.pdf", options).findings] == codes


@pytest.mark.parametrize("pages", [1, 12])
def test_the_room_kept_for_the_page_count_is_no_tear(tmp_path: Path, pages: int) -> None:
    """fpdf2 keeps as much room for {nb} as those four characters take, whatever number comes in."""
    from fpdf import FPDF

    for text in ("Page {nb}, AVA", "(1/{nb})", "पृष्ठ {nb}। हिन्दी", "{nb}AV To"):
        pdf = FPDF()
        pdf.add_font("F", fname=font("NotoSansDevanagari"))
        pdf.set_font("F", size=24)
        pdf.set_text_shaping(True)
        for _ in range(pages):
            pdf.add_page()
            pdf.cell(text=text)
        pdf.output(str(tmp_path / "t.pdf"))
        options = Options(fonts=[font("NotoSansDevanagari")], use_installed=False)
        assert check_pdf(tmp_path / "t.pdf", options).findings == [], text

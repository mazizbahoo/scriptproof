"""SP003 to SP007, and checking against a text given with --expect."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from scriptproof.check import Options, check_pdf
from scriptproof.model import Finding, Report, Verdict
from tests.corpus.build import MATPLOTLIB_SHAPES
from tests.corpus.fonts import STATIC, font
from tests.corpus.makers import MAKERS, word

FONTS = Options(font_dirs=[STATIC], use_installed=False)
new_matplotlib = pytest.mark.skipif(not MATPLOTLIB_SHAPES, reason="this matplotlib doesn't shape text")
NO_FONTS = Options(use_installed=False)


def make(tmp_path: Path, way: str, name: str, text: str, rtl: bool = False) -> Path:
    out = tmp_path / f"{way}.pdf"
    MAKERS[way](replace(word("Devanagari", "name"), text=text, font=name, rtl=rtl), font(name), out)
    return out


def found(report: Report) -> list[tuple[str, str]]:
    return [(f.code, f.level) for f in report.findings]


def only(report: Report) -> Finding:
    (finding,) = report.findings
    return finding


# SP003: right-to-left text drawn backwards


@new_matplotlib
def test_arabic_reversed_twice_is_backwards(corpus: Path, labels: list[dict[str, Any]]) -> None:
    """The well-known arabic_reshaper + python-bidi recipe in matplotlib 3.11, which already shapes."""
    rows = [r for r in labels if r["way"] == "matplotlib-reshaper" and r["script"] in ("Arabic", "Persian")
            and r["expected"] == "broken"]
    assert len(rows) == 7
    errors = {r["file"]: {c for c, level in found(check_pdf(corpus / r["file"], FONTS)) if level == "error"} for r in rows}
    assert errors == {r["file"]: {"SP003"} for r in rows}


@new_matplotlib
def test_backwards_finding_shows_the_word_and_the_fix(corpus: Path) -> None:
    report = check_pdf(corpus / "matplotlib-reshaper_Arabic_invoice.pdf", FONTS)
    finding = next(f for f in report.findings if f.code == "SP003")
    assert finding.text == "فاتورة"
    assert "get_display" in finding.fix


def test_hebrew_direction_shows_in_its_final_letters(corpus: Path) -> None:
    assert only(check_pdf(corpus / "reportlab-default_Hebrew_finals.pdf", FONTS)).code == "SP003"
    assert check_pdf(corpus / "chromium_Hebrew_finals.pdf", FONTS).verdict is Verdict.OK if (
        corpus / "chromium_Hebrew_finals.pdf").exists() else True


def test_hebrew_without_final_letters_is_not_guessed(corpus: Path) -> None:
    for way in ("reportlab-default", "fpdf2-shaped"):
        report = check_pdf(corpus / f"{way}_Hebrew_name.pdf", FONTS)
        assert report.verdict is Verdict.UNCHECKED
        assert only(report).code == "SP007" and "--expect" in only(report).fix


def test_numbers_inside_arabic_are_not_backwards(tmp_path: Path) -> None:
    for text in ("فاتورة 1024 ريال", "فاتورة ١٠٢٤", "دار 12.5%", "(دار)"):
        report = check_pdf(make(tmp_path, "reportlab-shaped", "NotoNaskhArabic", text, rtl=True), FONTS)
        assert not [f for f in report.findings if f.level == "error"], text


# SP004: letters joined by hand


def test_hand_joined_arabic_gets_a_warning_only(corpus: Path) -> None:
    report = check_pdf(corpus / "reportlab-reshaper_Arabic_invoice.pdf", FONTS)
    assert found(report) == [("SP004", "warning")] and report.verdict is Verdict.OK


def test_glyph_names_written_by_browsers_are_not_hand_joined_text(corpus: Path, labels: list[dict[str, Any]]) -> None:
    rows = [r for r in labels if r["library"] in ("chromium", "libreoffice", "weasyprint", "fpdf2")]
    assert [r["file"] for r in rows if "SP004" in [c for c, _ in found(check_pdf(corpus / r["file"], FONTS))]] == []


# SP005: --expect


@pytest.mark.parametrize("way", ["fpdf2-shaped", "reportlab-shaped", "matplotlib-raw", "fpdf2-default"])
def test_expected_text_that_is_there_adds_nothing(way: str, corpus: Path, labels: list[dict[str, Any]]) -> None:
    for r in labels:
        if r["way"] != way or r["expected"] != "ok" or "SP006" in r["codes"]:
            continue
        report = check_pdf(corpus / r["file"], replace(FONTS, expect=r["text"]))
        assert report.verdict is Verdict.OK, (r["file"], report.findings)


def test_expected_text_catches_what_nothing_else_can(corpus: Path, labels: list[dict[str, Any]]) -> None:
    """Letters fpdf2 left out, a conjunct it broke, and the ambiguous words."""
    rows = [r for r in labels if r["codes"] == ["SP005"]
            or (r["file"].startswith(("reportlab-default_Hebrew", "reportlab-default_Gurmukhi", "fpdf2-default_Gurmukhi"))
            and r["expected"] == "broken")]
    assert len(rows) > 20
    missed = {r["file"]: found(check_pdf(corpus / r["file"], replace(FONTS, expect=r["text"]))) for r in rows
              if check_pdf(corpus / r["file"], replace(FONTS, expect=r["text"])).verdict is not Verdict.BROKEN}
    assert missed == {}


def test_a_different_word_is_reported(corpus: Path) -> None:
    report = check_pdf(corpus / "fpdf2-shaped_Devanagari_invoice.pdf", replace(FONTS, expect="क्रय रसीद"))
    finding = only(report)
    assert (finding.code, finding.level, finding.text) == ("SP005", "error", "रसीद")


def test_expected_text_ignores_how_characters_are_composed(tmp_path: Path) -> None:
    import unicodedata

    for name, text in (("NotoSansDevanagari", "लड़का"), ("NotoSansBengali", "কোনো"), ("NotoSans", "Café")):
        out = make(tmp_path, "fpdf2-shaped", name, unicodedata.normalize("NFC", text))
        report = check_pdf(out, replace(FONTS, expect=unicodedata.normalize("NFD", text)))
        assert report.verdict is Verdict.OK, (text, report.findings)


# SP006: marks out of place


def test_loose_vowel_points_get_a_warning(corpus: Path) -> None:
    report = check_pdf(corpus / "reportlab-bidi_Hebrew_points.pdf", FONTS)
    assert found(report) == [("SP006", "warning")]


def test_letters_off_the_line_get_a_warning(corpus: Path) -> None:
    assert ("SP006", "warning") in found(check_pdf(corpus / "reportlab-shaped_Arabic_marks.pdf", FONTS))


def test_well_placed_marks_get_no_warning(corpus: Path, labels: list[dict[str, Any]]) -> None:
    rows = [r for r in labels if r["expected"] == "ok" and "SP006" not in r["codes"]]
    noisy = [r["file"] for r in rows if "SP006" in [c for c, _ in found(check_pdf(corpus / r["file"], FONTS))]]
    assert noisy == []


# SP007: can't check


def test_no_reference_font_is_never_ok(corpus: Path) -> None:
    report = check_pdf(corpus / "fpdf2-shaped_Tamil_invoice.pdf", NO_FONTS)
    finding = only(report)
    assert report.verdict is Verdict.UNCHECKED
    assert (finding.code, finding.level) == ("SP007", "info")
    assert "--font" in finding.fix


def test_type_3_text_names_the_matplotlib_setting(corpus: Path) -> None:
    report = check_pdf(corpus / "matplotlib-type3_Devanagari_name.pdf", FONTS)
    assert report.verdict is Verdict.UNCHECKED
    assert only(report).code == "SP007" and "pdf.fonttype" in only(report).fix


def test_a_picture_of_text_suggests_checking_while_drawing(corpus: Path) -> None:
    report = check_pdf(corpus / "pillow-image_Thai_name.pdf", FONTS)
    assert only(report).code == "SP007" and "scriptproof run" in only(report).fix


# Without the original font there is only a rough test, so it can only warn


@pytest.mark.parametrize("name, text, rtl", [
    ("NotoNaskhArabic", "بيت كبير في لبنان", True), ("NotoSansDevanagari", "हिन्दी की गति", False),
    ("NotoSansBengali", "বিক্রি করি", False)])
def test_without_a_font_broken_text_gets_a_warning(name: str, text: str, rtl: bool, tmp_path: Path) -> None:
    report = check_pdf(make(tmp_path, "reportlab-default", name, text, rtl), NO_FONTS)
    assert ("SP001", "warning") in found(report) and report.verdict is Verdict.UNCHECKED


def test_without_a_font_correct_text_gets_no_warning(corpus: Path, labels: list[dict[str, Any]]) -> None:
    alarms = {}
    for r in labels:
        if r["expected"] == "ok" and "SP006" not in r["codes"]:
            report = check_pdf(corpus / r["file"], NO_FONTS)
            if bad := [c for c in found(report) if c != ("SP007", "info") and c[0] != "SP004"]:
                alarms[r["file"]] = bad
    assert alarms == {}


# Joiners


def test_zero_width_joiners_do_not_confuse_the_check(tmp_path: Path) -> None:
    for name, text, rtl in (("Vazirmatn", "می\u200cشود خانه\u200cها", True), ("NotoSansSinhala", "ශ්\u200dරී", False),
                            ("NotoSansDevanagari", "क्\u200dष", False)):
        report = check_pdf(make(tmp_path, "reportlab-shaped", name, text, rtl), FONTS)
        assert not [f for f in report.findings if f.level == "error"], (text, report.findings)


def test_every_correct_file_passes_with_its_own_text(corpus: Path, labels: list[dict[str, Any]]) -> None:
    """A text that is on the page must never be reported as absent or out of order."""
    rows = [r for r in labels if r["expected"] == "ok" and r["script"] != "Latin"]
    assert len(rows) > 200  # fewer without Chromium, LibreOffice and WeasyPrint
    wrong = {}
    for r in rows:
        report = check_pdf(corpus / r["file"], replace(FONTS, expect=r["text"]))
        if errors := [f.code for f in report.findings if f.level == "error"]:
            wrong[r["file"]] = errors
    assert wrong == {}


def test_a_letter_below_the_line_is_seen_when_the_file_hides_its_text(tmp_path: Path) -> None:
    """ReportLab gives shaped glyphs private codes and leaves the letter after a lowered sign below the line."""
    report = check_pdf(make(tmp_path, "reportlab-shaped", "NotoSansKhmer", "អេស្តូនី"), FONTS)
    assert ("SP006", "warning") in found(report)
    assert check_pdf(make(tmp_path, "fpdf2-shaped", "NotoSansKhmer", "អេស្តូនី"), FONTS).findings == []


def test_a_word_cut_at_its_vowel_mark_is_broken(tmp_path: Path) -> None:
    """fpdf2 shapes the two halves of this Urdu word on their own, so the letters at the cut don't join."""
    file = make(tmp_path, "fpdf2-shaped", "NotoNastaliqUrdu", "گُارانی", rtl=True)
    assert found(check_pdf(file, FONTS)) == [("SP001", "error")]
    assert ("SP001", "error") in found(check_pdf(file, replace(FONTS, expect="گُارانی")))


@pytest.mark.parametrize("way", ["fpdf2-shaped", "matplotlib-raw", "reportlab-shaped"])
def test_nastaliq_words_that_overlap_are_found(tmp_path: Path, way: str) -> None:
    """In this style the end of one word hangs over the start of the next."""
    if way == "matplotlib-raw" and not MATPLOTLIB_SHAPES:
        pytest.skip("this matplotlib doesn't shape text")
    for text in ("کويرا شيني", "اینُکٹیٹٹ"):
        if way == "fpdf2-shaped" and "\u064f" in text:
            continue  # really drawn wrong
        file = make(tmp_path, way, "NotoNastaliqUrdu", text, rtl=True)
        errors = [f for f in check_pdf(file, replace(FONTS, expect=text)).findings if f.level == "error"]
        assert errors == [], text
        assert "SP005" in {f.code for f in check_pdf(file, replace(FONTS, expect="ایران")).findings}

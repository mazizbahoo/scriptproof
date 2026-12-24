"""Vowel marks and two-part vowels in fonts that draw them in ways of their own."""

from __future__ import annotations

from pathlib import Path

import pytest

from scriptproof.check import Options, check_pdf
from scriptproof.model import Report
from tests.corpus.exact import exact_pdf
from tests.corpus.fonts import font


def found(report: Report) -> list[tuple[str, str]]:
    return [(f.code, f.level) for f in report.findings]


@pytest.mark.parametrize("name, text", [
    ("Amiri", "رَبِّ"),
    ("Amiri-Bold", "رَبِّ"),
    ("Almarai", "رَبِّ"),
    ("Amiri", "رَبِّ الْعَالَمِينَ"),
    ("FrankRuhlLibre", "הַשָּׁמַיִם"),
    ("SecularOne", "הַשָּׁמַיִם"),
    ("FrankRuhlLibre", "\u05d4\u05b7\ufb2c\u05b8\u05de\u05b7\u05d9\u05b4\u05dd"),  # with the letter that has its dots built in
    ("TiroTelugu", "విద్యార్థులు"),
    ("HindVadodara", "તમારો"),
    ("Mukta", "राशि को दो"),
])
@pytest.mark.parametrize("named", [True, False])
def test_a_word_drawn_right_gives_no_finding(tmp_path: Path, name: str, text: str, named: bool) -> None:
    out = exact_pdf(font(name), text, tmp_path / "t.pdf", named=named)
    assert [f for f in found(check_pdf(out)) if f[0] != "SP007"] == []


def test_marks_lifted_by_shaping_prove_a_short_arabic_word(tmp_path: Path) -> None:
    """Its two letters don't join, so without the marks this could be another word drawn backwards."""
    out = exact_pdf(font("Amiri"), "رَبِّ", tmp_path / "t.pdf")
    assert check_pdf(out).verdict.value == "ok"


FPDF2_TAKES_APART = "مُعَلِّمٌ جَدِيدٌ"


def by_fpdf2(name: str, text: str, out: Path) -> Path:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.add_font("F", "", str(font(name)))
    pdf.set_font("F", size=30)
    pdf.set_text_shaping(True)
    pdf.cell(0, 20, text)
    pdf.output(str(out))
    return out


@pytest.mark.parametrize("name", ["Tajawal", "Cairo", "Almarai", "ScheherazadeNew", "Lateef", "Amiri"])
def test_letters_that_stand_apart_between_shaped_marks_are_broken(tmp_path: Path, name: str) -> None:
    """fpdf2 shapes the letters before and after a vowel mark by themselves, so they don't join."""
    report = check_pdf(by_fpdf2(name, FPDF2_TAKES_APART, tmp_path / "t.pdf"), Options(fonts=[font(name)]))
    assert found(report) == [("SP001", "error")]
    (finding,) = report.findings
    assert "vowel marks" in finding.fix and "already on" in finding.fix


def test_plain_arabic_from_fpdf2_gets_the_short_advice(tmp_path: Path) -> None:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.add_font("F", "", str(font("Tajawal")))
    pdf.set_font("F", size=30)
    pdf.cell(0, 20, "معلم جديد")
    pdf.output(str(tmp_path / "t.pdf"))
    (finding,) = check_pdf(tmp_path / "t.pdf", Options(fonts=[font("Tajawal")])).findings
    assert finding.code == "SP001" and "set_text_shaping(True)" in finding.fix and "vowel marks" not in finding.fix


def test_a_program_that_shapes_is_not_told_to_use_itself(tmp_path: Path) -> None:
    from scriptproof.fontfile import LoadedFont
    from scriptproof.shaping import nominal

    f = font("Tajawal")
    for producer, name in (("Skia/PDF m140", "Chrome"), ("WeasyPrint 70.0", "WeasyPrint"), ("LibreOffice 25.2", "LibreOffice")):
        out = exact_pdf(f, "", tmp_path / "t.pdf", list(reversed(nominal(LoadedFont.open(f), "معلم"))), producer)
        (finding,) = check_pdf(out).findings
        assert finding.code == "SP001"
        assert finding.fix.startswith(f"{name} shapes text by itself") and "another font" in finding.fix


@pytest.mark.parametrize("text", ["می\u200cشود", "نمی\u200cخواهم", "ا ب ج د", "دار ورد", "أَ\u200cب", "قُرْآن", "ـهـ"])
def test_letters_that_need_not_join_are_not_broken(tmp_path: Path, text: str) -> None:
    for name in ("ScheherazadeNew", "Vazirmatn"):
        out = exact_pdf(font(name), text, tmp_path / "t.pdf")
        assert check_pdf(out).verdict.value != "broken", (name, found(check_pdf(out)))


def test_a_digit_that_looks_like_the_letter_is_no_excuse(tmp_path: Path) -> None:
    """The Tamil digit one is the letter ka. Read as a digit, a loose dot after it would be in place."""
    from scriptproof.fontfile import LoadedFont
    from scriptproof.shaping import nominal

    f = font("Catamaran")
    for text, want in (("கிழக்கு", "SP001"), ("அராவாக்", "SP006")):
        out = exact_pdf(f, "", tmp_path / "t.pdf", nominal(LoadedFont.open(f), text))
        assert [code for code, _ in found(check_pdf(out))] == [want]

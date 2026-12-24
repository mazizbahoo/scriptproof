"""Files made by the three best known JavaScript libraries, by tests/corpus/javascript/make.cjs."""

from __future__ import annotations

from pathlib import Path

import pytest

from scriptproof.check import Options, check_pdf
from scriptproof.model import Report, Verdict
from tests.corpus.fonts import STATIC
from tests.corpus.samples import SAMPLES

ARABIC, HINDI, THAI = "اللغة العربية", "हिन्दी में किताब", "ภาษาไทย ที่นี่"


def look(name: str, expect: str | None = None) -> Report:
    return check_pdf(SAMPLES / "javascript" / f"{name}.pdf",
                     Options(font_dirs=[STATIC], use_installed=False, expect=expect))


def codes(report: Report) -> list[tuple[str, str]]:
    return sorted({(f.code, f.level) for f in report.findings})


@pytest.mark.parametrize(("name", "text"), [
    ("pdfkit-hindi", HINDI), ("pdfkit-thai", THAI), ("pdflib-subset-hindi", HINDI), ("pdflib-subset-thai", THAI)])
def test_correct_files(corpus: Path, name: str, text: str) -> None:
    for expect in (None, text):
        report = look(name, expect)
        assert (report.verdict, codes(report)) == (Verdict.OK, [])


def test_jspdf_does_not_shape_thai(corpus: Path) -> None:
    report = look("jspdf-thai")
    assert codes(report) == [("SP001", "error")]
    assert "jsPDF" in report.findings[0].fix and "Chrome" in report.findings[0].fix


def test_glyphs_with_the_wrong_width_push_letters_apart(corpus: Path) -> None:
    """pdf-lib gives every glyph that isn't in the font's character list the width of a whole em."""
    report = look("pdflib-whole-font-thai")
    assert report.verdict is Verdict.BROKEN and codes(report) == [("SP006", "error")]
    finding = report.findings[0]
    assert "apart" in finding.message and "{ subset: true }" in finding.fix


def test_expected_text_drawn_with_ready_joined_letters_is_there(corpus: Path) -> None:
    assert codes(look("jspdf-arabic")) == codes(look("jspdf-arabic", ARABIC)) == [("SP004", "warning")]
    assert ("SP005", "error") in codes(look("jspdf-arabic", "اللغة الفارسية"))


def test_words_in_the_wrong_order(corpus: Path) -> None:
    """Each word is drawn well, so only the expected text can show it."""
    assert look("pdfkit-arabic").verdict is Verdict.OK
    report = look("pdfkit-arabic", ARABIC)
    assert codes(report) == [("SP003", "error")]
    assert "order" in report.findings[0].message and "PDFKit" in report.findings[0].fix

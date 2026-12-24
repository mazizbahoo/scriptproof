"""SP001 and SP002: text drawn without shaping, and boxes in place of letters."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from scriptproof.check import Options, check_pdf
from scriptproof.model import Report, Verdict
from tests.corpus.fonts import STATIC, font
from tests.corpus.makers import MAKERS, word
from tests.corpus.samples import SAMPLES

FONTS = Options(font_dirs=[STATIC], use_installed=False)


def codes(report: Report, level: str = "error") -> set[str]:
    return {f.code for f in report.findings if f.level == level}


# The 15 cases measured before the project started, with the same words and fonts.
EVIDENCE = {
    "NotoSansDevanagari": "क्षत्रिय हिन्दी", "NotoSansBengali": "বাংলা যুক্তাক্ষর",
    "NotoNaskhArabic": "السلام عليكم", "NotoNastaliqUrdu": "اردو زبان", "NotoSansThai": "ภาษาไทยที่นี่",
}


@pytest.mark.parametrize("name", EVIDENCE)
@pytest.mark.parametrize("way, want", [
    ("fpdf2-default", Verdict.BROKEN), ("reportlab-default", Verdict.BROKEN), ("fpdf2-shaped", Verdict.OK)])
def test_the_evidence_cases(way: str, want: Verdict, name: str, tmp_path: Path) -> None:
    from dataclasses import replace

    out = tmp_path / "t.pdf"
    MAKERS[way](replace(word("Devanagari", "name"), text=EVIDENCE[name], font=name), font(name), out)
    report = check_pdf(out, FONTS)
    assert report.verdict is want, report.findings


def test_correct_files_are_never_called_broken(corpus: Path, labels: list[dict[str, Any]]) -> None:
    good = [r for r in labels if r["expected"] in ("ok", "unchecked")]
    alarms = {r["file"]: codes(check_pdf(corpus / r["file"], FONTS)) for r in good}
    assert len(good) > 250
    assert {k: v for k, v in alarms.items() if v} == {}


def test_unshaped_files_are_called_broken(corpus: Path, labels: list[dict[str, Any]]) -> None:
    rows = [r for r in labels if r["codes"] == ["SP001"]]
    missed = {r["file"]: check_pdf(corpus / r["file"], FONTS).verdict for r in rows
              if codes(check_pdf(corpus / r["file"], FONTS)) != {"SP001"}}
    # Cairo isn't everywhere, so each library that always is has to bring its own share.
    for way in ("fpdf2-default", "fpdf2-letters", "reportlab-default"):
        assert sum(r["way"] == way for r in rows) > 40, way
    # One word that is also a possible correct drawing of another word, and a program that doesn't
    # say which characters the blank glyphs of this font stand for. Both are reported as unchecked.
    allowed = ("_Gurmukhi_invoice.pdf", "cairo-plain_Nastaliq_name.pdf", "cairo-plain_Nastaliq_invoice.pdf")
    assert {k: v for k, v in missed.items() if not k.endswith(allowed)} == {}
    assert set(missed.values()) <= {Verdict.UNCHECKED}


def test_missing_glyphs_are_called_broken(corpus: Path, labels: list[dict[str, Any]]) -> None:
    rows = [r for r in labels if r["codes"] == ["SP002"]]
    missed = [r["file"] for r in rows if "SP002" not in codes(check_pdf(corpus / r["file"], FONTS))]
    assert len(rows) > 25 and {r["library"] for r in rows} == {"reportlab", "matplotlib"}
    assert missed == []


def test_a_page_with_no_text_is_never_ok(corpus: Path) -> None:
    """fpdf2 leaves out letters its font lacks, so nothing in the file shows they existed."""
    assert check_pdf(corpus / "fpdf2-no-font_Thai_name.pdf", FONTS).verdict is Verdict.UNCHECKED
    assert check_pdf(corpus / "pillow-image_Thai_name.pdf", FONTS).verdict is Verdict.UNCHECKED


def test_correct_files_from_other_programs_pass() -> None:
    rows = json.loads((SAMPLES / "labels.json").read_text("utf-8"))
    got = {r["file"]: check_pdf(SAMPLES / r["file"], FONTS).verdict.value for r in rows}
    # The Hebrew words here end in final letters, which is what shows their direction.
    assert got == {r["file"]: r["expected"] for r in rows}


def test_mixed_text_flags_only_the_hindi(corpus: Path) -> None:
    report = check_pdf(corpus / "reportlab-default_Devanagari_mixed.pdf", FONTS)
    (finding,) = report.findings
    assert (finding.code, finding.script, finding.text, finding.page) == ("SP001", "Devanagari", "हिन्दी", 1)


@pytest.mark.parametrize("text", ["Office file, final offer", "Café Ångström naïve", "Σίσυφος", "Привет, мир"])
@pytest.mark.parametrize("way", ["fpdf2-default", "fpdf2-shaped", "reportlab-default"])
def test_text_that_needs_no_shaping_is_ok(way: str, text: str, tmp_path: Path) -> None:
    from dataclasses import replace

    out = tmp_path / "t.pdf"
    MAKERS[way](replace(word("Latin", "name"), text=text), font("NotoSans"), out)
    report = check_pdf(out, FONTS)
    assert report.verdict is Verdict.OK and not report.findings


@pytest.mark.parametrize("name, text", [
    # Correct drawings that use only basic glyphs, so they look like unshaped text at first sight.
    ("NotoSansDevanagari", "ककि"), ("NotoSansBengali", "কে কৈ কো"), ("NotoSansTamil", "கெ க்கெ"),
    ("NotoNaskhArabic", "دار دور"), ("NotoSansMyanmar", "ကေ"), ("NotoSansKhmer", "កេ កោ"),
    ("NotoSansSinhala", "කෙ"), ("NotoSansMalayalam", "കെ കൊ"),
    ("NotoSansDevanagari", "क़ लड़का"), ("NotoSansThai", "น้ำ"),
])
def test_correct_text_made_of_basic_glyphs_is_not_an_error(name: str, text: str, tmp_path: Path) -> None:
    from dataclasses import replace

    from scriptproof.scripts import is_rtl, main_script

    out = tmp_path / "t.pdf"
    w = replace(word("Devanagari", "name"), text=text, font=name, rtl=is_rtl(main_script(text)))
    for way in ("fpdf2-shaped", "reportlab-shaped"):
        MAKERS[way](w, font(name), out)
        assert codes(check_pdf(out, FONTS)) == set()


def test_letters_placed_one_by_one_are_joined_before_judging(corpus: Path) -> None:
    report = check_pdf(corpus / "fpdf2-letters_Devanagari_invoice.pdf", FONTS)
    assert [(f.code, f.text) for f in report.findings] == [("SP001", "क्रय")]


def test_finding_names_the_library_and_a_fix(corpus: Path) -> None:
    (finding,) = check_pdf(corpus / "fpdf2-default_Devanagari_name.pdf", FONTS).findings
    assert "set_text_shaping(True)" in finding.fix
    assert finding.evidence["drawn"] != finding.evidence["shaped"]
    assert finding.evidence["reference_font"].endswith("NotoSansDevanagari-Regular.ttf")

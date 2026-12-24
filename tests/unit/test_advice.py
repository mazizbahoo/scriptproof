"""Findings quote the text as it was typed, and their advice can be followed."""

from __future__ import annotations

import re
from pathlib import Path
from unicodedata import normalize

import pytest

from scriptproof import fixes, fonts
from scriptproof.check import Options, check_pdf
from scriptproof.guard import run_script
from scriptproof.model import Finding
from tests.corpus.fonts import font
from tests.corpus.makers import MAKERS
from tests.corpus.strings import Word
from tests.unit.test_marks import by_fpdf2
from tests.unit.test_order import paragraph


def findings(out: Path, *names: str) -> list[Finding]:
    return check_pdf(out, Options(fonts=[font(n) for n in names], use_installed=False)).findings


def made(way: str, name: str, text: str, out: Path) -> Path:
    MAKERS[way](Word("", "", name, "", text, "", rtl=True), font(name), out)
    return out


# Quotes


@pytest.mark.parametrize("way, name, text", [
    ("reportlab-reshaper", "NotoNaskhArabic", "العربية"),
    ("reportlab-reshaper", "NotoNaskhArabic", "فاتورة 1024 ريال"),
    ("reportlab-bidi", "NotoSansHebrew", "עברית"),
    ("reportlab-bidi", "NotoSansHebrew", "שָׁלוֹם"),
    ("fpdf2-shaped", "NotoSansHebrew", "עברית"),
    ("matplotlib-type3", "NotoSansDevanagari", "हिन्दी"),
    ("matplotlib-type3", "NotoSansBengali", "বাংলা"),
])
def test_the_quote_is_the_text_as_it_was_typed(tmp_path: Path, way: str, name: str, text: str) -> None:
    (finding,) = findings(made(way, name, text, tmp_path / "t.pdf"), name)
    assert finding.text == normalize("NFC", text)


def test_vowelled_arabic_from_fpdf2_is_quoted_in_typing_order(tmp_path: Path) -> None:
    (finding,) = findings(by_fpdf2("NotoNaskhArabic", "مُحَمَّد", tmp_path / "t.pdf"), "NotoNaskhArabic")
    assert (finding.code, finding.text) == ("SP001", normalize("NFC", "مُحَمَّد"))


def test_letters_that_only_actualtext_names_are_quoted(tmp_path: Path) -> None:
    """Chrome names a sign and its consonant together, in a note around both."""
    import pikepdf

    N, D = pikepdf.Name, pikepdf.Dictionary
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(300, 100))
    box = pdf.make_stream(b"500 0 0 0 400 700 d1 0 0 400 700 re f")
    names = pdf.make_stream(b"begincmap\n1 beginbfchar\n<02> <0939>\nendbfchar\nendcmap")
    page.obj.Resources = D(Font=D(F=D(
        Type=N.Font, Subtype=N.Type3, FontBBox=[0, 0, 400, 700], FontMatrix=[0.001, 0, 0, 0.001, 0, 0], FirstChar=1, LastChar=2,
        Widths=[500, 500], CharProcs=D(a=box, b=box), Encoding=D(Type=N.Encoding, Differences=[1, N.a, N.b]), ToUnicode=names)))
    page.obj.Contents = pdf.make_stream(b"BT /F 24 Tf 20 40 Td /Span <</ActualText <FEFF0939093F>>> BDC <01> Tj <02> Tj EMC <02> Tj ET")
    pdf.save(tmp_path / "t.pdf")
    (finding,) = findings(tmp_path / "t.pdf", "NotoSansDevanagari")
    assert (finding.code, finding.text) == ("SP007", "हिह")


def test_missing_letters_in_a_chart_are_quoted_as_words(tmp_path: Path) -> None:
    script = tmp_path / "chart.py"
    script.write_text(
        "import matplotlib; matplotlib.use('agg')\nimport matplotlib.pyplot as plt\n"
        "plt.title('Sales नमन in ক')\nplt.savefig('x.png')\n", "utf-8")
    import os

    here = os.getcwd()
    os.chdir(tmp_path)
    try:
        (finding,) = [f for f in run_script([str(script)]).findings if f.code == "SP002"]
    finally:
        os.chdir(here)
    assert finding.text == "नमन ক"
    assert finding.evidence["characters"] == ["U+0928", "U+092E", "U+0995"]


# Advice


def test_only_fonts_that_can_be_installed_are_offered() -> None:
    for script in ("Common", "Unknown", "Odia", "Tibetan", "Ethiopic", "Greek", "Devanagari", "Arabic", "Korean", "Inherited"):
        for name in ("SomeFont", fixes.LAST_RESORT):
            fix = fixes.missing_glyph_fix(script, name)
            for offered in re.findall(r"fonts install (\w+)", fix):
                assert fonts.find(offered) is not None, fix
            assert "Common" not in fix and "Unknown" not in fix and "Inherited" not in fix
    assert "fonts install greek" in fixes.missing_glyph_fix("Greek", "SomeFont")


def test_a_missing_sign_is_not_called_a_common_letter(tmp_path: Path) -> None:
    out = by_fpdf2("Hind", "कुल ₪ 1,250", tmp_path / "t.pdf")
    (finding,) = check_pdf(out, Options(fonts=[font("Hind")], use_installed=False, expect="कुल ₪ 1,250")).findings
    assert finding.text == "₪" and "Common" not in finding.fix + finding.message


def test_expected_text_missing_from_a_shaped_file_is_not_told_to_shape(tmp_path: Path) -> None:
    for shaped in (True, False):
        out = made("fpdf2-shaped" if shaped else "fpdf2-default", "NotoSansDevanagari", "हिन्दी தமிழ்", tmp_path / "t.pdf")
        options = Options(fonts=[font("NotoSansDevanagari")], use_installed=False, expect="हिन्दी தமிழ்")
        lost = next(f for f in check_pdf(out, options).findings if f.code == "SP005")
        assert ("set_text_shaping" in lost.fix) is not shaped
        assert "Tamil" in lost.fix


def test_sinhala_joiners_that_fpdf2_drops_get_their_own_advice(tmp_path: Path) -> None:
    out = made("fpdf2-shaped", "NotoSansSinhala", "ශ්\u200dරී", tmp_path / "t.pdf")
    options = Options(fonts=[font("NotoSansSinhala")], use_installed=False, expect="ශ්\u200dරී")
    lost = next(f for f in check_pdf(out, options).findings if f.code == "SP005")
    assert "joiner" in lost.fix and "WeasyPrint" in lost.fix


def test_new_matplotlib_users_are_not_told_to_upgrade() -> None:
    assert "3.11" in fixes.shaping_fix("matplotlib")
    assert "pgrade" not in fixes.direction_fix("matplotlib") and "pgrade" not in fixes.hand_joined_fix("matplotlib")


def test_type3_advice_for_chrome_names_artificial_bold() -> None:
    fix = fixes.type3_fix("Chrome")
    assert "bold" in fix and "variable" in fix


def test_reportlab_advice_covers_paragraphs_and_works(tmp_path: Path) -> None:
    text = "हिन्दी में रसीद"
    fix = fixes.shaping_fix("ReportLab", text)
    assert "Paragraph" in fix and "shaping=1" in fix
    assert findings(paragraph("NotoSansDevanagari", text, tmp_path / "t.pdf"), "NotoSansDevanagari") == []
    # Paragraphs set the words of a right-to-left line in the wrong order.
    assert "shaping=1" not in fixes.shaping_fix("ReportLab", "المبلغ الإجمالي")


def test_reportlab_advice_for_vowelled_arabic_does_not_send_people_to_fpdf2(tmp_path: Path) -> None:
    """fpdf2 breaks the joins at every vowel mark."""
    out = made("reportlab-shaped", "NotoNaskhArabic", "مُحَمَّد", tmp_path / "t.pdf")
    found = {f.code: f for f in findings(out, "NotoNaskhArabic")}
    assert "fpdf2" not in found["SP006"].fix and "WeasyPrint" in found["SP006"].fix
    assert found["SP006"].text == normalize("NFC", "مُحَمَّد")
    assert "fpdf2" in fixes.marks_fix("ReportLab", "Thai")


def test_shaped_arabic_stored_as_old_characters_gets_advice_that_fits() -> None:
    """ReportLab names the letters that shapeStr picked with these characters, too."""
    fix = fixes.hand_joined_fix("ReportLab")
    assert "arabic_reshaper" in fix and "shapeStr" in fix and "WeasyPrint" in fix


@pytest.mark.parametrize("name, text, tag", [
    ("NotoSansDevanagari", "Total हिन्दी रसीद", "deva"), ("NotoSansThai", "Total น้ำดื่มที่นี่", "thai"), ("NotoSansTamil", "Total கொடு", "taml")])
def test_the_advice_for_lines_that_start_in_latin_works(tmp_path: Path, name: str, text: str, tag: str) -> None:
    """fpdf2's multi_cell and write shape a whole line in the script of its first letter."""
    from fpdf import FPDF

    def draw(out: Path, **options: str) -> Path:
        pdf = FPDF()
        pdf.add_page()
        pdf.add_font("F", fname=font(name))
        pdf.set_font("F", size=20)
        pdf.set_text_shaping(bool(options), **options)
        pdf.multi_cell(0, 14, text)
        pdf.output(str(out))
        return out

    (finding,) = findings(draw(tmp_path / "broken.pdf"), name)
    assert finding.code == "SP001" and f'pdf.set_text_shaping(True, script="{tag}")' in finding.fix
    assert findings(draw(tmp_path / "right.pdf", script=tag), name) == []


def test_the_advice_for_fpdf2_warns_about_the_call_that_never_shapes() -> None:
    fix = fixes.shaping_fix("fpdf2", "हिन्दी")
    assert "pdf.text()" in fix and "script=" not in fix
    assert "script=" not in fixes.shaping_fix("fpdf2", "Total فاتورة")



def test_one_line_that_starts_in_latin_is_enough() -> None:
    assert 'script="deva"' in fixes.shaping_fix("fpdf2", "1. हिन्दी\nTotal हिन्दी\nहिन्दी")
    assert "script=" not in fixes.shaping_fix("fpdf2", "1. हिन्दी\nहिन्दी total")

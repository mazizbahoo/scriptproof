"""What `--expect` finds and what it lets pass."""

from __future__ import annotations

from pathlib import Path

import pytest

from scriptproof.check import Options, check_pdf
from tests.corpus.exact import exact_pdf
from tests.corpus.fonts import font
from tests.corpus.makers import reportlab_shaped
from tests.corpus.strings import Word
from tests.unit.test_marks import by_fpdf2


def lost(path: Path, name: str, expect: str) -> list[str]:
    report = check_pdf(path, Options(fonts=[font(name)], use_installed=False, expect=expect))
    return [f.text for f in report.findings if f.code == "SP005"]


def test_a_currency_sign_that_was_left_out_is_reported(tmp_path: Path) -> None:
    """fpdf2 draws nothing for a sign its font lacks."""
    out = by_fpdf2("Hind", "Total 1.250.000 ₪", tmp_path / "t.pdf")
    assert lost(out, "Hind", "₪") == ["₪"]
    assert lost(out, "Hind", "Total 1.250.000") == []


@pytest.mark.parametrize("name, text", [
    ("Galada", "মোট ৳1,250"),
    ("MuktaVaani", "કુલ ₹1,250"),
    ("Sarabun", "ยอดรวม ฿1,250"),
    ("Hind", "कुल राशि ₹1,250.00"),
])
def test_prices_next_to_letters_are_found(tmp_path: Path, name: str, text: str) -> None:
    for out in (by_fpdf2(name, text, tmp_path / "f.pdf"), exact_pdf(font(name), text, tmp_path / "e.pdf")):
        assert lost(out, name, text) == []
        assert lost(out, name, text.replace("250", "350")) != []


def test_a_word_whose_shape_depends_on_its_neighbours(tmp_path: Path) -> None:
    """In Nastaliq the dots of one word move away from the next."""
    text = "کُل رقم 1,250 روپے"
    out = exact_pdf(font("Gulzar"), text, tmp_path / "t.pdf")
    assert lost(out, "Gulzar", text) == []
    assert lost(out, "Gulzar", "کُل رقص") == ["رقص"]


def test_words_with_narrow_spaces_are_not_run_together(tmp_path: Path) -> None:
    text = "رَبِّ الْعَالَمِينَ"
    out = tmp_path / "t.pdf"
    reportlab_shaped(Word("Arabic", "ar", "Lateef", "x", text, "", "", True), font("Lateef"), out)
    assert check_pdf(out, Options(fonts=[font("Lateef")], use_installed=False)).verdict.value == "ok"


def test_a_word_whose_letters_the_file_does_not_name(tmp_path: Path) -> None:
    out = exact_pdf(font("NotoSansTelugu"), "ర్వా", tmp_path / "t.pdf")
    assert lost(out, "NotoSansTelugu", "ర్వా") == []


def test_expected_words_at_the_wrong_height_get_a_warning(tmp_path: Path) -> None:
    """ReportLab keeps some Nastaliq letters at the height of the mark before them."""
    for text, codes in (("نارویجین", ["SP006"]), ("پاکستان", ["SP006"]), ("باد", [])):
        out = tmp_path / "t.pdf"
        reportlab_shaped(Word("Nastaliq", "ur", "Gulzar", "x", text, "", "", True), font("Gulzar"), out)
        options = Options(fonts=[font("Gulzar")], use_installed=False, expect=text)
        assert [f.code for f in check_pdf(out, options).findings] == codes, text

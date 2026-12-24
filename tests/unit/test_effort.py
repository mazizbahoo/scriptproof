"""Work that is not needed must not be done. Long files and folders full of fonts depend on it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from scriptproof import check, fixes
from scriptproof.check import Options, check_pdf
from scriptproof.fontfile import LoadedFont
from scriptproof.pdf import Reader
from scriptproof.reference import FontShelf
from tests.corpus.exact import exact_pdf
from tests.corpus.fonts import STATIC, font

TYPE1 = Path(__file__).parents[1] / "samples" / "other" / "libreoffice-type1.pdf"


def count(monkeypatch: pytest.MonkeyPatch, owner: Any, name: str) -> list[Any]:
    calls: list[Any] = []
    old = getattr(owner, name)

    def counted(*args: Any, **kwargs: Any) -> Any:
        calls.append(args)
        return old(*args, **kwargs)

    monkeypatch.setattr(owner, name, counted)
    return calls


def book(out: Path, pages: list[str], producer: str = "", name: str = "NotoSansDevanagari") -> Path:
    import pikepdf

    whole = pikepdf.new()
    for i, text in enumerate(pages):
        one = pikepdf.open(exact_pdf(font(name), text, out.with_suffix(f".{i}.pdf")))
        whole.pages.extend(one.pages)
    whole.docinfo["/Producer"] = producer
    whole.save(out)
    return out


def test_plain_pages_are_only_skimmed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = book(tmp_path / "t.pdf", ["Total 1,250", "हिन्दी", "Invoice AV", "x"])
    slow = count(monkeypatch, Reader, "page")
    options = Options(fonts=[font("NotoSansDevanagari")], use_installed=False)
    report = check_pdf(out, options)
    assert [a[1] for a in slow] == [2]
    assert (report.verdict.value, report.findings) == ("ok", [])
    assert report.checked_runs >= 4


def test_a_page_with_a_missing_letter_is_not_skipped(tmp_path: Path) -> None:
    from scriptproof.shaping import nominal

    f = LoadedFont.open(font("NotoSans"))
    for named in (True, False):  # the box itself has no name in either file
        out = exact_pdf(font("NotoSans"), "", tmp_path / "t.pdf", nominal(f, "AB漢"), named=named)
        report = check_pdf(out, Options(fonts=[font("NotoSans")], use_installed=False))
        assert (report.verdict.value, [x.code for x in report.findings]) == ("broken", ["SP002"])


def test_type1_outlines_are_read_only_when_needed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The sample draws "Invoice 1024: " in one command and Hindi in the ones after it."""
    import pikepdf

    with pikepdf.open(TYPE1) as pdf:
        page, kept, seen = pdf.pages[0], [], 0
        for operands, operator in pikepdf.parse_content_stream(page):
            seen += str(operator) in ("Tj", "TJ")
            if seen < 2 or str(operator) not in ("Tj", "TJ"):
                kept.append((operands, operator))
        page.Contents = pdf.make_stream(pikepdf.unparse_content_stream(kept))
        pdf.save(tmp_path / "t.pdf")
    from fontTools.t1Lib import T1Font

    drawn = count(monkeypatch, T1Font, "parse")
    assert check_pdf(tmp_path / "t.pdf", Options(use_installed=False)).verdict.value == "ok"
    assert drawn == []
    assert check_pdf(TYPE1, Options(fonts=[font("NotoSansDevanagari")], use_installed=False)).verdict.value == "ok"
    assert drawn


def test_a_type1_font_that_cannot_be_drawn_is_not_called_ok(tmp_path: Path) -> None:
    """The names can be read before the drawings are. When those turn out damaged, the text stays unchecked."""
    import pikepdf

    with pikepdf.open(TYPE1) as pdf:
        for obj in pdf.objects:
            if isinstance(obj, pikepdf.Dictionary) and "/FontFile" in obj:
                data = bytearray(obj.FontFile.read_bytes())
                middle = len(data) * 2 // 3
                data[middle : middle + 400] = bytes(400)
                obj.FontFile.write(bytes(data))
        pdf.save(tmp_path / "t.pdf")
    report = check_pdf(tmp_path / "t.pdf", Options(fonts=[font("NotoSansDevanagari")], use_installed=False))
    assert report.verdict.value == "unchecked"


def test_a_fix_is_written_once_for_all_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = book(tmp_path / "t.pdf", ["हिन्दी में रसीद"] * 30)
    calls = count(monkeypatch, fixes, "shaping_fix")
    assert check_pdf(out, Options(fonts=[font("NotoSansDevanagari")], use_installed=False)).verdict.value == "ok"
    assert len(calls) <= 3


def test_the_points_of_a_whole_font_are_not_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    used: list[LoadedFont] = []
    monkeypatch.setattr(check, "_as_reference", lambda f, old=check._as_reference: used.append(f) or old(f))
    check_pdf(exact_pdf(font("Amiri"), "رَبِّ الْعَالَمِينَ", tmp_path / "t.pdf"), Options(fonts=[font("Amiri")], use_installed=False))
    assert used and all(len(f._curves) < 200 for f in used)


def test_fonts_of_another_design_are_passed_over_quickly(tmp_path: Path) -> None:
    """A folder of fonts, none of them the right one. Only a few letters of each are compared."""
    font("NotoSans"), font("Hind")
    out = exact_pdf(font("Kanit"), "Total ไทย", tmp_path / "t.pdf")
    shelf = FontShelf(folders=[STATIC], use_installed=False)
    searched = [f.path.stem for f in shelf.candidates(["Kanit-Regular"], "Total") if f.path and "by_key" in f.__dict__]
    report = check.Checker(Options(font_dirs=[STATIC], use_installed=False)).check(out)
    after = [f.path.stem for f in shelf.candidates(["Kanit-Regular"], "Total") if f.path and "by_key" in f.__dict__]
    assert report.verdict.value == "ok"
    assert set(after) - set(searched) <= {"Kanit-Regular"}


def test_a_font_under_another_name_is_still_found(tmp_path: Path) -> None:
    import shutil

    from fontTools.ttLib import TTFont

    renamed = TTFont(font("NotoSansDevanagari"))
    for record in renamed["name"].names:
        record.string = "Something Else"
    (tmp_path / "fonts").mkdir()
    renamed.save(tmp_path / "fonts" / "else.ttf")
    shutil.copy(font("NotoSans"), tmp_path / "fonts")
    from tests.corpus.makers import fpdf2_shaped
    from tests.corpus.strings import Word

    fpdf2_shaped(Word("", "", "", "", "Total हिन्दी", ""), font("NotoSansDevanagari"), tmp_path / "t.pdf")
    report = check_pdf(tmp_path / "t.pdf", Options(font_dirs=[tmp_path / "fonts"], use_installed=False))
    assert (report.verdict.value, report.findings) == ("ok", [])


def test_spaces_and_empty_strings_are_no_text(tmp_path: Path) -> None:
    """fpdf2 with a font that has none of the letters. Only the space between the words gets drawn."""
    from tests.corpus.makers import fpdf2_default
    from tests.corpus.strings import Word

    for text in ("हिन्दी", "हिन्दी रसीद"):
        fpdf2_default(Word("", "", "", "", text, ""), font("NanumGothic"), tmp_path / "t.pdf")
        report = check_pdf(tmp_path / "t.pdf", Options(use_installed=False))
        assert (report.verdict.value, report.checked_runs) == ("unchecked", 0)
        assert "no text" in report.findings[0].message

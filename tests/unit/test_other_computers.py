"""What differs on a computer with other fonts or another system. The first run on Windows and macOS found these."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pikepdf
import pytest
from fontTools import subset
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.ttGlyphPen import TTGlyphPen

from scriptproof.check import Options, check_pdf
from scriptproof.fonts import SAMPLE
from scriptproof.gallery import WORDS, _fonts
from scriptproof.pdf import UnreadablePdf, open_pdf
from scriptproof.reference import FontShelf
from tests.corpus.exact import box_pdf
from tests.corpus.fonts import STATIC, _write, font

(KOREAN,) = [w for w in WORDS if w.script == "Korean"]


def test_missing_letters_are_reported_once_when_the_font_is_not_here(tmp_path: Path) -> None:
    small = tmp_path / "small.ttf"  # what older matplotlib puts in the file: only the box
    subset.main([str(font("NotoSans")), "--glyphs=.notdef", "--notdef-outline", "--layout-features=", f"--output-file={small}"])
    out = box_pdf(small, "ยอดขาย", tmp_path / "t.pdf")
    assert [f.code for f in check_pdf(out, Options(use_installed=False)).findings] == ["SP002"]


def test_a_folder_is_called_one_on_windows_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(path: Path) -> None:
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(pikepdf, "open", refuse)
    with pytest.raises(UnreadablePdf, match="this is a folder"):
        open_pdf(tmp_path)


def korean(out: Path, postscript: bool) -> Path:
    """A font whose name puts it first in the list. With `postscript`, its outlines are like those of Apple SD Gothic Neo."""
    letters = {f"g{ord(c)}": c for c in SAMPLE["Korean"] if c.strip()}
    names = [".notdef", *letters]
    pen: Any = T2CharStringPen(1000, None) if postscript else TTGlyphPen(None)
    pen.moveTo((0, 0))
    pen.lineTo((500, 0))
    pen.lineTo((500, 500))
    pen.closePath()
    fb = FontBuilder(1000, isTTF=not postscript)
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({ord(c): n for n, c in letters.items()})
    if postscript:
        fb.setupCFF("A", {}, dict.fromkeys(names, pen.getCharString()), {})
    else:
        fb.setupGlyf(dict.fromkeys(names, pen.glyph()))
    fb.setupHorizontalMetrics(dict.fromkeys(names, (600, 0)))
    fb.setupHorizontalHeader()
    fb.setupNameTable({"familyName": "A Noto Sans KR", "styleName": "Regular", "fullName": "A Noto Sans KR"})
    fb.setupPost()
    fb.save(out)
    return out


def test_the_gallery_passes_over_fonts_that_a_library_cannot_draw(tmp_path: Path) -> None:
    apple = korean(tmp_path / "a.otf", postscript=True)
    nanum = STATIC / "NanumGothic-Regular.ttf"
    assert _fonts((KOREAN,), FontShelf([apple, nanum], use_installed=False)) == {KOREAN: nanum}


def test_the_gallery_takes_a_given_font_before_an_installed_one(tmp_path: Path) -> None:
    shelf = FontShelf([STATIC / "NanumGothic-Regular.ttf"], use_installed=False)
    shelf._installed = [korean(tmp_path / "a.ttf", postscript=False)]
    assert _fonts((KOREAN,), shelf) == {KOREAN: shelf.given[0]}


def test_a_font_that_another_test_worker_is_reading_stays(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows refuses to replace an open file."""
    def refuse(self: Path, target: Path) -> None:
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(Path, "replace", refuse)
    with pytest.raises(PermissionError):
        _write(tmp_path / "new.ttf", b"font")
    (tmp_path / "font.ttf").write_bytes(b"font")
    _write(tmp_path / "font.ttf", b"font")
    assert (tmp_path / "font.ttf").read_bytes() == b"font" and not list(tmp_path.glob("font.ttf.*"))

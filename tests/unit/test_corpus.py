"""The corpus must be right before it can judge anything."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PIL import features

from tests.corpus.build import LIBRARY_BUGS
from tests.corpus.fonts import CACHE, FONTS, original
from tests.corpus.strings import WORDS
from tests.corpus.verify_labels import disagreements

SCRIPTS = {
    "Devanagari", "Bengali", "Tamil", "Telugu", "Gujarati", "Gurmukhi", "Malayalam", "Kannada",
    "Sinhala", "Thai", "Lao", "Khmer", "Myanmar", "Arabic", "Nastaliq", "Persian", "Hebrew",
    "Japanese", "Chinese", "Korean",
}


def test_every_script_in_the_spec_has_words() -> None:
    assert {w.script for w in WORDS} >= SCRIPTS


def test_every_word_says_where_it_came_from() -> None:
    assert {w.source for w in WORDS} == {"cldr", "needs native check"}


def test_every_font_comes_with_its_licence(corpus: Path) -> None:
    for name in FONTS:
        original(name)
        assert "SIL Open Font License" in (CACHE / name / "OFL.txt").read_text("utf-8", "replace"), name


@pytest.mark.skipif(not features.check("raqm"), reason="Pillow needs FriBiDi to draw the right pictures")
def test_labels_agree_with_the_pixels(corpus: Path, labels: list[dict[str, Any]]) -> None:
    measured, wrong = disagreements(corpus)
    assert len(measured) > 300
    assert [(r["file"], round(d, 3)) for r, d in wrong] == []


def test_library_bugs_name_real_cases() -> None:
    words = {(w.script, w.key) for w in WORDS}
    assert all((script, key) in words for _, script, key in LIBRARY_BUGS)

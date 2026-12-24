"""A rough test for when the original font can't be found. It can only support a warning.

It needs nothing but the PDF: letters that never change shape in Arabic, or a vowel sign drawn after
its consonant in an Indic script, are what text without shaping looks like.
"""

from __future__ import annotations

import unicodedata
from collections import defaultdict
from collections.abc import Sequence

from .compare import BEFORE, FINAL_ONLY
from .scripts import INDIC

# Letters that never join to the letter after them.
_ONE_SIDED = frozenset("اأإآٱدذرزژڑڈوؤةىءےۃۀ")


def looks_unshaped(words: Sequence[Sequence[tuple[str | None, str | None, float]]], script: str) -> bool:
    """`words` hold a character, an outline and a place on the line for every glyph."""
    if script == "Arab":
        return _letters_never_change(words)
    if script in INDIC:
        return _signs_come_late(words)
    return False


def seems_typed(text: str) -> bool:
    """Whether the words of a right-to-left text show that it is in typing order already."""
    words = [w for w in ("".join(c for c in w if unicodedata.category(c) == "Lo") for w in text.split()) if len(w) > 2]
    typed = sum((w[:2] == "\u0627\u0644") + (w[-1] in ENDINGS) for w in words)
    turned = sum((w[-2:] == "\u0644\u0627") + (w[0] in ENDINGS) for w in words)
    return typed > turned


ENDINGS = FINAL_ONLY | {"\u0629", "\u0649"}  # teh marbuta and alef maksura only end words


def _letters_never_change(words: Sequence[Sequence[tuple[str | None, str | None, float]]]) -> bool:
    """True when one letter looks the same where it should join onward and where it should not."""
    shapes: dict[str, set[str]] = defaultdict(set)
    joins: dict[str, set[bool]] = defaultdict(set)
    for word in words:
        in_place = sorted(word, key=lambda g: g[2])
        if any(c and (len(c) > 1 or c >= "\ufb50") for c, _, _ in in_place):
            return False
        letters = [(c, k) for c, k, _ in in_place if c and unicodedata.category(c) == "Lo"]
        for i, (c, k) in enumerate(letters):
            if k is None:
                return False
            if c not in _ONE_SIDED and c not in "\u0637\u0638":  # tah and zah look the same everywhere in some fonts
                shapes[c].add(k)
                joins[c].add(i > 0 and letters[i - 1][0] != "\u0621")
    return all(len(s) == 1 for s in shapes.values()) and any(len(j) == 2 for j in joins.values())


def _signs_come_late(words: Sequence[Sequence[tuple[str | None, str | None, float]]]) -> bool:
    late = early = 0
    for word in words:
        signs = [c for c, _, _ in sorted(word, key=lambda g: g[2]) if c and unicodedata.category(c[-1]) != "Mn"]
        if len(signs) > 1:
            late += signs[-1] in BEFORE
            early += signs[0] in BEFORE
    return late > 0 and early == 0

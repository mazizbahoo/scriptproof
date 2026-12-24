"""Which side each drawn Arabic letter joins on, and so which way a word runs."""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from functools import lru_cache
from itertools import pairwise

from .fontfile import LoadedFont
from .shaping import shape

Form = tuple[bool, bool]  # joins to its left, joins to its right, as seen on the page
ZWJ = "\u200d"
_TAGS: dict[str, Form] = {
    "<isolated>": (False, False), "<initial>": (True, False), "<medial>": (True, True), "<final>": (False, True)}


@lru_cache(maxsize=64)
def known_forms(font: LoadedFont) -> dict[str, dict[Form, str]]:
    """Glyph outline to the forms it can be, each with the letter it stands for."""
    found: dict[str, dict[Form, str]] = {}

    def add(text: str, form: Form, before: str, after: str) -> None:
        glyphs = shape(font, before + text + after, "Arab")
        keys = [k for g in glyphs if g.advance and (k := font.outline_key(g.gid))]
        if len(keys) == 1:
            found.setdefault(keys[0], {}).setdefault(form, text)

    letters = [chr(c) for c in font.cmap if 0x0620 <= c <= 0x06FF or 0x0750 <= c <= 0x077F]
    ligatures = ["\u0644" + a for a in "\u0622\u0623\u0625\u0627" if ord(a) in font.cmap and 0x0644 in font.cmap]
    for text in (*(c for c in letters if unicodedata.category(c) == "Lo"), *ligatures):
        add(text, (False, False), "", "")
        add(text, (True, False), "", ZWJ)
        add(text, (False, True), ZWJ, "")
        add(text, (True, True), ZWJ, ZWJ)
    for code, gid in font.cmap.items():  # the old characters that stand for one joined form each
        if 0xFB50 <= code <= 0xFDFF or 0xFE70 <= code <= 0xFEFC:
            tag, _, rest = unicodedata.decomposition(chr(code)).partition(" ")
            if tag in _TAGS and rest and (key := font.outline_key(gid)):
                found.setdefault(key, {}).setdefault(_TAGS[tag], "".join(chr(int(c, 16)) for c in rest.split()))
    # A letter such as alef never joins to its left, so its "initial" form is its isolated one.
    # Shaping gives the same outline for both, and only the form that is really possible is kept.
    for forms in found.values():
        for (left, right), text in list(forms.items()):
            if left and (False, right) in forms and not _joins_onward(font, text):
                del forms[left, right]
    return found


@lru_cache(maxsize=4096)
def _joins_onward(font: LoadedFont, text: str) -> bool:
    alone, onward = shape(font, text, "Arab"), shape(font, text + ZWJ, "Arab")
    return [font.outline_key(g.gid) for g in alone if g.advance] != [font.outline_key(g.gid) for g in onward if g.advance]


def reads_backwards(font: LoadedFont, keys: Sequence[str]) -> str | None:
    """The word, in typing order, if its joined letters only fit together from left to right.

    `keys` are the outlines of its letters as they stand on the page, from the left.
    """
    table = known_forms(font)
    if len(keys) < 2 or any(k not in table for k in keys):
        return None
    if _fits([table[k] for k in keys]) is not None:
        return None
    # Seen from behind, each letter joins on the other side.
    turned = [{(right, left): t for (left, right), t in table[k].items()} for k in keys]
    path = _fits(turned)
    return None if path is None or not path[1] else path[0]


def stand_apart(font: LoadedFont, keys: Sequence[str]) -> bool:
    """Whether two neighbours that could join are both drawn as if they were alone.

    `keys` are the outlines of the letters of one word as they stand on the page, from the left. A writer
    can keep two letters apart on purpose, but then each of them joins its other neighbour.
    """
    table = known_forms(font)
    alone = [table[k].get((False, False)) if k in table and set(table[k]) == {(False, False)} else None for k in keys]
    return any(
        left is not None and right is not None and _joins_onward(font, right) and _joins_back(font, left)
        for left, right in pairwise(alone))


@lru_cache(maxsize=4096)
def _joins_back(font: LoadedFont, text: str) -> bool:
    alone, after = shape(font, text, "Arab"), shape(font, ZWJ + text, "Arab")
    return [font.outline_key(g.gid) for g in alone if g.advance] != [font.outline_key(g.gid) for g in after if g.advance]


def _fits(letters: Sequence[dict[Form, str]]) -> tuple[str, int] | None:
    """Choose a form for every letter so that neighbours agree. Gives the text and number of joins."""
    paths: dict[bool, tuple[str, int]] = {False: ("", 0)}  # by "the letter so far joins to its right"
    for forms in letters:
        after: dict[bool, tuple[str, int]] = {}
        for (left, right), text in forms.items():
            if left in paths:
                before, joins = paths[left]
                if right not in after or joins + left > after[right][1]:
                    after[right] = (before + text, joins + left)
        paths = after
        if not paths:
            return None
    return paths.get(False)


def order_of_forms(text: str) -> str | None:
    """"typed" or "turned", for text made of the characters that stand for joined letters.

    Such a character says which sides it joins on, so only one order fits.
    """
    votes = {"typed": 0, "turned": 0}
    word: list[Form] = []
    for c in (*text, " "):
        tag = unicodedata.decomposition(c).partition(" ")[0]
        if tag in _TAGS and ("\ufb50" <= c <= "\ufdff" or "\ufe70" <= c <= "\ufefc"):
            word.append(_TAGS[tag])  # joins to the next letter, joins to the one before
        elif unicodedata.category(c) != "Mn":
            if any(a or b for a, b in word):
                typed = _agree(word)
                turned = _agree(word[::-1])
                votes["typed"] += typed and not turned
                votes["turned"] += turned and not typed
            word = []
    if bool(votes["typed"]) == bool(votes["turned"]):
        return None
    return "typed" if votes["typed"] else "turned"


def _agree(word: Sequence[Form]) -> bool:
    before = [False, *(onward for onward, _ in word)]
    after = [*(back for _, back in word), False]
    return before == after

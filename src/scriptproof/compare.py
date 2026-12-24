"""Decide whether one drawn word is right, by trying every way it could be read.

The same glyphs can be a broken drawing of one word and a correct drawing of another. In Hindi the
sign for "i" is typed after its consonant and drawn before it, so "ka, i-sign, ka" on the page is
either a broken "kik" or a correct "kki". A word is only called unshaped when no reading fits.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from enum import Enum
from itertools import islice, pairwise, product
from typing import Any

from .fontfile import LoadedFont
from .forms import reads_backwards, stand_apart
from .picture import difference, fill
from .scripts import is_rtl, script_of
from .shaping import OPTIONAL_OFF, Glyph, nominal, shape

DOTTED_CIRCLE = 0x25CC
SAME_PLACE = 30  # thousandths of an em; nobody can see less
SMALL_MOVE = 100
OFF_LINE = 60
OFF_PLACE = 80
SAME_INK = 0.008  # em squares. The corpus has nothing between 0.004 (correct) and 0.029 (broken).


class Look(Enum):
    SAME = "looks the same with and without shaping"
    SHAPED = "shaped"
    MARKS = "right letters, marks out of place"
    UNSURE = "could be read either way"
    BACKWARDS = "drawn backwards"
    UNSHAPED = "drawn without shaping"


# What a word with several parts is, worst first.
_ORDER = [Look.UNSHAPED, Look.BACKWARDS, Look.MARKS, Look.SHAPED, Look.UNSURE, Look.SAME]


@dataclass(frozen=True)
class Placed:
    """A drawn glyph, with its place on the line in thousandths of an em."""

    gid: int | None
    char: str | None
    written: str | None
    x: float
    y: float
    ink: bool
    also: tuple[str, ...] = ()  # other characters whose plain glyph looks the same


# Vowel signs drawn before the consonant they are typed after.
BEFORE = frozenset(
    "\u093f\u094e\u09bf\u09c7\u09c8\u0a3f\u0abf\u0b47\u0bc6\u0bc7\u0bc8\u0d46\u0d47\u0d48\u0dd9\u0ddb"
    "\u17c1\u17c2\u17c3\u1031\u103c"
)
_KILLERS = frozenset("\u094d\u09cd\u0a4d\u0acd\u0b4d\u0bcd\u0c4d\u0ccd\u0d4d\u0dca\u17d2\u1039")
_MEDIALS = "\u103b\u103c\u103d\u103e"
# Two signs that some fonts draw for one typed character, which Unicode does not count as the same text.
_JOINED = {
    "\u093e\u0945": "\u0949", "\u093e\u0946": "\u094a", "\u093e\u0947": "\u094b", "\u093e\u0948": "\u094c",
    "\u0abe\u0ac5": "\u0ac9", "\u0abe\u0ac7": "\u0acb", "\u0abe\u0ac8": "\u0acc",
    "\u0e4d\u0e32": "\u0e33", "\u0ecd\u0eb2": "\u0eb3"}
MOST_VARIANTS = 32
# Split vowels whose halves have no canonical composition in Unicode.
_KHMER_PAIRS = {"\u17c1\u17b8": "\u17be", "\u17c1\u17b6": "\u17c4", "\u17c1\u17c5": "\u17c5"}
# Letters that only end a word. At the start of a word they show it is written backwards.
FINAL_ONLY = frozenset("ךםןףץة")


def judge_word(font: LoadedFont, placed: Sequence[Placed], script: str) -> tuple[Look, dict[str, Any]]:
    """What a word looks like, with the text and glyphs that show it."""
    results = [judge_part(font, part, script) for part in _parts(placed, script)]
    if not results:
        return Look.SAME, {}
    worst = min((look for look, _ in results), key=_ORDER.index)
    chosen = [e for look, e in results if look is worst]
    if is_rtl(script) and worst is not Look.UNSHAPED:
        chosen.reverse()
    return worst, {
        "text": "".join(e["text"] for e in chosen),
        "drawn": [g for e in chosen for g in e["drawn"]],
        "shaped": [g for e in chosen for g in e["shaped"]],
    }


def look_without_shaping(font: LoadedFont, text: str, script: str, turned: bool = False) -> Look:
    """How a known text looks when a program draws one glyph for each character, from the left.

    With `turned`, the program was given the characters of right-to-left text already in reverse.
    """
    want, plain = _wanted(font, text, script), nominal(font, text)
    if not is_rtl(script):
        return _difference(font, plain, want)
    look = _difference(font, list(reversed(plain)), want)
    letters = [c for c in text if unicodedata.category(c) not in ("Mn", "Me", "Cf")]
    return look if turned or look is Look.UNSHAPED or len(letters) < 2 else Look.BACKWARDS


def _parts(placed: Sequence[Placed], script: str) -> Iterator[list[Placed]]:
    """The stretches of a word that are really in this script, without digits and punctuation."""
    part: list[Placed] = []
    for p in placed:
        known = p.char or p.written or ""
        used = {script_of(c) for c in known}
        inside = script in used or bool(used & {"Zinh"}) or any(unicodedata.category(c) in ("Cf", "Co", "Cn") for c in known)
        if inside or (p.char is None and not used - {"Zyyy"} and (not known or not known.isascii())):
            part.append(p)
        elif part:
            yield part
            part = []
    if part:
        yield part


def judge_part(font: LoadedFont, part: Sequence[Placed], script: str) -> tuple[Look, dict[str, Any]]:
    drawn = [p for p in part if p.ink]
    written = "".join(p.char or p.written or "" for p in part)
    evidence: dict[str, Any] = {"text": _typed(part, written) if is_rtl(script) else written, "drawn": [p.gid for p in drawn], "shaped": []}
    if any(p.gid is None for p in drawn):
        return Look.UNSURE, evidence
    if any(p.char is None for p in drawn):  # only a shaping engine picks such a glyph
        if script == "Arab" and (word := _runs_backwards(font, drawn)):
            return Look.BACKWARDS, {**evidence, "text": word}
        if script == "Arab" and stand_apart(font, _letters_in(font, drawn)):
            word = unicodedata.normalize("NFKC", _reverse(_marks_after(written)))
            return Look.UNSHAPED, {**evidence, "text": word, "shaped": [g.gid for g in _wanted(font, word, script)[0]]}
        loose = _loose_marks(font, part, script) or _off_the_line(part, script)
        return (Look.MARKS if loose else Look.SHAPED), evidence
    if any(p.char is None for p in part) or not written:
        return Look.UNSURE, evidence
    judge = _judge_rtl if is_rtl(script) else _judge_ltr
    look, evidence = judge(font, part, script, evidence)
    if look in (Look.UNSHAPED, Look.MARKS):  # unless one of its letters is another that looks the same
        fine = {Look.SAME, Look.SHAPED, *([Look.UNSURE] if is_rtl(script) else [])}
        for other in _variants(part):
            again, found = judge(font, other, script, {**evidence, "shaped": []})
            if again in fine:
                return again, found
    return look, evidence


def _typed(part: Sequence[Placed], written: str) -> str:
    """Right-to-left text in typing order, if it was drawn from the left."""
    letters = [p.x for p in part if unicodedata.category((p.char or p.written or " ")[0]) not in ("Mn", "Me", "Cf")]
    if len(letters) > 1 and letters[0] < letters[-1]:
        written = _reverse(_marks_after(written))
    return "".join(unicodedata.normalize("NFKC", c) if "\ufb50" <= c <= "\ufdff" or "\ufe70" <= c <= "\ufefc" else c for c in written)


def _variants(part: Sequence[Placed]) -> Iterator[list[Placed]]:
    """The same drawing read with other characters. A dot can be one of five Hebrew marks."""
    choices = [[p, *(replace(p, char=c) for c in p.also)] for p in part]
    return islice(map(list, product(*choices)), 1, MOST_VARIANTS)


def _letters_in(font: LoadedFont, drawn: Sequence[Placed]) -> list[str]:
    """The outlines of the letters, without marks, from the left."""
    marks = {k for g in font.mark_glyphs if (k := font.outline_key(g))}
    return [k for p in sorted(drawn, key=lambda p: p.x)
            if p.gid is not None and (k := font.outline_key(p.gid)) and k not in marks]


def _runs_backwards(font: LoadedFont, drawn: Sequence[Placed]) -> str | None:
    marks = {k for g in font.mark_glyphs if (k := font.outline_key(g))}
    letters = [p for p in sorted(drawn, key=lambda p: p.x) if p.gid is not None and font.outline_key(p.gid) not in marks]
    word = reads_backwards(font, [k for p in letters if p.gid is not None and (k := font.outline_key(p.gid))])
    if word is None or any(not p.written for p in letters):
        return word
    return unicodedata.normalize("NFKC", "".join(p.written or "" for p in letters))


def _loose_marks(font: LoadedFont, part: Sequence[Placed], script: str) -> bool:
    """Whether marks are out of place in a word that was shaped, if the file says what the word is."""
    written = unicodedata.normalize("NFKC", "".join(p.written or "" for p in part))
    if not any(unicodedata.category(c) == "Mn" for c in written) or any(unicodedata.category(c) == "Co" for c in written):
        return False  # with a private character in it, this isn't the text that was drawn
    readings = (written, _reverse(written), _marks_after(written), written[::-1]) if is_rtl(script) else (written,)
    moved = [
        _moved(font, part, want) for text in dict.fromkeys(readings) for want in _wanted(font, text, script)
        if _matches(font, part, want)]
    return bool(moved) and all(moved)


def _off_the_line(part: Sequence[Placed], script: str) -> bool:
    """Whether plain letters stand at different heights, which only right-to-left scripts do on purpose."""
    if is_rtl(script):
        return False
    heights = [p.y for p in part if p.ink and p.char and unicodedata.category(p.char) == "Lo"]
    return len(heights) > 1 and max(heights) - min(heights) > OFF_PLACE


def _judge_ltr(font: LoadedFont, part: Sequence[Placed], script: str, evidence: dict[str, Any]) -> tuple[Look, dict[str, Any]]:
    text = "".join(p.char or "" for p in _by_place(part))
    evidence["text"] = text
    want = _wanted(font, text, script)
    evidence["shaped"] = [g.gid for g in want[0]]
    if any(_drawn_as(font, part, w) for t in (text, _join(text)) for w in _wanted(font, t, script)):
        return Look.SAME, evidence
    if any(_matches(font, part, w) for w in want):
        return Look.MARKS, evidence
    difference = _difference(font, nominal(font, text), want)
    if difference is Look.SAME:
        return Look.SAME, evidence
    valid = _possible(text) and not _dotted(font, text, want[0])
    for other in _other_readings(text):
        others = _wanted(font, other, script)
        if _possible(other) and not _dotted(font, other, others[0]) and any(_matches(font, part, w) for w in others):
            return (Look.UNSURE if valid else Look.SHAPED), {**evidence, "text": other}
    return (difference if valid else Look.UNSURE), evidence


def _judge_rtl(font: LoadedFont, part: Sequence[Placed], script: str, evidence: dict[str, Any]) -> tuple[Look, dict[str, Any]]:
    typed, forward = _rtl_readings(part)
    right_way, backwards = _reverse(typed) if forward else typed, typed if forward else _reverse(typed)
    differences = []
    fits = loose = placed = lifted = False
    marks_first = _marks_after(typed)
    # Turning text around, or shaping it, puts the marks of a letter before the letter.
    shown = _reverse(marks_first) if forward else right_way
    evidence["text"] = backwards if forward and not _raised(part) else shown
    for text in dict.fromkeys((right_way, _reverse(marks_first) if forward else marks_first)):
        want = _wanted(font, text, script)
        if not evidence["shaped"]:
            evidence["shaped"] = [g.gid for g in _wanted(font, evidence["text"], script)[0]]
        plain = list(reversed(nominal(font, text)))
        exact = any(_drawn_as(font, part, w) for w in want)
        fitting = exact or any(_matches(font, part, w) for w in want)
        differences.append(Look.SAME if fitting else _difference(font, plain, want))
        fits = fits or differences[-1] is Look.SAME
        loose, placed = loose or (fitting and not exact), placed or exact
        lifted = lifted or (exact and any(not g.advance and (g.dx or g.dy) for w in want for g in w))
    letters = [c for c in right_way if unicodedata.category(c) != "Mn"]
    if not letters:
        return Look.UNSURE, evidence
    first, last = letters[0] in FINAL_ONLY, letters[-1] in FINAL_ONLY
    if len(letters) > 1 and first != last:
        evidence["text"] = backwards if first else shown
    if fits:
        if loose and not placed and not (first and not last):
            return Look.MARKS, {**evidence, "text": shown}
        if script == "Arab" and lifted:  # only shaping lifts a mark, and shaped backwards the letters would join
            return Look.SHAPED, {**evidence, "text": shown}
        if len(letters) < 2 or first == last:
            return Look.UNSURE if len(letters) > 1 else Look.SAME, {**evidence, "text": shown}
        return (Look.BACKWARDS if first else Look.SHAPED), evidence
    # Read the other way round the letters might be right, only with the word written backwards.
    if any(_matches_reversed(font, part, w) for w in _wanted(font, backwards, script)):
        return (Look.BACKWARDS if first and not last else Look.UNSURE), evidence
    if Look.MARKS in differences:
        return (Look.BACKWARDS if first and not last else Look.MARKS), evidence
    return Look.UNSHAPED, evidence


def _raised(part: Sequence[Placed]) -> bool:
    """Whether marks stand at other heights than the letters. A program that does that sets words from the right."""
    letters = {round(p.y) for p in part if p.char and unicodedata.category(p.char) == "Lo"}
    return any(p.char and unicodedata.category(p.char) == "Mn" and round(p.y) not in letters for p in part)


def _by_place(part: Sequence[Placed]) -> list[Placed]:
    """Reading order for left-to-right text: as drawn, unless the pieces were drawn out of order."""
    letters = [p for p in part if p.char and unicodedata.category(p.char) not in ("Mn", "Me", "Cf")]
    if all(a.x <= b.x + SAME_PLACE for a, b in pairwise(letters)):
        return list(part)
    return sorted(part, key=lambda p: p.x)


def _rtl_readings(part: Sequence[Placed]) -> tuple[str, bool]:
    """The characters in the order they were drawn, and whether that ran from left to right."""
    letters = [p for p in part if p.char and unicodedata.category(p.char) not in ("Mn", "Me", "Cf")]
    steps = [b.x - a.x for a, b in pairwise(letters)]
    forward = sum(s > 0 for s in steps) >= sum(s < 0 for s in steps)
    if any((s > 0) != forward for s in steps if abs(s) > SAME_PLACE):
        part, forward = sorted(part, key=lambda p: p.x), True
    return "".join(p.char or "" for p in part), forward


def _clusters(text: str) -> list[str]:
    out: list[str] = []
    for c in text:
        if out and unicodedata.category(c) in ("Mn", "Me"):
            out[-1] += c
        else:
            out.append(c)
    return out


def _reverse(text: str) -> str:
    """Reversed letter by letter, with marks kept after the letter they follow."""
    return "".join(reversed(_clusters(text)))


def _marks_after(text: str) -> str:
    """For text whose marks were drawn before their letter: each mark moved to after the next letter."""
    out, waiting = "", ""
    for c in text:
        if unicodedata.category(c) in ("Mn", "Me"):
            waiting += c
        else:
            out, waiting = out + c + waiting, ""
    return out + waiting


def _join(text: str) -> str:
    for pair, joined in _JOINED.items():
        text = text.replace(pair, joined)
    return text


def _wanted(font: LoadedFont, text: str, script: str, direction: str | None = None) -> list[list[Glyph]]:
    """What shaping gives, with and without the optional features."""
    out = [[g for g in shape(font, text, script, direction, f)] for f in (None, OPTIONAL_OFF)]
    return out if out[0] != out[1] else out[:1]


def _dotted(font: LoadedFont, text: str, glyphs: list[Glyph]) -> bool:
    """True when the shaping engine marked the text as impossible with a dotted circle."""
    circle = font.cmap.get(DOTTED_CIRCLE)
    return circle is not None and chr(DOTTED_CIRCLE) not in text and any(g.gid == circle for g in glyphs)


def _split(font: LoadedFont, want: list[Glyph]) -> tuple[list[str], set[str]]:
    spacing, marks = [], set()
    for g in want:
        if key := font.outline_key(g.gid):
            if g.advance:
                spacing.append(key)
            else:
                marks.add(key)
    return spacing, marks


def _same_glyphs(font: LoadedFont, part: Sequence[Placed], want: list[Glyph]) -> tuple[list[str], list[str]] | None:
    """The letters drawn and wanted, left to right, when both use the same set of glyphs."""
    keys = [(p.x, font.outline_key(p.gid)) for p in part if p.ink and p.gid is not None]
    if Counter(k for _, k in keys) != Counter(k for g in want if (k := font.outline_key(g.gid))):
        return None
    spacing, marks = _split(font, want)
    drawn = [k for _, k in sorted(keys, key=lambda t: t[0]) if k is not None and k not in marks]
    return drawn, [k for k in spacing if k not in marks]


def _matches(font: LoadedFont, part: Sequence[Placed], want: list[Glyph]) -> bool:
    both = _same_glyphs(font, part, want)
    return both is not None and both[0] == both[1]


def _matches_reversed(font: LoadedFont, part: Sequence[Placed], want: list[Glyph]) -> bool:
    both = _same_glyphs(font, part, want)
    return both is not None and both[0] == both[1][::-1]


def _drawn_as(font: LoadedFont, part: Sequence[Placed], want: list[Glyph]) -> bool:
    """True when everything drawn is where shaping puts it, whichever glyphs were used for it."""
    if _matches(font, part, want):
        return not _moved(font, part, want)
    drawn, wanted = _ink_of(font, part), _layout(font, want)
    if not drawn or len(drawn) != len(wanted):
        return False
    move = _furthest(_from_corner(drawn), _from_corner(wanted))
    return move is not None and move <= OFF_PLACE


def _ink_of(font: LoadedFont, placed: Sequence[Placed]) -> list[Ink]:
    return sorted(
        (x0 + p.x, y0 + p.y, x1 - x0, y1 - y0, abs(area))
        for p in placed if p.ink and p.gid is not None for x0, y0, x1, y1, area in font.contours(p.gid))


def _moved(font: LoadedFont, part: Sequence[Placed], want: list[Glyph]) -> bool:
    """True when the glyphs are right but a mark is away from its letter, or a letter is off the line."""
    _, marks = _split(font, want)
    pen = 0.0
    letters: list[tuple[str, float, float, int]] = []
    loose: list[tuple[str, float, float, int]] = []
    for g in want:
        if key := font.outline_key(g.gid):
            (letters if g.advance and key not in marks else loose).append((key, pen + g.dx, g.dy, g.cluster))
        pen += g.advance
    drawn = [(font.outline_key(p.gid), p.x, p.y) for p in part if p.ink and p.gid is not None]
    solid = sorted((d for d in drawn if d[0] not in marks), key=lambda d: d[1])
    free = [d for d in drawn if d[0] in marks]
    letters.sort(key=lambda w: w[1])
    if len(solid) != len(letters) or not letters:
        return False
    shifts = [(d[1] - w[1], d[2] - w[2]) for d, w in zip(solid, letters, strict=True)]
    line = sorted(y for _, y in shifts)[len(shifts) // 2]
    if any(abs(y - line) > OFF_LINE for _, y in shifts):
        return True
    for key, x, y, cluster in loose:
        at = min(range(len(letters)), key=lambda i: (letters[i][3] != cluster, abs(letters[i][1] - x)))
        distances = [max(abs(d[1] - x - shifts[at][0]), abs(d[2] - y - shifts[at][1])) for d in free if d[0] == key]
        if not distances or min(distances) > OFF_PLACE:
            return True
    return False


Ink = tuple[float, float, float, float, float]  # left, bottom, width, height, area


def _layout(font: LoadedFont, glyphs: Sequence[Glyph]) -> list[Ink]:
    out, pen = [], 0.0
    for g in glyphs:
        for x0, y0, x1, y1, area in font.contours(g.gid):
            out.append((x0 + pen + g.dx, y0 + g.dy, x1 - x0, y1 - y0, abs(area)))
        pen += g.advance
    return out


def _picture(font: LoadedFont, glyphs: Sequence[Glyph]) -> dict[int, int]:
    contours, pen = [], 0.0
    for g in glyphs:
        dx, dy = pen + g.dx, g.dy
        contours += [[(x + dx, y + dy) for x, y in c] for c in font.curves(g.gid)]
        pen += g.advance
    return fill(contours)


def _difference(font: LoadedFont, plain: Sequence[Glyph], wants: list[list[Glyph]]) -> Look:
    """How far the plain glyphs look from the shaped ones: the same, marks moved, or wrong."""
    drawn = _picture(font, plain)
    if any(difference(drawn, _picture(font, w)) < SAME_INK for w in wants):
        return Look.SAME
    looks = {_compare_ink(_layout(font, plain), _layout(font, w)) for w in wants}
    return next(look for look in (Look.SAME, Look.MARKS, Look.UNSHAPED) if look in looks)


def drawn_like(font: LoadedFont, placed: Sequence[Placed], text: str, script: str, direction: str | None = None) -> bool:
    """True when drawn glyphs look like this text, whichever glyphs they are.

    A letter with its dots can be one glyph or several. Marks and kerning may differ a little.
    """
    letters = [p for p in sorted(placed, key=lambda p: -p.x) if p.ink]
    if script == "Arab" and all(p.gid is not None and _is_old_form(font, p.gid, p.written) for p in letters):
        # Ready-joined letters can have other widths than the ones shaping picks for the same word.
        return unicodedata.normalize("NFKC", "".join(p.written or "" for p in letters)) == text
    drawn = _ink_of(font, placed)
    if not drawn:
        return False
    for want in _wanted(font, text, script, direction):
        wanted = _layout(font, want)
        if len(wanted) == len(drawn) and _compare_ink(_from_corner(drawn), _from_corner(wanted)) is not Look.UNSHAPED:
            return True
    return False


def _is_old_form(font: LoadedFont, gid: int, written: str | None) -> bool:
    """True for the glyph of a character that stands for one joined shape of an Arabic letter."""
    if not written or len(written) != 1 or not ("\ufb50" <= written <= "\ufdff" or "\ufe70" <= written <= "\ufefc"):
        return False
    own = font.cmap.get(ord(written))
    return own is not None and font.outline_key(own) == font.outline_key(gid)


def _from_corner(ink: list[Ink]) -> list[Ink]:
    """The same ink with its lower left corner at 0."""
    left, bottom = min(i[0] for i in ink), min(i[1] for i in ink)
    return [(i[0] - left, i[1] - bottom, *i[2:]) for i in ink]


def _compare_ink(a: list[Ink], b: list[Ink]) -> Look:
    move = _furthest(a, b)
    return Look.UNSHAPED if move is None else Look.SAME if move <= SAME_PLACE else Look.MARKS


def _furthest(a: list[Ink], b: list[Ink]) -> float | None:
    """How far a contour of one drawing is from its twin in the other, or None if one has no twin nearby."""
    if len(a) != len(b):
        return None
    left, furthest = list(b), 0.0
    for c in a:
        best, at = SMALL_MOVE + 1.0, -1
        for i, d in enumerate(left):
            same = abs(c[2] - d[2]) <= 12 and abs(c[3] - d[3]) <= 12 and abs(c[4] - d[4]) <= 0.08 * c[4] + 500
            move = max(abs(c[0] - d[0]), abs(c[1] - d[1]))
            if same and move < best:
                best, at = move, i
        if at < 0:
            return None
        del left[at]
        furthest = max(furthest, best)
    return furthest


def _is_consonant(c: str) -> bool | None:
    """None for scripts whose spelling rules aren't checked here."""
    n = ord(c)
    if 0x0900 <= n < 0x0D80:
        return 0x15 <= n % 0x80 <= 0x39 or 0x58 <= n % 0x80 <= 0x5F or n in (0x09F0, 0x09F1, 0x0D3A)
    if 0x0D80 <= n < 0x0E00:
        return 0x0D9A <= n <= 0x0DC6
    if 0x1780 <= n < 0x1800:
        return n <= 0x17A2
    if 0x1000 <= n < 0x10A0:
        return n <= 0x1021 or n in (0x103F, 0x1025) or 0x1050 <= n <= 0x1051 or 0x105A <= n <= 0x1061 or 0x1075 <= n <= 0x1081
    return None


def _is_vowel_sign(c: str) -> bool:
    n = ord(c)
    if 0x0900 <= n < 0x0D80:
        return 0x3E <= n % 0x80 <= 0x4C or 0x55 <= n % 0x80 <= 0x57
    return 0x0DCF <= n <= 0x0DDF or 0x17B6 <= n <= 0x17C5 or 0x102B <= n <= 0x1032


def _possible(text: str) -> bool:
    """False for spellings no one would type: a vowel sign with no consonant, or two on one letter."""
    before = ""
    for c in unicodedata.normalize("NFC", text):
        if unicodedata.category(c) == "Cf" or c in "\u093c\u09bc\u0a3c\u0abc\u0b3c" or c in _MEDIALS:
            continue
        burmese = "\u1000" <= c < "\u10a0"  # writes one vowel with two or three signs
        if _is_vowel_sign(c) and not (before and _is_vowel_sign(before) and burmese) and (
            not before or _is_vowel_sign(before) or _is_consonant(before) is False
        ):
            return False
        if c in _KILLERS and before and _is_vowel_sign(before):
            return False
        before = c
    return True


def _other_readings(text: str) -> Iterator[str]:
    """Texts whose correct drawing could look like these characters in this order."""
    if not any(c in BEFORE for c in text):
        return
    found = {_move_signs(text, chain) for chain in (False, True)}
    for t in list(found):
        for pair, joined in _KHMER_PAIRS.items():
            found.add(t.replace(pair, joined))
    yield from sorted(found - {text})


def _move_signs(text: str, chain: bool) -> str:
    """Move each sign drawn early to after the next consonant, or after a whole conjunct."""
    out: list[str] = []
    i = 0
    while i < len(text):
        if text[i] not in BEFORE:
            out.append(text[i])
            i += 1
            continue
        signs = ""
        while i < len(text) and text[i] in BEFORE:
            signs += text[i]
            i += 1
        cluster = text[i : i + 1]
        i += 1
        while i < len(text):
            if text[i] in "\u093c\u09bc\u0a3c\u0abc\u0b3c" or text[i] in _MEDIALS:
                cluster += text[i]
                i += 1
            elif (chain or text[i] in "\u17d2\u1039") and text[i] in _KILLERS and i + 1 < len(text):
                cluster += text[i : i + 2]
                i += 2
            else:
                break
        medials = "".join(s for s in signs if s in _MEDIALS) + "".join(c for c in cluster if c in _MEDIALS)
        letters = "".join(c for c in cluster if c not in _MEDIALS)
        out.append(letters + "".join(sorted(medials)) + "".join(s for s in signs if s not in _MEDIALS))
    return "".join(out)

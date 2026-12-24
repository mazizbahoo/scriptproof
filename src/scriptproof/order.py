"""Numbers and Latin words inside right-to-left text.

They run from left to right there too. Code that turns a whole line around turns them as well, and
then a bill for 1,250 says 052,1. The letters around the number look perfect.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from datetime import date
from typing import Literal

from .scripts import is_rtl, script_of

_ISLAND = re.compile(r"[dl]+(?:s[dl]+)*")
_JOINERS = ".,:/-\u066b\u066c"
_GROUPED = re.compile(r"[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?|[1-9]\d{0,2}(?:\.\d{3})+(?:,\d+)?|[1-9]\d?(?:,\d\d)*,\d{3}(?:\.\d+)?")
_DECIMAL = re.compile(r"(?:0|[1-9]\d*)[.,]\d+")
_DATE = re.compile(r"(\d{4})([-/.])(\d\d?)\2(\d\d?)|(\d\d?)([-/.])(\d\d?)\6(\d{4})")


def islands(text: str) -> Iterator[tuple[int, str]]:
    """Where each number or left-to-right word starts, and what it is."""
    kinds = "".join(map(_kind, text))
    for m in _ISLAND.finditer(kinds):
        yield m.start(), text[m.start() : m.end()]


def _kind(c: str) -> str:
    if unicodedata.category(c) == "Nd":
        return "d"
    if unicodedata.category(c)[0] == "L" and not is_rtl(script_of(c)):
        return "l"
    return "s" if c in _JOINERS else " "


def has_direction(island: str) -> bool:
    """False for a single digit or 1221, which read the same from both sides."""
    return island != island[::-1]


def needs_care(text: str) -> bool:
    """Whether turning a line around would spoil something in it."""
    return any(has_direction(i) for _, i in islands(text)) and any(is_rtl(script_of(c)) for c in text)


def direction(island: str) -> Literal["right", "turned"] | None:
    """What a number itself says about its direction, or None when it could be read from both sides.

    052,1 is no number that anyone writes, but 1,250 is.
    """
    forward, backward = _written_so(island), _written_so(island[::-1])
    if forward == backward:
        return None
    # A plain decimal says too little: 05.21 may be a time or a section, and 12.50 may be 05.21 turned around.
    if not (_strong(island) or _strong(island[::-1])):
        return None
    return "right" if forward else "turned"


def is_proof(turned: str) -> bool:
    """Whether nobody can have meant a number that `direction` calls turned. 052,1 may be a part number, but not 00.052,1."""
    meant = _plain(turned[::-1])
    return _is_date(meant) or sum(c in ".," for c in meant) > 1


def _plain(island: str) -> str:
    digits = "".join(str(unicodedata.digit(c)) if unicodedata.category(c) == "Nd" else c for c in island)
    return digits.replace("\u066b", ".").replace("\u066c", ",")


def _strong(island: str) -> bool:
    number = _plain(island)
    return bool(_GROUPED.fullmatch(number)) or _is_date(number)


def _written_so(island: str) -> bool:
    return _strong(island) or bool(_DECIMAL.fullmatch(_plain(island)))


def _is_date(number: str) -> bool:
    m = _DATE.fullmatch(number)
    if m is None:
        return False
    year, a, b = (int(x) for x in ((m[1], m[3], m[4]) if m[1] else (m[8], m[5], m[7])))
    if not (1300 <= year < 1500 or 1900 <= year < 2200 or 5700 <= year < 5900):  # Hijri, common and Hebrew years
        return False
    for month, day in ((a, b), (b, a)):
        try:
            date(2000, month, day)
        except ValueError:
            continue
        return True
    return False

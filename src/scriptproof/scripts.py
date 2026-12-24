"""Which script a piece of text is in, which way it reads, and whether it needs shaping."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from fontTools import unicodedata as ud

# Arabic, Syriac and N'Ko letters join; the others reorder, stack or combine letters.
JOINING = frozenset({"Arab", "Syrc", "Nkoo", "Mong", "Phag", "Mand", "Rohg", "Adlm"})
INDIC = frozenset({
    "Deva", "Beng", "Taml", "Telu", "Gujr", "Guru", "Mlym", "Knda", "Sinh", "Orya",
    "Khmr", "Mymr", "Tibt", "Java", "Bali", "Lana", "Cham", "Sund", "Tglg", "Newa",
})
COMPLEX = JOINING | INDIC | {"Thai", "Laoo", "Hebr", "Thaa"}

NAMES = {
    "Deva": "Devanagari", "Beng": "Bengali", "Taml": "Tamil", "Telu": "Telugu", "Gujr": "Gujarati",
    "Guru": "Gurmukhi", "Mlym": "Malayalam", "Knda": "Kannada", "Sinh": "Sinhala", "Orya": "Odia",
    "Khmr": "Khmer", "Mymr": "Myanmar", "Tibt": "Tibetan", "Laoo": "Lao", "Arab": "Arabic",
    "Hebr": "Hebrew", "Syrc": "Syriac", "Nkoo": "N'Ko", "Thaa": "Thaana", "Hani": "Chinese",
    "Hira": "Japanese", "Kana": "Japanese", "Hang": "Korean", "Latn": "Latin", "Cyrl": "Cyrillic",
    "Grek": "Greek", "Zyyy": "Common",
}
_NUMBER = re.compile(r"[0-9\u0660-\u0669\u06f0-\u06f9]+(?:[.,:/\u066b\u066c][0-9\u0660-\u0669\u06f0-\u06f9]+)*")


@dataclass(frozen=True)
class ScriptRun:
    """A stretch of text in one script and one direction, in reading order."""

    text: str
    script: str  # ISO 15924, such as "Deva"
    direction: str  # "ltr" or "rtl"


def script_name(script: str) -> str:
    """A readable name: "Devanagari" for "Deva"."""
    return NAMES.get(script) or str(ud.script_name(script, script)).replace("_", " ")


def needs_shaping(script: str) -> bool:
    """True when drawing one glyph per character can give wrong text in this script."""
    return script in COMPLEX


def is_rtl(script: str) -> bool:
    return bool(ud.script_horizontal_direction(script, "LTR") == "RTL")


@lru_cache(maxsize=4096)
def script_of(ch: str) -> str:
    """The script of one character. Marks and signs shared by scripts give "Zinh" or "Zyyy"."""
    code: str = ud.script(ch)
    if code in ("Zyyy", "Zinh"):
        used_by = ud.script_extension(ch) - {"Zyyy", "Zinh"}
        if len(used_by) == 1:
            return str(next(iter(used_by)))
        return code
    return "Zyyy" if code == "Zzzz" else code


def main_script(text: str) -> str:
    """The first script in the text that isn't shared by many."""
    return next((s for s in map(script_of, text) if s not in ("Zyyy", "Zinh")), "Zyyy")


def split_runs(text: str) -> list[ScriptRun]:
    """Split text into parts with one script and one direction.

    Spaces, punctuation and joiners stay with the text before them. Numbers inside right-to-left
    text become their own left-to-right part, because that is how they are written.
    """
    parts: list[tuple[str, str]] = []
    start, current = 0, "Zyyy"
    for i, ch in enumerate(text):
        script = script_of(ch)
        if script in ("Zyyy", "Zinh") or script == current:
            continue
        if current != "Zyyy":
            parts.append((text[start:i], current))
            start = i
        current = script
    if text[start:]:
        parts.append((text[start:], current))
    runs: list[ScriptRun] = []
    for piece, script in parts:
        if not is_rtl(script):
            runs.append(ScriptRun(piece, script, "ltr"))
            continue
        at = 0
        for m in _NUMBER.finditer(piece):
            if piece[at : m.start()]:
                runs.append(ScriptRun(piece[at : m.start()], script, "rtl"))
            runs.append(ScriptRun(m[0], script, "ltr"))
            at = m.end()
        if piece[at:]:
            runs.append(ScriptRun(piece[at:], script, "rtl"))
    return runs

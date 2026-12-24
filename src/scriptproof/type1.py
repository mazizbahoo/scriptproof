"""Glyph names and codes of a Type 1 font, without its outlines.

Rebuilding the outlines takes a second or two for a large font. Most text needs only the names, so the
outlines wait until something asks for them.
"""

from __future__ import annotations

import re
from typing import Any

from fontTools.encodings.StandardEncoding import StandardEncoding

from .fontfile import FontError, LoadedFont

_ENCRYPTED = re.compile(rb"currentfile\s+eexec(?:\r\n|[ \t\r\n])")
_HEX = re.compile(rb"\s*[0-9A-Fa-f]{4}")
_GLYPH = re.compile(rb"\s*/([^\s/{}\[\]()<>%]+)\s+(\d+)\s+(?:RD|-\||\S+)[ ]")
_CODE = re.compile(rb"dup\s+(\d+)\s*/([^\s/{}\[\]()<>%]+)\s+put\b")


def _decrypt(data: bytes) -> bytes:
    key, out = 55665, bytearray()
    for c in data:
        out.append(c ^ (key >> 8))
        key = (c + key) * 52845 + 22719 & 0xFFFF
    return bytes(out[4:])


def names_and_codes(data: bytes) -> tuple[list[str], list[str]] | None:
    """All glyph names, with .notdef first, and the glyph name of each code. None when this isn't plain to see."""
    start = _ENCRYPTED.search(data)
    if start is None:
        return None
    clear, hidden = data[: start.start()], data[start.end() :]
    if _HEX.match(hidden):
        digits = re.sub(rb"[^0-9A-Fa-f]", b"", hidden)
        hidden = bytes.fromhex(digits[: len(digits) // 2 * 2].decode("ascii"))
    private = _decrypt(hidden)
    table = re.search(rb"/CharStrings\s+(\d+)[^/]*?begin\b", private)
    if table is None:
        return None
    names, at = [], table.end()
    while m := _GLYPH.match(private, at):
        names.append(m[1].decode("latin-1"))
        at = private.find(b"/", m.end() + int(m[2]))  # after the drawing comes a word such as ND, then the next name
        if at < 0:
            break
    if not names or len(set(names)) != len(names):
        return None
    codes = [".notdef"] * 256
    if re.search(rb"/Encoding\s+StandardEncoding\s+def", clear):
        codes = list(StandardEncoding)
    else:
        for code, name in _CODE.findall(clear):
            if int(code) < 256:
                codes[int(code)] = name.decode("latin-1")
    return [".notdef", *(n for n in names if n != ".notdef")], codes


class Type1(LoadedFont):
    """A Type 1 font that is rebuilt when its outlines are first needed. That can raise FontError."""

    def __init__(self, data: bytes, names: list[str], codes: list[str]) -> None:
        self._source = data
        self.names, self.encoding = names, codes
        self.index, self.path, self.variations = 0, None, {}
        self._keys, self._contours, self._curves, self.found = {}, {}, {}, {}

    def __getattr__(self, name: str) -> Any:
        if name not in ("data", "face", "hb", "upem"):
            raise AttributeError(name)
        whole = LoadedFont.from_type1(self._source)
        if whole.names != self.names or whole.encoding != self.encoding:
            raise FontError("the names in this Type 1 font could not be read")
        self.data, self.face, self.hb, self.upem = whole.data, whole.face, whole.hb, whole.upem
        return self.__dict__[name]


def load(data: bytes) -> LoadedFont:
    found = names_and_codes(data)
    return LoadedFont.from_type1(data) if found is None else Type1(data, *found)

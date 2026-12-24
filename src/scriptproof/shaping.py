"""What HarfBuzz would draw for a text, and what drawing one glyph per character gives."""

from __future__ import annotations

from dataclasses import dataclass

import uharfbuzz as hb

from .fontfile import LoadedFont
from .scripts import is_rtl

# Features a careful program may turn off without making the text wrong.
OPTIONAL_OFF = {"liga": False, "clig": False, "calt": False, "kern": False, "dlig": False, "hlig": False}


@dataclass(frozen=True)
class Glyph:
    gid: int
    cluster: int  # index of the first character it stands for
    advance: float = 0  # in thousandths of an em, like the rest
    dx: float = 0
    dy: float = 0


def shape(
    font: LoadedFont,
    text: str,
    script: str,
    direction: str | None = None,
    features: dict[str, bool] | None = None,
) -> list[Glyph]:
    """Shape one run. Glyphs come back left to right, as they stand on the page."""
    if not text:
        return []
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    if script not in ("Zyyy", "Zinh"):
        buf.script = script
    buf.direction = direction or ("rtl" if is_rtl(script) else "ltr")
    hb.shape(font.hb, buf, features or {})
    k = 1000 / font.upem
    return [
        Glyph(i.codepoint, i.cluster, p.x_advance * k, p.x_offset * k, p.y_offset * k)
        for i, p in zip(buf.glyph_infos, buf.glyph_positions, strict=True)
    ]


def nominal(font: LoadedFont, text: str) -> list[Glyph]:
    """One glyph per character, in the order typed, with no shaping at all."""
    k = 1000 / font.upem
    return [
        Glyph(g, i, font.hb.get_glyph_h_advance(g) * k)
        for i, g in enumerate(font.cmap.get(ord(c), 0) for c in text)
    ]

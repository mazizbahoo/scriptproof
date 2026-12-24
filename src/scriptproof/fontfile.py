"""Load a font, whole or cut down inside a PDF, and compare its glyphs by outline.

A PDF usually keeps only the glyphs it uses and gives them new numbers, so numbers can't be compared
between a PDF and the font it came from. Outlines can.
"""

from __future__ import annotations

import hashlib
import io
from functools import cached_property
from pathlib import Path

import uharfbuzz as hb
from fontTools.ttLib import TTFont, TTLibError, newTable

Contour = tuple[float, float, float, float, float]  # box and signed area, in thousandths of an em


class FontError(Exception):
    """The font can't be read."""


class _Pen:
    """Collects contours as plain numbers. With `smooth`, curves become points along the curve."""

    def __init__(self, smooth: bool = False) -> None:
        self.contours: list[list[tuple[float, float]]] = []
        self.smooth = smooth

    def moveTo(self, p: tuple[float, float]) -> None:
        self.contours.append([p])

    def lineTo(self, p: tuple[float, float]) -> None:
        self.contours[-1].append(p)

    def qCurveTo(self, *points: tuple[float, float]) -> None:
        if not self.smooth:
            self.contours[-1].extend(points)
            return
        (ax, ay), (bx, by), (cx, cy) = self.contours[-1][-1], *points
        for i in range(1, 9):
            t = i / 8
            u = 1 - t
            self.contours[-1].append(
                (u * u * ax + 2 * u * t * bx + t * t * cx, u * u * ay + 2 * u * t * by + t * t * cy))

    def curveTo(self, *points: tuple[float, float]) -> None:
        if not self.smooth:
            self.contours[-1].extend(points)
            return
        (ax, ay), (bx, by), (cx, cy), (dx, dy) = self.contours[-1][-1], *points
        for i in range(1, 9):
            t = i / 8
            u = 1 - t
            p, q, r, s = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
            self.contours[-1].append((p * ax + q * bx + r * cx + s * dx, p * ay + q * by + r * cy + s * dy))

    def closePath(self) -> None:
        pass

    endPath = closePath


class LoadedFont:
    """One font at one set of axis values."""

    def __init__(
        self, data: bytes, index: int = 0, path: Path | None = None, variations: dict[str, float] | None = None
    ) -> None:
        self.data, self.index, self.path = data, index, path
        self.variations = variations or {}
        try:
            self.face = hb.Face(data, index)
            self.hb = hb.Font(self.face)
        except Exception as e:
            raise FontError(str(e)) from e
        if not self.face.glyph_count:
            raise FontError("no glyphs")
        if self.variations:
            self.hb.set_variations(self.variations)
        self.upem: int = self.face.upem or 1000
        self._keys: dict[int, str | None] = {}
        self._contours: dict[int, tuple[Contour, ...]] = {}
        self._curves: dict[int, list[list[tuple[float, float]]]] = {}
        self.found: dict[LoadedFont, dict[int, int | None]] = {}  # glyph numbers in other fonts

    @classmethod
    def open(cls, path: str | Path, index: int = 0, variations: dict[str, float] | None = None) -> LoadedFont:
        path = Path(path)
        try:
            return cls(path.read_bytes(), index, path, variations)
        except OSError as e:
            raise FontError(e.strerror or str(e)) from e

    @classmethod
    def from_cff(cls, data: bytes) -> LoadedFont:
        """A bare CFF table, as PDFs store fonts with PostScript outlines."""
        font = TTFont(sfntVersion="OTTO")
        cff = newTable("CFF ")
        try:
            cff.decompile(data, font)
            top = cff.cff.topDictIndex[0]
            count, order = len(top.CharStrings), list(top.charset)
            matrix = getattr(top, "FontMatrix", None) or [0.001]
            upem = round(1 / matrix[0]) if matrix[0] else 1000
        except Exception as e:
            raise FontError(str(e)) from e
        if not 16 <= upem <= 16384:
            raise FontError(f"{upem} units in an em")
        font.setGlyphOrder(order)
        out = io.BytesIO()
        head, maxp = newTable("head"), newTable("maxp")
        for name in ("tableVersion", "fontRevision", "checkSumAdjustment", "created", "modified", "xMin", "yMin",
                     "xMax", "yMax", "macStyle", "lowestRecPPEM", "fontDirectionHint", "indexToLocFormat",
                     "glyphDataFormat", "flags"):
            setattr(head, name, 0)
        head.tableVersion, head.magicNumber, head.unitsPerEm = 1.0, 0x5F0F3CF5, upem
        maxp.tableVersion, maxp.numGlyphs = 0x00005000, count
        font.recalcBBoxes = font.recalcTimestamp = False
        font["head"], font["maxp"] = head, maxp
        raw = newTable("CFF ")
        raw.compile = lambda _font: data
        font["CFF "] = raw
        font.save(out, reorderTables=None)
        loaded = cls(out.getvalue())
        loaded.names = order
        return loaded

    @classmethod
    def from_type1(cls, data: bytes) -> LoadedFont:
        """A Type 1 font, rebuilt as OpenType so the rest of the code sees one kind of font."""
        from fontTools.fontBuilder import FontBuilder
        from fontTools.pens.t2CharStringPen import T2CharStringPen
        from fontTools.t1Lib import T1Font

        source = T1Font.__new__(T1Font)
        source.data, source.encoding = data, "ascii"
        try:
            source.parse()
            glyphs = source.getGlyphSet()
            order = [".notdef", *(n for n in glyphs if n != ".notdef")]
            strings, metrics = {}, {}
            for name in order:
                pen = T2CharStringPen(0, glyphs)
                if name in glyphs:
                    glyphs[name].draw(pen)
                strings[name], metrics[name] = pen.getCharString(), (0, 0)
            scale = source["FontMatrix"][0] or 0.001
            fb = FontBuilder(round(1 / scale), isTTF=False)
            fb.setupGlyphOrder(order)
            fb.setupCharacterMap({})
            fb.setupCFF("T1", {}, strings, {})
            fb.setupHorizontalMetrics(metrics)
            fb.setupHorizontalHeader()
            out = io.BytesIO()
            fb.save(out)
            encoding = source.font["Encoding"]
        except Exception as e:
            raise FontError(f"unreadable Type 1 font: {e}") from e
        loaded = cls(out.getvalue())
        loaded.names = order
        loaded.encoding = list(encoding) if isinstance(encoding, (list, tuple)) else None
        return loaded

    encoding: list[str] | None = None  # built-in encoding of a Type 1 font: code to glyph name
    names: list[str] | None = None  # CFF glyph names, or "cid00012" for fonts keyed by number

    @cached_property
    def tt(self) -> TTFont:
        return TTFont(io.BytesIO(self.data), fontNumber=self.index, lazy=True)

    @cached_property
    def glyph_count(self) -> int:
        return int(self.face.glyph_count)

    @cached_property
    def cmap(self) -> dict[int, int]:
        """Unicode character to glyph number."""
        chars = set(self.face.unicodes)
        return {c: g for c in sorted(chars) if (g := self.hb.get_nominal_glyph(c)) is not None}

    def advance(self, gid: int) -> float:
        """How much room the font gives a glyph, in thousandths of an em."""
        return float(self.hb.get_glyph_h_advance(gid)) * 1000 / self.upem

    @cached_property
    def _rooms(self) -> dict[str, float]:
        found: dict[str, float] = {}
        for gid in range(self.glyph_count):
            if key := self.outline_key(gid):
                found[key] = max(found.get(key, 0), self.advance(gid))
        return found

    def room(self, gid: int) -> float:
        """The most room the font gives to this drawing. The same drawing can be a mark and a letter of its own."""
        return self._rooms.get(self.outline_key(gid) or "", self.advance(gid))

    @cached_property
    def tables(self) -> frozenset[str]:
        try:
            return frozenset(self.face.table_tags)
        except UnicodeDecodeError:  # a damaged font
            return frozenset()

    @cached_property
    def mark_glyphs(self) -> frozenset[int]:
        """Glyphs the font calls marks, which sit on a letter and take no room."""
        try:
            table = self.tt["GDEF"].table.GlyphClassDef
            order = {n: i for i, n in enumerate(self.tt.getGlyphOrder())}
            return frozenset(order[n] for n, kind in table.classDefs.items() if kind == 3 and n in order)
        except Exception:
            return frozenset()

    @property
    def has_layout(self) -> bool:
        return "GSUB" in self.tables or "GPOS" in self.tables

    @cached_property
    def ps_name(self) -> str:
        return self._name(6)

    @cached_property
    def full_name(self) -> str:
        return self._name(4) or self.ps_name

    def _name(self, number: int) -> str:
        try:
            return str(self.tt["name"].getDebugName(number) or "")
        except (KeyError, TTLibError, AssertionError):
            return ""

    def _draw(self, gid: int, smooth: bool = False) -> list[list[tuple[float, float]]]:
        pen = _Pen(smooth)
        if 0 <= gid < self.glyph_count:
            self.hb.draw_glyph_with_pen(gid, pen)
        return [c for c in pen.contours if len(c) > 1]

    def outline_key(self, gid: int) -> str | None:
        """A short text that is the same for the same points. None when nothing is drawn."""
        if gid not in self._keys:
            contours = self._draw(gid)
            self._keys[gid] = (
                hashlib.blake2b(f"{self.upem}{contours}".encode(), digest_size=12).hexdigest()
                if contours else None
            )
        return self._keys[gid]

    def contours(self, gid: int) -> tuple[Contour, ...]:
        """The box and area of each contour, which don't depend on how the curve was written."""
        if gid not in self._contours:
            found = []
            # The points are not kept: for a whole font they take hundreds of megabytes.
            for c in self._curves.get(gid) or self._points(gid):
                xs, ys = [p[0] for p in c], [p[1] for p in c]
                area = sum(xs[i - 1] * ys[i] - xs[i] * ys[i - 1] for i in range(len(c))) / 2
                found.append((min(xs), min(ys), max(xs), max(ys), area))
            self._contours[gid] = tuple(sorted(found))
        return self._contours[gid]

    def curves(self, gid: int) -> list[list[tuple[float, float]]]:
        """Points along the outline, in thousandths of an em."""
        if gid not in self._curves:
            self._curves[gid] = self._points(gid)
        return self._curves[gid]

    def _points(self, gid: int) -> list[list[tuple[float, float]]]:
        k = 1000 / self.upem
        return [[(x * k, y * k) for x, y in c] for c in self._draw(gid, smooth=True)]

    @cached_property
    def starts_with_box(self) -> bool:
        """Whether glyph 0 has a frame around it: four corners and straight sides."""
        contours = self._draw(0)
        if not contours:
            return False
        frame = max(contours, key=lambda c: (max(x for x, _ in c) - min(x for x, _ in c)) * (max(y for _, y in c) - min(y for _, y in c)))
        return len({x for x, _ in frame}) == 2 and len({y for _, y in frame}) == 2

    @cached_property
    def by_key(self) -> dict[str, int]:
        """Outline to the first glyph that has it."""
        found: dict[str, int] = {}
        for gid in range(self.glyph_count):
            if key := self.outline_key(gid):
                found.setdefault(key, gid)
        return found

    @cached_property
    def _by_box(self) -> dict[tuple[int, int, int, int], list[int]]:
        found: dict[tuple[int, int, int, int], list[int]] = {}
        for gid in range(self.glyph_count):
            if c := self.contours(gid):
                found.setdefault(_box(c), []).append(gid)
        return found

    def find(self, other: LoadedFont, gid: int) -> int | None:
        """This font's glyph with the same drawing as one in another font, or None.

        Exact outlines are tried first. Some programs rewrite curves or round points on the way into
        a PDF, so the box and area of every contour are compared next.
        """
        if (key := other.outline_key(gid)) is None:
            return None
        if (same := self.by_key.get(key)) is not None:
            return same
        wanted = other.contours(gid)
        x0, y0, x1, y1 = _box(wanted)
        near = (-1, 0, 1)
        places = [(x0 + a, y0 + b, x1 + c, y1 + d) for a in near for b in near for c in near for d in near]
        close = [g for p in places for g in self._by_box.get(p, ()) if same_contours(self.contours(g), wanted)]
        if gid in close:  # looks the same and has the same number
            return gid
        return min(close) if len(close) == 1 or len({self.outline_key(g) for g in close}) == 1 else None


def _box(contours: tuple[Contour, ...]) -> tuple[int, int, int, int]:
    """The box around a glyph in steps of 4 thousandths of an em."""
    return (
        round(min(c[0] for c in contours) / 4), round(min(c[1] for c in contours) / 4),
        round(max(c[2] for c in contours) / 4), round(max(c[3] for c in contours) / 4),
    )


def same_contours(a: tuple[Contour, ...], b: tuple[Contour, ...], slack: float = 3) -> bool:
    """True when two glyphs draw the same shapes in the same places, give or take rounding."""
    if len(a) != len(b):
        return False
    left = list(b)
    for c in a:
        room = slack * 2 * ((c[2] - c[0]) + (c[3] - c[1])) + 20
        for i, d in enumerate(left):
            if all(abs(c[k] - d[k]) <= slack for k in range(4)) and abs(abs(c[4]) - abs(d[4])) <= room:
                del left[i]
                break
        else:
            return False
    return True

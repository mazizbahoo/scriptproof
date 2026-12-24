"""Tiny black-and-white pictures of words, for telling whether two drawings look the same."""

from __future__ import annotations

from collections.abc import Iterable

Point = tuple[float, float]

CELL = 10  # thousandths of an em, so an em is 100 cells
NEAR = 2  # ink this many cells away still counts as the same


def fill(contours: Iterable[list[Point]]) -> dict[int, int]:
    """Rows of cells, each a whole number whose bits are the inked cells. Overlaps stay filled."""
    crossings: dict[int, list[tuple[float, int]]] = {}
    for contour in contours:
        previous = contour[-1]
        for point in contour:
            (x0, y0), (x1, y1) = previous, point
            previous = point
            if y0 == y1:
                continue
            way = 1 if y1 > y0 else -1
            if way < 0:
                x0, y0, x1, y1 = x1, y1, x0, y0
            slope = (x1 - x0) / (y1 - y0)
            row = int(y0 // CELL)
            if (row + 0.5) * CELL < y0:
                row += 1
            while (middle := (row + 0.5) * CELL) < y1:
                crossings.setdefault(row, []).append((x0 + (middle - y0) * slope, way))
                row += 1
    rows = {}
    for row, found in crossings.items():
        found.sort()
        bits = depth = 0
        start = 0.0
        for x, way in found:
            if depth == 0:
                start = x
            depth += way
            if depth == 0:
                a, b = round(start / CELL) + _LEFT, round(x / CELL) + _LEFT
                if b > a:
                    bits |= ((1 << (b - a)) - 1) << a
        rows[row] = bits
    return rows


_LEFT = 400  # room for ink left of the start


def _grow(rows: dict[int, int]) -> dict[int, int]:
    wide = {}
    for row, bits in rows.items():
        for by in range(1, NEAR + 1):
            bits |= rows[row] << by | rows[row] >> by
        wide[row] = bits
    out: dict[int, int] = {}
    for row, bits in wide.items():
        for r in range(row - NEAR, row + NEAR + 1):
            out[r] = out.get(r, 0) | bits
    return out


def difference(a: dict[int, int], b: dict[int, int]) -> float:
    """Ink in either picture with no ink near it in the other, in em squares."""
    lone = 0
    for one, other in ((a, _grow(b)), (b, _grow(a))):
        for row, bits in one.items():
            lone += (bits & ~other.get(row, 0)).bit_count()
    return lone * (CELL / 1000) ** 2

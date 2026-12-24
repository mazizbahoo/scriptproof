"""Judge the text a PDF draws.

A word is called broken only with proof: every glyph is the plain one for its character, a shaping
engine would draw something else, and no other reading of the same glyphs makes them right.
"""

from __future__ import annotations

import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from itertools import pairwise
from pathlib import Path
from typing import Any

from . import fixes, order
from .compare import Look, Placed, drawn_like, judge_word
from .fontfile import FontError, LoadedFont, same_contours
from .forms import order_of_forms
from .guess import looks_unshaped, seems_typed
from .model import Finding, Level, Report
from .pdf import FPDF_TAG, DrawnGlyph, DrawnRun, PdfFont, Reader, open_pdf
from .reference import FontShelf
from .scripts import JOINING, is_rtl, main_script, needs_shaping, script_name, script_of, split_runs
from .shaping import OPTIONAL_OFF, shape

UNKNOWN = "\ufffd"
SAME_SPOT = 80  # thousandths of an em
WRONG_WIDTH = 300  # thousandths of an em; rounding and letter spacing stay far below this
TEAR = 0.25  # ems of nothing inside a word of Latin letters or digits
GAP = 0.18  # an empty space this wide, in ems, separates words even without a space character


@dataclass
class Options:
    fonts: list[Path] = field(default_factory=list)
    font_dirs: list[Path] = field(default_factory=list)
    use_installed: bool = True
    expect: str | None = None


@dataclass
class _Letter:
    run: DrawnRun
    glyph: DrawnGlyph
    char: str | None = None  # the character whose plain glyph this is, or None for a shaped glyph
    gid: int | None = None  # number in the reference font
    also: tuple[str, ...] = ()  # other characters whose plain glyph looks the same


@dataclass
class _Line:
    """Letters drawn next to each other in one font."""

    page: int
    font: str
    size: float
    angle: float
    letters: list[_Letter]

    @property
    def written(self) -> str:
        return "".join(x.glyph.text or "" for x in self.letters)


def _blank(ch: str | None) -> bool:
    return ch is not None and (not ch.strip() or all(unicodedata.category(c) in ("Zs", "Cc") for c in ch))


def lines(runs: Iterable[DrawnRun]) -> Iterator[_Line]:
    """Join text that was drawn piece by piece, as long as each piece touches the one before it."""
    line: _Line | None = None
    left = right = base = 0.0
    last = (0.0, 0.0)
    for run in runs:
        if not run.visible or not run.size:
            continue
        em = run.size
        for g in run.glyphs:
            along, across = _turn(g.x, g.y, run.angle)
            near = (
                line is not None and line.page == run.page and line.font == run.font.name
                and abs(line.size - em) < 0.02 * em and abs(line.angle - run.angle) < 0.5
                and (abs(across - base) < (0.9 if g.advance else 1.5) * em  # marks can stand high above the line
                     # Nastaliq climbs, step by step, higher than that within one word.
                     or (abs(across - last[1]) < 0.9 * em and abs(along - last[0]) < em))
                and along < right + 1.5 * em and along + g.advance > left - 1.5 * em
            )
            if line is None or not near:
                if line is not None:
                    yield line
                line = _Line(run.page, run.font.name, em, run.angle, [])
                left, right, base = along, along, across
            line.letters.append(_Letter(run, g))
            last = along, across
            left, right = min(left, along), max(right, along + g.advance)
    if line is not None:
        yield line


def _turn(x: float, y: float, angle: float) -> tuple[float, float]:
    """Position along and across a line of text that may be rotated."""
    if angle == 0:
        return x, y
    from math import cos, radians, sin

    a = radians(angle)
    return x * cos(a) + y * sin(a), y * cos(a) - x * sin(a)


def words(line: _Line) -> Iterator[list[_Letter]]:
    """Split a line at spaces and at gaps."""
    word: list[_Letter] = []
    marks: list[_Letter] = []  # seen since the last letter; some programs draw a mark before its letter
    left = right = 0.0
    room = GAP * line.size

    def place(letter: _Letter) -> float:
        return _turn(letter.glyph.x, letter.glyph.y, line.angle)[0]

    for letter in line.letters:
        g = letter.glyph
        along = place(letter)
        if _blank(letter.char or g.text) and not _ink(letter):
            if word or marks:
                yield word + marks
            word, marks = [], []
        elif abs(g.advance) < 0.001 * line.size:
            marks.append(letter)
        elif word and not (left - room <= along + g.advance and along <= right + room):
            near = [m for m in marks if min(abs(place(m) - left), abs(place(m) - right)) <= room or left < place(m) < right]
            yield word + near
            word = [*(m for m in marks if m not in near), letter]
            marks, left, right = [], along, along + g.advance
        else:
            if not word:
                left = right = along
            word += [*marks, letter]
            marks, left, right = [], min(left, along), max(right, along + g.advance)
    if word or marks:
        yield word + marks


def _from_the_right(parts: list[str]) -> list[str]:
    """Pieces of right-to-left text that were drawn from the left, in typing order. Numbers keep theirs."""
    marks_first = unicodedata.category(parts[-1][-1]) != "Mn"  # as shaping and python-bidi put them
    groups: list[list[str]] = [[]]
    for part in parts:
        mark = all(unicodedata.category(c) == "Mn" for c in part)
        if marks_first:
            groups[-1].insert(0, part)
            if not mark:
                groups.append([])
        elif mark:
            groups[-1].append(part)
        else:
            groups.append([part])
    text = "".join("".join(g) for g in reversed(groups))
    for start, island in order.islands(text):
        text = text[:start] + island[::-1] + text[start + len(island) :]
    return [text]


def _islands(line: _Line) -> Iterator[tuple[str, list[_Letter]]]:
    """Numbers and left-to-right words, each as it stands on the page."""
    for word in words(line):
        row = sorted(word, key=lambda x: _turn(x.glyph.x, x.glyph.y, line.angle)[0])
        chars = [x.char or x.glyph.text or UNKNOWN for x in row]
        for start, island in order.islands("".join(c if len(c) == 1 else UNKNOWN for c in chars)):
            yield island, row[start : start + len(island)]


def _ink(letter: _Letter) -> bool:
    program, gid = letter.run.font.program, letter.glyph.gid
    return program is not None and gid is not None and program.outline_key(gid) is not None


class _Torn:
    """Collects words with a hole in them, out of the text of one block after another."""

    def __init__(self, page_count: str) -> None:
        self.page_count = page_count  # fpdf2 keeps more room for it than it needs
        self.lines: list[tuple[_Line, int]] = []
        self.runs: list[DrawnRun] = []  # of one block, in one font and size
        self.hole = False
        self.row: list[_Letter] = []
        self.holes: list[int] = []

    def add(self, run: DrawnRun) -> None:
        if self.runs:
            last = self.runs[-1]
            if (last.block, last.font.name, last.size) != (run.block, run.font.name, run.size):
                self._look()
            else:  # every letter follows the one before it, except where a new command starts
                a = next((g for g in reversed(last.glyphs) if g.advance), None)
                b = next((g for g in run.glyphs if g.advance), None)
                self.hole = self.hole or a is None or b is None or _hole(a, b, run.angle) > GAP * run.size
        self.runs.append(run)

    def _look(self) -> None:
        if self.hole:
            for run in self.runs:
                self._letters(run)
            self._end()
        self.runs, self.hole = [], False

    def _letters(self, run: DrawnRun) -> None:
        for g in run.glyphs:
            if _blank(g.text):
                self._end()
                continue
            before = next((x.glyph for x in reversed(self.row) if x.glyph.advance), None)
            if (before is not None and g.advance and _hole(before, g, run.angle) > GAP * run.size
                    and self.row[-1].run.text != self.page_count):
                self.holes.append(len(self.row))
            self.row.append(_Letter(run, g))

    def _end(self) -> None:
        if self.holes:
            run = self.row[0].run
            line = _Line(run.page, run.font.name, run.size, run.angle, self.row)
            self.lines += [(line, at) for at in self.holes]
        self.row, self.holes = [], []

    def found(self) -> Iterator[tuple[_Line, int]]:
        self._look()
        for line, at in self.lines:
            solid = [x.glyph for x in line.letters[:at] if x.glyph.advance]
            if needs_shaping(main_script(line.written)) or _hole(solid[-1], line.letters[at].glyph, line.angle) > TEAR * line.size:
                yield line, at


def _hole(a: DrawnGlyph, b: DrawnGlyph, angle: float) -> float:
    """Room between two letters that follow each other, in points."""
    return _turn(b.x - a.x, b.y - a.y, angle)[0] - a.advance


def _wider_than_shaped(reference: _Reference, line: _Line, at: int, script: str) -> bool:
    """Whether the hole before a letter is one that the font doesn't ask for."""
    font = reference.font
    text = "".join(x.glyph.text or "" for x in line.letters)
    drawn = [(x, reference.gid(x.run.font.program, x.glyph.gid)) for x in line.letters
             if x.glyph.advance and x.run.font.program is not None and x.glyph.gid is not None]
    here = next((i for i, (x, _) in enumerate(drawn) if x is line.letters[at]), 0)
    for features in (None, OPTIONAL_OFF):
        pen, want = 0.0, []
        for g in shape(font, text, script, features=features):
            if g.advance:
                want.append((pen + g.dx, font.outline_key(g.gid)))
            pen += g.advance
        if here and [k for _, k in want] == [font.outline_key(gid) if gid is not None else None for _, gid in drawn]:
            a, b = drawn[here - 1][0].glyph, drawn[here][0].glyph
            step = (_hole(a, b, line.angle) + a.advance) * 1000 / line.size
            return step - (want[here][0] - want[here - 1][0]) > 1000 * GAP
    return False


class _Reference:
    """The full font behind one font in the PDF, and the character each plain glyph stands for."""

    def __init__(self, font: LoadedFont) -> None:
        self.font = font
        self.plain: dict[str, list[str]] = defaultdict(list)
        for code, gid in font.cmap.items():
            if key := font.outline_key(gid):
                self.plain[key].append(chr(code))

    @cached_property
    def scripts(self) -> set[str]:
        """The scripts with letters in this font that need shaping."""
        letters = {script_of(chr(c)) for c in self.font.cmap if unicodedata.category(chr(c)) == "Lo"}
        return {s for s in letters if needs_shaping(s)}

    def gid(self, program: LoadedFont, gid: int) -> int | None:
        # Kept on the program, which dies with the file, not here, where it would outlive it.
        known: dict[int, int | None] = program.found.setdefault(self.font, {})
        if gid not in known:
            known[gid] = self.font.find(program, gid)
        return known[gid]

    def char(self, gid: int | None, written: str | None, script: str) -> str | None:
        """The character whose plain glyph this is. The file's own claim is used when it fits.

        Joined Arabic letters have old "presentation form" characters of their own, and some fonts give their
        ligatures private ones. They don't count: such a glyph was chosen by something that shapes.
        """
        if gid is None:
            return written if written and len(written) == 1 else None
        key = self.font.outline_key(gid)
        if written and len(written) == 1:
            own = self.font.cmap.get(ord(written))
            if own is not None and self.font.outline_key(own) == key and not _never_typed(written):
                return written
        known = self.plain.get(key or "", [])
        return next((c for c in known if script_of(c) == script and not _never_typed(c)), None) or next(
            (c for c in known if script_of(c) in ("Zinh", "Zyyy") and not _never_typed(c)), None)

    def also(self, gid: int | None, char: str | None, script: str) -> tuple[str, ...]:
        """Other marks with the same plain glyph. Only marks: a dot can be one of five Hebrew ones."""
        if gid is None or char is None or unicodedata.category(char) != "Mn":
            return ()
        known = self.plain.get(self.font.outline_key(gid) or "", [])
        return tuple(c for c in known if c != char and unicodedata.category(c) == "Mn" and script_of(c) in (script, "Zinh"))


@lru_cache(maxsize=256)
def _as_reference(font: LoadedFont) -> _Reference:
    return _Reference(font)


def _presentation(ch: str) -> bool:
    return "\ufb50" <= ch <= "\ufdff" or "\ufe70" <= ch <= "\ufefc"


def _joined_by_hand(found: Iterable[_Line]) -> bool:
    """Whether all Arabic letters are the old characters that stand for joined shapes."""
    letters = [c for line in found for c in line.written if unicodedata.category(c) == "Lo" and script_of(c) == "Arab"]
    return len(letters) > 1 and all(_presentation(c) for c in letters)


def _never_typed(ch: str) -> bool:
    return _presentation(ch) or unicodedata.category(ch) == "Co"


@dataclass
class _Judged:
    line: _Line
    reference: _Reference
    words: list[tuple[Look, dict[str, Any]]]


class Checker:
    """Checks files one after another and remembers the fonts it found."""

    def __init__(self, options: Options | None = None, shelf: FontShelf | None = None) -> None:
        self.options = options or Options()
        self.shelf = shelf or FontShelf(self.options.fonts, self.options.font_dirs, self.options.use_installed)

    def check(self, path: Path) -> Report:
        try:
            return _Check(self, Path(path)).run()
        except FontError:  # a damaged font, found while it was being used
            return _Check(self, Path(path), lazy=False).run()


class _Check:
    """The work on one file."""

    def __init__(self, checker: Checker, path: Path, lazy: bool = True) -> None:
        self.lazy = lazy
        self.options, self.shelf, self.path = checker.options, checker.shelf, path
        self.report = Report(str(path))
        self.made_by: str | None = None
        self.references: dict[str, _Reference | None] = {}
        self.unknown: dict[tuple[str, str, str], list[_Line]] = defaultdict(list)  # reason, font, script
        self.actual: list[str] = [""]
        self.boxes: set[int] = set()  # runs with nothing but missing letters, by id

    def run(self) -> Report:
        report, expect = self.report, self.options.expect
        careful: list[DrawnRun] = []
        missing: list[tuple[int, PdfFont, str]] = []
        written: list[str] = []  # all text, in the order it was drawn
        with open_pdf(self.path) as pdf:
            report.producer = str(pdf.docinfo.get("/Producer", "")) or None
            self.made_by = fixes.library(report.producer, str(pdf.docinfo.get("/Creator", "")))
            reader = Reader(pdf, self.lazy)
            self.actual = reader.actual
            torn = _Torn(str(len(pdf.pages)))
            for number in range(1, len(pdf.pages) + 1):
                if expect is None and (simple := reader.skim(number, _is_plain)) is not None:
                    report.checked_runs += simple
                    continue
                for run in reader.page(number):
                    if not run.visible:
                        continue
                    if expect is not None:
                        written.append(run.text)
                    if run.font.raw_name.startswith(FPDF_TAG):
                        torn.add(run)
                    if lost := _missing(run, self.made_by, self.shelf):
                        missing.append((number, run.font, lost))
                        if _last_resort(run.font.name):
                            continue
                        if all(g.gid == 0 or _blank(g.text) for g in run.glyphs):
                            self.boxes.add(id(run))
                    if _needs_care(run) or (careful and careful[-1].font is run.font and _blank(run.text)):
                        careful.append(run)  # a space drawn on its own still ends a word
                    elif not _blank(run.text):
                        report.checked_runs += 1
            self.made_by = self.made_by or fixes.library(None, None, [f.raw_name for f in reader.fonts.values()])
            pictures = reader.images
        report.producer = report.producer or self.made_by
        self._missing(missing)
        self._torn(torn)
        self._fontless(reader)
        by_script: dict[str, list[_Line]] = defaultdict(list)
        for line in lines(careful):
            if not any(_ink(x) or not _blank(x.glyph.text or UNKNOWN) for x in line.letters):
                continue  # only spaces
            by_script[self._script(line)].append(line)
        judged = {script: self._judge(script, found) for script, found in by_script.items()}
        settled: set[str] = set()
        self._numbers([(script, j) for script, found in judged.items() if is_rtl(script) for j in found], expect)
        if expect is not None:
            settled = self._expected(expect, "".join(written), judged, bool(pictures) or self._has("type3"))
        for script, found in judged.items():
            self._decide(script, found, script in settled)
        self._hand_joined(by_script.get("Arab", []))
        self._explain_unknown()
        if not report.checked_runs and not report.unchecked_runs and not report.findings:
            report.findings.append(Finding(
                "SP007", "info", None, "", "", "This file has no text in it, only pictures or shapes." if pictures
                else "This file has no text in it.", fixes.no_text(self.made_by), {"pictures": pictures}))
        report.findings.sort(key=lambda f: (f.page or 0, f.code))
        return report.settle()

    def _add(self, code: str, level: Level, line: _Line | None, text: str, script: str, message: str, fix: str,
             reference: _Reference | None = None, **evidence: Any) -> None:
        if line is not None:
            evidence = {"font": line.font, **evidence}
        if reference is not None:
            evidence["reference_font"] = str(reference.font.path or "the font inside the file")
        self.report.findings.append(Finding(
            code, level, line.page if line else None, unicodedata.normalize("NFC", text), script_name(script) if script else "", message, fix, evidence))

    def _said(self, line: _Line) -> str:
        """The text of a line in typing order, as well as the file tells."""
        parts: list[str] = []
        before: DrawnGlyph | None = None  # the last one that takes room
        last: DrawnGlyph | None = None
        for x in line.letters:
            g = x.glyph
            if g.advance:
                if before is not None and max(_hole(before, g, line.angle), _hole(g, before, line.angle)) > TEAR * line.size:
                    parts.append(" ")
                before = g
            # Some programs give each part of a letter or group the text of the whole.
            again = last is not None and last.text == g.text and (len(g.text or "") > 1 or not g.advance or not last.advance)
            if g.actual:
                if last is None or g.actual != last.actual:
                    parts.append(self.actual[g.actual])
            elif g.text and not again:
                parts.append(g.text)
            last = g
        drawn = "".join(parts)
        solid = [x.glyph for x in line.letters if x.glyph.advance and not _blank(x.glyph.text)]
        from_left = len(solid) > 1 and _hole(solid[0], solid[-1], line.angle) > -solid[0].advance
        if from_left and is_rtl(main_script(drawn)) and order_of_forms(drawn) != "typed" and not seems_typed(drawn):
            parts = _from_the_right(parts)
        text = "".join(unicodedata.normalize("NFKC", c) if _presentation(c) else c for c in "".join(parts))
        return " ".join(text.split())

    def _has(self, reason: str) -> bool:
        return any(r == reason for r, _, _ in self.unknown)

    # Fonts

    def reference(self, line: _Line) -> _Reference | None:
        """The full font for a line: the embedded one if it kept its tables, else a matching file."""
        font = line.letters[0].run.font
        if font.name in self.references:
            return self.references[font.name]
        programs = [p for p in {id(x.run.font.program): x.run.font.program for x in line.letters}.values() if p]
        found: _Reference | None = None
        for candidate in self._possible(font, programs, line):
            if all(
                x.run.font.program is None or x.glyph.gid is None or not _ink(x)
                or candidate.find(x.run.font.program, x.glyph.gid) is not None
                for x in line.letters
            ):
                found = _as_reference(candidate)
                break
        self.references[font.name] = found
        return found

    def _possible(self, font: PdfFont, programs: list[LoadedFont], line: _Line) -> Iterator[LoadedFont]:
        if not programs:
            return
        # A letter that the file names alone mostly has its plain shape, except in scripts whose letters join.
        simple = {t: x for x in line.letters if (t := x.glyph.text) and len(t) == 1 and _ink(x)
                  and unicodedata.category(t)[0] in "LN" and script_of(t) not in JOINING}
        some = sorted(simple.items(), key=lambda s: not s[0].isascii())[:5]
        if len(some) < 3 and not (some and some[0][0].isascii()):
            some = []  # too few to go by

        def alike(candidate: LoadedFont) -> bool:
            pairs = [(x, candidate.cmap[ord(c)]) for c, x in some if ord(c) in candidate.cmap]
            return not pairs or any(
                same_contours(x.run.font.program.contours(x.glyph.gid), candidate.contours(gid))
                for x, gid in pairs if x.run.font.program and x.glyph.gid is not None)

        names = [font.name, *(n for p in programs for n in (p.ps_name, p.full_name))]
        yield from self.shelf.candidates(names, line.written, alike)
        yield from (p for p in programs if p.has_layout and p.cmap)

    # Judging

    def _script(self, line: _Line) -> str:
        """The script of a line. When the file names its glyphs with private characters, the font may tell."""
        script = _line_script(line)
        if script != "Zyyy" or not any(unicodedata.category(c) == "Co" for c in line.written):
            return script
        reference = self.reference(line)
        return next(iter(reference.scripts)) if reference and len(reference.scripts) == 1 else script

    def _judge(self, script: str, found: list[_Line]) -> list[_Judged]:
        out = []
        for line in found:
            reference = self.reference(line)
            if reference is None and not needs_shaping(script) and all(x.glyph.text for x in line.letters):
                self.report.checked_runs += 1  # accents typed as marks; only the font can tell if they are in place
                continue
            if reference is None and all(id(x.run) in self.boxes for x in line.letters):
                continue  # reported already, and the font would add nothing
            if reference is None:
                font = line.letters[0].run.font
                reason = {"Type3": "type3", "unreadable": "unreadable"}.get(
                    font.kind, "not embedded" if font.program is None else "no font")
                self.unknown[reason, line.font, script].append(line)
                self.report.unchecked_runs += 1
                continue
            for x in line.letters:
                program = x.run.font.program
                if program is not None and x.glyph.gid is not None and _ink(x):
                    x.gid = reference.gid(program, x.glyph.gid)
                    x.char = reference.char(x.gid, x.glyph.text, script)
                    x.also = reference.also(x.gid, x.char, script)
                else:
                    x.char = x.glyph.text if x.glyph.text and len(x.glyph.text) == 1 else None
            out.append(_Judged(line, reference, [
                judge_word(reference.font, [self._place(line, x) for x in word], script) for word in words(line)]))
        return out

    @staticmethod
    def _place(line: _Line, x: _Letter) -> Placed:
        along, across = _turn(x.glyph.x, x.glyph.y, line.angle)
        k = 1000 / line.size
        return Placed(x.gid, x.char, x.glyph.text, along * k, across * k, _ink(x), x.also)

    def _decide(self, script: str, judged: list[_Judged], settled: bool) -> None:
        """Turn the looks of single words into findings, using the rest of the file for doubtful ones."""
        broken = any(look is Look.UNSHAPED for j in judged for look, _ in j.words)
        shaped = any(look in (Look.SHAPED, Look.MARKS) for j in judged for look, _ in j.words)
        wrong = "\n".join(j.line.written for j in judged if any(look in (Look.UNSHAPED, Look.BACKWARDS) for look, _ in j.words))
        causes: tuple[tuple[Look, str, Level, str, str], ...] = (
            (Look.UNSHAPED, "SP001", "error", fixes.not_shaped(script, _mostly_empty(judged)),
             fixes.ACCENTS_FIX if not needs_shaping(script) else
             fixes.MIXED_SCRIPTS if self.made_by == "ReportLab" and _moved(judged) else
             fixes.shaping_fix(self.made_by, wrong)),
            (Look.BACKWARDS, "SP003", "error", fixes.backwards(script), fixes.direction_fix(self.made_by, text=wrong)),
            (Look.MARKS, "SP006", "warning", fixes.marks_astray(script), fixes.marks_fix(self.made_by, script)))
        for j in judged:
            looks = {look for look, _ in j.words}
            for look, code, level, message, fix in causes:
                if look not in looks or (look is Look.MARKS and broken):  # the same cause, already reported
                    continue
                found = [e for seen, e in j.words if seen is look]
                self._add(code, level, j.line, " ".join(e["text"] for e in found), script, message, fix, j.reference,
                          drawn=[g for e in found for g in e["drawn"]], shaped=[g for e in found for g in e["shaped"]])
            if apart := _pushed_apart(j):
                self._add(
                    "SP006", "error", j.line, self._said(j.line), script, fixes.letters_apart(script),
                    fixes.width_fix(self.made_by), j.reference,
                    widths=[{"glyph": x.gid, "in_file": x.glyph.width, "in_font": round(j.reference.font.room(x.gid or 0))}
                            for x in apart])
            lacking = not needs_shaping(script) and any(
                x.glyph.gid == 0 or x.run.font.stands_for_nothing(x.glyph.code) for x in j.line.letters)  # reported already
            if Look.UNSURE in looks and not lacking and not looks & {Look.UNSHAPED, Look.BACKWARDS} and not shaped and not settled:
                self.unknown["unsure", j.line.font, script].append(j.line)
                self.report.unchecked_runs += 1
            else:
                self.report.checked_runs += 1

    # Findings that don't come from judging words

    def _numbers(self, judged: list[tuple[str, _Judged]], expect: str | None) -> None:
        """Numbers and Latin words that were turned around together with the right-to-left line they are in."""
        wanted = {island for _, island in order.islands(expect or "")}
        turned: list[tuple[str, _Judged, list[str]]] = []
        doubtful: list[tuple[str, _Judged]] = []
        trusted = proven = False
        for script, j in judged:
            back, unclear = [], False
            for island, letters in _islands(j.line):
                if not order.has_direction(island):
                    continue
                way: str | None = None
                if (island in wanted) != (island[::-1] in wanted):
                    way = "right" if island in wanted else "turned"
                    proven = proven or way == "turned"
                elif self.made_by not in fixes.ALWAYS_SHAPE:  # those set numbers right by themselves
                    way = order.direction(island)
                    proven = proven or (way == "turned" and order.is_proof(island))
                run = letters[0].run
                inside = len(run.glyphs) > len(letters) or any(x.run is not run for x in letters)
                if way == "turned":
                    back.append(island)
                elif inside:
                    trusted, unclear = trusted or way == "right", unclear or way is None
            if back:
                turned.append((script, j, back))
            elif unclear and not {look for look, _ in j.words} & {Look.UNSHAPED, Look.BACKWARDS}:
                doubtful.append((script, j))
        sure = proven or (self.made_by == "ReportLab" and not trusted)
        for script, j, back in turned:
            first, meant = turned[0][2][0], [i[::-1] for i in back]
            self._add("SP003", "error" if sure else "warning", j.line, " ".join(meant), script,
                      fixes.numbers_turned(script, first, first[::-1], sure),
                      fixes.numbers_fix(self.made_by), j.reference, meant=meant)
        if self.made_by == "ReportLab" and doubtful and not turned and not trusted and not _joined_by_hand(j.line for _, j in judged):
            for script, j in doubtful:  # its shapeStr turns whole lines around
                self.unknown["numbers", j.line.font, script].append(j.line)
                self.report.unchecked_runs += 1

    def _missing(self, missing: list[tuple[int, PdfFont, str]]) -> None:
        together: dict[tuple[int, str], str] = {}
        for page, font, text in missing:
            together[page, font.name] = together.get((page, font.name), "") + text
        for (page, font_name), text in together.items():
            self.report.findings.append(missing_letters(page, font_name, text))

    def _fontless(self, reader: Reader) -> None:
        for page, asked in reader.fontless:
            if asked:
                self.report.unchecked_runs += 1
                self.report.findings.append(Finding(
                    "SP007", "info", page, "", "", f"Text on this page asks for a font named {asked}, which is not in the file or can't be read. "
                    "Some viewers leave the text out and others pick a font.", fixes.NO_FONT, {"reason": "no such font"}))
            else:
                self.report.findings.append(Finding(
                    "SP002", "error", page, "", "", "There is text on this page that has no font, so viewers don't show it.",
                    fixes.NO_FONT, {"font": None}))

    def _torn(self, torn: _Torn) -> None:
        """Words that fpdf2 tore apart. It leaves out what the font lacks, but still counts its width."""
        if self.made_by != "fpdf2":
            return
        together: dict[tuple[int, str], list[str]] = defaultdict(list)
        for line, at in torn.found():
            text = line.written.strip(UNKNOWN)
            script = main_script(text)
            if needs_shaping(script):
                reference = None if is_rtl(script) else self.reference(line)
                if reference is None or not _wider_than_shaped(reference, line, at, script):
                    continue
            words = together[line.page, line.font]
            if text not in words:
                words.append(text)
        for (page, font), words in together.items():
            text = " ".join(words)
            self.report.findings.append(Finding(
                "SP002", "error", page, text, script_name(main_script(text)), fixes.torn(font), fixes.torn_fix(), {"font": font}))

    def _hand_joined(self, found: list[_Line]) -> None:
        """Arabic stored as the old characters that stand for joined shapes."""
        if self.made_by in fixes.NAMES_GLYPHS:
            return
        if not _joined_by_hand(found):
            return
        for line in found:
            self._add(
                "SP004", "warning", line, self._said(line), "Arab",
                "This Arabic text is stored as ready-joined letter shapes, not as letters, so searching, copying "
                "and screen readers will not find the words in it.", fixes.hand_joined_fix(self.made_by),
                characters=[f"U+{ord(c):04X}" for c in dict.fromkeys(line.written) if _presentation(c)])

    def _explain_unknown(self) -> None:
        for (reason, font, script), found in self.unknown.items():
            line, name = found[0], script_name(script)
            if reason == "no font" and looks_unshaped([w for x in found for w in _rough_words(x)], script):
                self._add(
                    "SP001", "warning", line, self._said(line), script,
                    f"This {name} text looks as if it was drawn without text shaping, but proving it needs the "
                    f"font {font}, which is not on this computer.",
                    fixes.shaping_fix(self.made_by) + "\n\n" + fixes.font_fix(font), lines=len(found))
                continue
            the_font = f"The font {font}" if font else "A font in this file"
            message, fix = {
                "type3": (f"{the_font} is stored as drawings (Type 3), which can't be compared with a font.",
                          fixes.type3_fix(self.made_by)),
                "not embedded": (f"{the_font} is not inside the file, so what a reader sees depends on their computer.",
                                 "Embed the font in the PDF."),
                "unreadable": (f"{the_font} is damaged or of an unusual kind, so its letters can't be compared.",
                               "Make the PDF again with a TrueType or OpenType font."),
                "no font": (f"The {name} text can't be checked without the full font {font}, which is not on this computer.",
                            fixes.font_fix(font)),
                "unsure": (f"There is too little {name} text here to tell a correct drawing from a broken one.",
                           "Give the text that should be there: scriptproof check FILE --expect \"...\""),
                "numbers": (f"There are numbers or Latin words in this {name} text. ReportLab's shapeStr turns those around, "
                            "and nothing in the file shows whether that happened.",
                            "Give the text that should be there: scriptproof check FILE --expect \"...\""),
            }[reason]
            self._add("SP007", "info", line, self._said(line), script, message, fix, reason=reason, lines=len(found))

    # --expect

    def _expected(self, expect: str, written: str, judged: dict[str, list[_Judged]], hidden: bool) -> set[str]:
        """Report expected words that aren't drawn. Returns the scripts whose words were all found."""
        plain = _letters_only(written)
        already = "".join(f.text for f in self.report.findings if f.code == "SP002")
        turned = " ".join(meant for f in self.report.findings if f.code == "SP003" for meant in f.evidence.get("meant", ()))
        lost: dict[str, list[str]] = defaultdict(list)
        good: set[str] = set()
        once: dict[str, list[_Place]] = {}
        slipped: list[tuple[_Judged, str]] = []
        blind = {script for _, _, script in self.unknown}
        every = [j for found in judged.values() for j in found]
        for word, script, near in _in_context(expect):
            if word in turned:
                continue  # already reported
            if not any(needs_shaping(script_of(c)) for c in word):  # a number, or a word in a simple script
                if _letters_only(word) not in plain and word not in already and not any(
                        _drawn_in(j, word, script, near) for j in every):
                    lost["Zyyy" if word.isdigit() else script].append(word)
            elif blind & {script, "Zyyy"} and not judged.get(script):
                continue  # already reported as something that can't be checked
            elif places := [p for j in (*judged.get(script, []), *judged.get("Zyyy", [])) for p in _drawn_in(j, word, script, near)]:
                good.add(script)
                if script == "Arab" and not any(p.level for p in places):
                    slipped.append((places[0].judged, word))
                if is_rtl(script):
                    once[word] = [*once.get(word, []), *places]
            else:
                lost[script].append(word)
        for sign in dict.fromkeys(c for c in expect if unicodedata.category(c) in ("Sc", "So", "Sm")):
            if sign not in written + already and not any(_has_glyph(j, sign) for j in every):
                lost["Zyyy"].append(sign)
        self._word_order(expect, once, every)
        if slipped and not any(f.code == "SP006" for f in self.report.findings):
            j = slipped[0][0]
            self._add("SP006", "warning", j.line, " ".join(dict.fromkeys(w for _, w in slipped)), "Arab",
                      fixes.marks_astray("Arab"), fixes.marks_fix(self.made_by, "Arab"), j.reference)
        known_bad = {t for found in judged.values() for j in found for look, e in j.words
                     if look in (Look.UNSHAPED, Look.BACKWARDS) for t in [unicodedata.normalize("NFC", str(e["text"]))]}
        for script, missing in lost.items():
            fresh = [w for w in missing if not any(unicodedata.normalize("NFC", w) in t for t in known_bad)]
            if fresh:
                self._add(
                    "SP005", "warning" if hidden else "error", None, " ".join(fresh), script,
                    "This text was expected, but the file draws something else or leaves it out"
                    + (", unless it is inside a picture." if hidden else "."),
                    fixes.expect_fix(self.made_by, script_name(script), " ".join(fresh), any(
                        look is Look.SHAPED for j in every for look, _ in j.words)))
        return good - set(lost)

    def _word_order(self, expect: str, places: dict[str, list[_Place]], every: list[_Judged]) -> None:
        """Words that are right one by one but run from left to right."""
        turned: dict[int, tuple[_Judged, str, list[str]]] = {}
        numbers: dict[str, list[_Place]] = defaultdict(list)
        for j in every:
            for island, letters in _islands(j.line):
                x, y = _turn(letters[0].glyph.x, letters[0].glyph.y, j.line.angle)
                numbers[island].append(_Place(j, j.line.page, j.line.size, x, y))
        for line in expect.splitlines():
            before: tuple[str, str] | None = None  # the last word, unless a left-to-right one came after it
            for word, script in _stretches(line):
                here = places if is_rtl(script) else numbers
                if script == "Latn":
                    before = None
                elif before is not None and script in (before[1], "Zyyy"):
                    one, two = places.get(before[0], []), here.get(word, [])
                    # A word that is there twice could be either one.
                    if (len(one) == len(two) == 1 and one[0].page == two[0].page
                            and abs(one[0].across - two[0].across) < 0.2 * one[0].size and one[0].along < two[0].along):
                        turned.setdefault(id(one[0].judged), (one[0].judged, before[1], []))[2].append(f"{before[0]} {word}")
                if script != "Latn" and script != "Zyyy":
                    before = word, script
        for judged, script, pairs in turned.values():
            self._add("SP003", "error", judged.line, pairs[0], script, fixes.words_turned(script),
                      fixes.word_order_fix(self.made_by), judged.reference, pairs=pairs)


def pieces(text: str) -> Iterator[tuple[str, str]]:
    """The words of a text, cut where the script changes, without punctuation."""
    for word in unicodedata.normalize("NFC", text).split():
        for run in split_runs(word):
            part = ""
            for c in (*run.text, " "):
                if unicodedata.category(c)[0] in "LMN" or unicodedata.category(c) == "Cf":
                    part += c
                elif part:
                    yield part, run.script
                    part = ""


def _stretches(line: str) -> Iterator[tuple[str, str]]:
    """The right-to-left words of a line with their script, and what is between them: numbers as "Zyyy", the rest as "Latn"."""
    line = unicodedata.normalize("NFC", line)
    at = 0
    for start, island in (*order.islands(line), (len(line), "")):
        yield from ((w, s if is_rtl(s) else "Latn") for w, s in pieces(line[at:start]))
        if island:
            yield island, "Latn" if any(c.isalpha() for c in island) else "Zyyy"
        at = start + len(island)


def _in_context(text: str) -> Iterator[tuple[str, str, tuple[str, int]]]:
    """The same words, each with the run of text it is in and its place there."""
    for line in unicodedata.normalize("NFC", text).splitlines():
        for run in split_runs(line):
            start = 0
            for i, c in enumerate((*run.text, " ")):
                if unicodedata.category(c)[0] in "LMN" or unicodedata.category(c) == "Cf":
                    continue
                if i > start:
                    yield run.text[start:i], run.script, (run.text, start)
                start = i + 1


def _has_glyph(j: _Judged, char: str) -> bool:
    font = j.reference.font
    key = font.outline_key(font.cmap.get(ord(char), 0))
    return ord(char) in font.cmap and any(x.gid is not None and font.outline_key(x.gid) == key for x in j.line.letters)


def _letters_only(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c)[0] in "LMN")


@dataclass(frozen=True)
class _Place:
    """Where a word starts, in points."""

    judged: _Judged
    page: int
    size: float
    along: float
    across: float
    level: bool = True  # False when some of its letters are higher or lower than the font puts them


def _drawn_in(j: _Judged, word: str, script: str, near: tuple[str, int]) -> list[_Place]:
    """Where the shaped word is on this line: its letters side by side, with all their marks.

    `near` is the text around it, which can move or change its letters, and the place of the word in it.
    """
    font = j.reference.font
    loose = {key for g in font.mark_glyphs if (key := font.outline_key(g))}
    k = 1000 / j.line.size
    across = _turn(j.line.letters[0].glyph.x, j.line.letters[0].glyph.y, j.line.angle)[1]
    spots: list[Spot] = []
    for letter in j.line.letters:
        if letter.gid is not None and (key := font.outline_key(letter.gid)):
            x, y = _turn(letter.glyph.x, letter.glyph.y, j.line.angle)
            spots.append((x * k, y * k, key))
    drawn = sorted((x, key) for x, _, key in spots)
    letters = [d for d in drawn if d[1] not in loose]
    starts: set[float] = set()
    level = slanted = False
    direction, (around, first) = "ltr" if word.isdigit() else None, near
    ways = [shape(font, word, script, direction, features) for features in (None, OPTIONAL_OFF)]
    if around != word:
        ways += [[g for g in shape(font, around, script, direction, features) if first <= g.cluster < first + len(word)]
                 for features in (None, OPTIONAL_OFF)]
    for glyphs in ways:
        pen, want, exact = 0.0, [], []
        for g in glyphs:
            if key := font.outline_key(g.gid):
                want.append((pen + g.dx, key))
                exact.append((pen + g.dx, g.dy, key))
            pen += g.advance
        want.sort()
        here = _same_layout(exact, spots)
        level = level or bool(here)
        slanted = slanted or bool(_same_layout([(x, 0, key) for x, _, key in exact], [(x, 0, key) for x, _, key in spots]))
        starts.update(at / k for at in here)
        solid = [key for _, key in want if key not in loose]
        marks = Counter(key for _, key in want if key in loose)
        for i in range(len(letters) - len(solid) + 1 if solid else 0):
            window = letters[i : i + len(solid)]
            if [key for _, key in window] == solid:
                beside = Counter(key for x, key in drawn if key in loose and window[0][0] - 500 < x < window[-1][0] + 1500)
                if not marks - beside:
                    starts.add(window[0][0] / k)
    if not starts:  # the same look can come from other glyphs
        wanted = unicodedata.normalize("NFC", word)
        for found, (look, e) in zip(words(j.line), j.words, strict=True):
            placed = [_Check._place(j.line, x) for x in found]
            if ((look in (Look.SAME, Look.MARKS) and wanted in unicodedata.normalize("NFC", str(e.get("text", ""))))
                    or drawn_like(font, placed, word, script, direction)):
                starts.add(min(p.x for p in placed) / k)
    apart: list[float] = []
    for x in sorted(starts):  # both ways of looking can find the same word, a hair apart
        if not apart or x - apart[-1] > 0.1 * j.line.size:
            apart.append(x)
    return [_Place(j, j.line.page, j.line.size, x, across, level or not slanted) for x in apart]


Spot = tuple[float, float, str]  # x and y in thousandths of an em, and the outline


def _same_layout(want: list[Spot], drawn: list[Spot]) -> list[float]:
    """Where every wanted glyph is at the wanted distance from the first, whatever is drawn between them.

    In Nastaliq the end of one word hangs over the start of the next, so letters aren't side by side.
    """
    places: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for x, y, key in drawn:
        places[key].append((x, y))
    if not want or Counter(key for _, _, key in want) - Counter(key for _, _, key in drawn):
        return []
    x0, y0, first = want[0]
    left = min(x for x, _, _ in want) - x0
    return [
        x + left for x, y in places[first]
        if all(any(abs(a - x - (wx - x0)) <= SAME_SPOT and abs(b - y - (wy - y0)) <= SAME_SPOT for a, b in places[key])
               for wx, wy, key in want)]


def _pushed_apart(j: _Judged) -> list[_Letter]:
    """Letters followed by a gap because the file gives them more room than their font does."""
    out = []
    for a, b in pairwise(j.line.letters):
        if a.run is not b.run or a.gid is None or a.glyph.width is None or not _ink(a) or not _ink(b):
            continue
        room = j.reference.font.room(a.gid)
        step = (_turn(b.glyph.x, b.glyph.y, j.line.angle)[0] - _turn(a.glyph.x, a.glyph.y, j.line.angle)[0]) * 1000 / j.line.size
        if a.glyph.width - room > WRONG_WIDTH and step - room > WRONG_WIDTH:
            out.append(a)
    return out


def _rough_words(line: _Line) -> Iterator[list[tuple[str | None, str | None, float]]]:
    for word in words(line):
        yield [(
            x.glyph.text,
            x.run.font.program.outline_key(x.glyph.gid) if x.run.font.program and x.glyph.gid is not None else None,
            _turn(x.glyph.x, x.glyph.y, line.angle)[0],
        ) for x in word]


def _line_script(line: _Line) -> str:
    script = main_script(line.written)
    if script == "Zyyy" or not needs_shaping(script):
        return next((s for x in line.letters for s in [script_of(c) for c in x.glyph.text or ""] if needs_shaping(s)), script)
    return script


def _needs_care(run: DrawnRun) -> bool:
    """False for text that looks the same with and without shaping, which is most text."""
    cache = run.font.__dict__.setdefault("_care", {})
    for g in run.glyphs:
        if g.code not in cache:
            cache[g.code] = _delicate(g.text)
        if cache[g.code]:
            return True
    return False


def _delicate(text: str | None) -> bool:
    return text is None or any(
        needs_shaping(script_of(c)) or unicodedata.category(c) == "Co" or _shared_mark(c) for c in text)


def _is_plain(font: PdfFont, data: bytes) -> bool | None:
    """Whether a string in a PDF is there with all its letters and looks the same with and without shaping.

    None when it holds nothing but spaces.
    """
    strings: dict[bytes, bool | None] = font.__dict__.setdefault("_plain", {})
    if data in strings:
        return strings[data]
    codes: dict[int, bool | None] = font.__dict__.setdefault("_plain_codes", {})
    if _last_resort(font.name):
        return False
    found = set()
    for code, _, cid in set(font.decode(data)):
        if code not in codes:
            text = font.text(code, cid)
            there = font.gid(cid) != 0 or not _visible(text or UNKNOWN)
            codes[code] = None if _blank(text) else there and not _delicate(text) and not font.stands_for_nothing(code)
        found.add(codes[code])
    answer = False if False in found else True if found - {None} else None
    if len(data) <= 8:  # programs that place every letter by itself write the same few strings
        strings[data] = answer
    return answer


def _shared_mark(ch: str) -> bool:
    """A vowel mark that several scripts use, such as Arabic fatha. It may be drawn by a command of its own."""
    return unicodedata.category(ch) == "Mn" and script_of(ch) == "Zinh" and not "\ufe00" <= ch <= "\ufe0f"


def _mostly_empty(judged: list[_Judged]) -> bool:
    """Noto Nastaliq Urdu has no drawing for a letter until shaping picks one of its forms."""
    letters = [_ink(x) for j in judged for x in j.line.letters if x.glyph.text and unicodedata.category(x.glyph.text[0]) == "Lo"]
    return sum(letters) * 2 < len(letters)


def _moved(judged: list[_Judged]) -> bool:
    """Whether some glyphs stand higher or lower than the line, which ReportLab does only after shapeStr."""
    for j in judged:
        heights = [_turn(x.glyph.x, x.glyph.y, j.line.angle)[1] for x in j.line.letters]
        if max(heights) - min(heights) > 0.01 * j.line.size:
            return True
    return False


def _last_resort(font_name: str) -> bool:
    return "lastresort" in font_name.lower().replace(" ", "")


def missing_letters(page: int | None, font_name: str, text: str, lost: str = "", **evidence: Any) -> Finding:
    """`lost`: the missing characters, when `text` has others as well."""
    known = (lost or text).strip(UNKNOWN)
    script = script_name(main_script(known)) if known else "Unknown"
    what = f"these {script} characters" if fixes.is_named(script) else "these characters" if known else f"{len(text)} of the characters"
    message = f"The font {font_name} has no glyph for {what}, so boxes or nothing appear where they should be."
    if _last_resort(font_name):
        font_name = fixes.LAST_RESORT
        message = f"None of the chosen fonts has {what}, so boxes were drawn in their place."
    return Finding(
        "SP002", "error", page, text, script, message,
        fixes.missing_glyph_fix(script, font_name),
        {"font": font_name, "characters": [f"U+{ord(c):04X}" for c in dict.fromkeys(known)], **evidence})


def _missing(run: DrawnRun, made_by: str | None, shelf: FontShelf) -> str:
    """Characters drawn with glyph 0, the "no such letter" glyph."""
    font, program = run.font, run.font.program
    if _last_resort(font.name):  # matplotlib's stand-in for missing letters
        texts = [g.text or UNKNOWN for g in run.glyphs if not _blank(g.text)]
        return "".join(t for i, t in enumerate(texts) if len(t) == 1 or t != texts[i - 1] or i == 0)
    if program is None:
        return ""
    if made_by == "ReportLab":  # writes U+0000, drawn as nothing, for every letter the font lacks
        lost = sum(font.stands_for_nothing(g.code) and not (g.gid and program.outline_key(g.gid)) for g in run.glyphs)
        if lost:
            return UNKNOWN * lost
    if not any(g.gid == 0 for g in run.glyphs) or _letter_first(run, shelf):
        return ""
    if program.starts_with_box and (boxes := sum(g.gid == 0 and not g.text for g in run.glyphs)):
        return UNKNOWN * boxes
    return "".join(g.text for g in run.glyphs if g.gid == 0 and g.text and _visible(g.text))


def _letter_first(run: DrawnRun, shelf: FontShelf) -> bool:
    """Whether glyph 0, kept for missing letters, is a letter in this font.

    The mark for a missing letter is nothing at all, or a box, or a drawing that the full font has too.
    """
    font, program = run.font, run.font.program
    if program is None or program.outline_key(0) is None or program.starts_with_box:
        return False
    texts: set[str] = font.__dict__.setdefault("_texts_of_0", set())
    texts.update(g.text for g in run.glyphs if g.gid == 0 and g.text)
    if len(texts) > 1:
        return False
    if "_letter_first" not in font.__dict__:
        named = shelf.candidates([font.name, program.ps_name, program.full_name])
        font.__dict__["_letter_first"] = not any(same_contours(f.contours(0), program.contours(0)) for f in named)
    return bool(font.__dict__["_letter_first"])


def _visible(text: str) -> bool:
    return not _blank(text) and text != UNKNOWN and all(unicodedata.category(c) not in ("Cf", "Cc", "Cn", "Co") for c in text)


def check_pdf(path: str | Path, options: Options | None = None) -> Report:
    """Check one PDF."""
    return Checker(options).check(Path(path))

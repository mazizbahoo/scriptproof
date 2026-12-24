"""Read the glyphs a PDF really draws: which font, which glyph, where on the page."""

from __future__ import annotations

import io
import math
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pikepdf
from pdfminer.cmapdb import CMap, CMapDB, CMapParser, FileCMap, FileUnicodeMap
from pdfminer.encodingdb import EncodingDB
from pdfminer.latin_enc import ENCODING
from pdfminer.psparser import LIT

from . import type1
from .fontfile import FontError, LoadedFont

Matrix = tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1, 0, 0, 1, 0, 0)
_TAG = re.compile(r"^[A-Z]{6}\+")
# Operators that matter for text. The rest are dropped by the parser, which saves most of the time.
LETTER_FORM = re.compile(r"^/F\d+-(.+)-([^-]+)$")  # /F1-DejaVuSans-uni0939
# What Acrobat and Tesseract call the font of the words they lay, unseen, over a scanned page.
SEARCH_LAYER = re.compile(r"HiddenHorzOCR|GlyphLessFont", re.IGNORECASE)
# Code to glyph name, for each encoding a PDF can name.
BASE_NAMES: dict[str, dict[int, str]] = {
    encoding: {row[i]: str(row[0]) for row in ENCODING if row[i]}
    for i, encoding in enumerate(("StandardEncoding", "MacRomanEncoding", "WinAnsiEncoding"), 1)}
SKIMMED = "q Q BT Tf Tr Tj TJ ' \" Do gs"
FPDF_TAG = "MPDFAA+"  # fpdf2 leaves the fields for the producer empty but always uses this tag
_NONSENSE = (ValueError, TypeError, IndexError, AttributeError, KeyError, ArithmeticError, pikepdf.PdfError)
DEEPEST = 60  # drawings inside each other; real files have a few
OPERATORS = "q Q cm BT ET Tf Tm Td TD T* TL Tc Tw Tz Ts Tr Tj TJ ' \" Do gs BDC BMC EMC"


class UnreadablePdf(Exception):
    """The file is damaged, encrypted or not a PDF. The message is ready to show."""

    def __init__(self, message: str, reason: str = "damaged") -> None:
        super().__init__(message)
        self.reason = reason


def to_matrix(values: Any) -> Matrix:
    a, b, c, d, e, f = (float(v) for v in values)
    return a, b, c, d, e, f


def multiply(a: Matrix, b: Matrix) -> Matrix:
    return (
        a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3],
        a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
        a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5],
    )


@dataclass
class PdfFont:
    """A font as the page uses it."""

    name: str  # BaseFont without its subset tag
    kind: str  # "TrueType", "CFF", "Type1", "Type3", "unreadable", or "none" when the font is not in the file
    program: LoadedFont | None = None
    raw_name: str = ""
    _gids: dict[int, int] = field(default_factory=dict)
    _widths: dict[int, float] = field(default_factory=dict)
    _default_width: float = 0
    _to_unicode: dict[int, str] = field(default_factory=dict)
    _names: dict[int, str] = field(default_factory=dict)
    _cmap: Any = None  # for fonts whose codes are longer than one byte
    _identity: bool = False
    _collection: Any = None
    _cid_to_gid: bytes | None = None
    _cid_names: dict[int, int] | None = None
    _unsure: bool = False  # the font's own table of codes is one that can't be read here
    unit: float = 0.001  # glyph space to text space
    _known: dict[int, tuple[int | None, str | None, float]] = field(default_factory=dict)

    def glyph(self, code: int, cid: int) -> tuple[int | None, str | None, float]:
        """Glyph number, text and width of a code."""
        if code not in self._known:
            self._known[code] = self.gid(cid), self.text(code, cid), self.width(cid)
        return self._known[code]

    def decode(self, data: bytes) -> list[tuple[int, int, int]]:
        """Character codes with their length and CID."""
        if self._identity:
            return [(c := (data[i] << 8) | data[i + 1], 2, c) for i in range(0, len(data) - 1, 2)]
        if self._cmap is None:
            return [(c, 1, c) for c in data]
        out, node, code, size = [], self._cmap.code2cid, 0, 0
        for byte in data:
            code, size = (code << 8) | byte, size + 1
            node = node.get(byte)
            if node is None:
                out.append((code, size, 0))
            elif isinstance(node, dict):
                continue
            else:
                out.append((code, size, node))
            node, code, size = self._cmap.code2cid, 0, 0
        return out

    def gid(self, cid: int) -> int | None:
        if self.program is None:
            return None
        if self._cid_names is not None:
            return self._cid_names.get(cid, 0)
        if self._cid_to_gid is not None:
            pair = self._cid_to_gid[2 * cid : 2 * cid + 2]
            return (pair[0] << 8) | pair[1] if len(pair) == 2 else 0
        if self._cmap is not None or self._identity:
            return cid if cid < self.program.glyph_count else 0
        return self._gids.get(cid, None if self._unsure else 0)

    def width(self, cid: int) -> float:
        return self._widths.get(cid, self._default_width) * self.unit

    def stands_for_nothing(self, code: int) -> bool:
        """True when the file says this code is the character U+0000."""
        return self._to_unicode.get(code) == "\0"

    def text(self, code: int, cid: int) -> str | None:
        if (found := self._to_unicode.get(code)) is not None:
            return found.replace("\0", "") or None
        if self._collection is not None:
            try:
                return str(self._collection.get_unichr(cid))
            except KeyError:
                return None
        return self._names.get(code)


@dataclass(slots=True)
class DrawnGlyph:
    code: int
    gid: int | None
    text: str | None  # what the file says this glyph stands for; often wrong for shaped text
    x: float  # where it is drawn on the page, in points
    y: float
    advance: float  # how far it moves the pen, in points
    actual: int = 0  # number of the ActualText span it is in, or 0
    width: float | None = None  # the width the file gives this glyph, in thousandths of an em


@dataclass
class DrawnRun:
    """The glyphs of one text command."""

    page: int
    font: PdfFont
    size: float  # height of one em on the page, in points
    angle: float  # direction of the line in degrees
    glyphs: list[DrawnGlyph]
    visible: bool = True
    block: int = 0  # number of the text block it is in; one call of a PDF library often makes one block

    @property
    def text(self) -> str:
        return "".join(g.text or "\ufffd" for g in self.glyphs)


def _name(obj: Any) -> str:
    try:
        return str(obj).lstrip("/") if obj is not None else ""
    except UnicodeDecodeError:  # older Chinese programs write font names in their own encoding
        raw = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m[1], 16)]), obj.unparse())
        return raw.decode("gb18030", "replace").lstrip("/")


def _stream(obj: Any) -> bytes | None:
    try:
        return bytes(obj.read_bytes()) if isinstance(obj, pikepdf.Stream) else None
    except pikepdf.PdfError:
        return None


def _parse_to_unicode(data: bytes) -> dict[int, str]:
    found = FileUnicodeMap()
    try:
        CMapParser(found, io.BytesIO(data)).run()
    except Exception:
        return {}
    return dict(found.cid2unichr)


def _program(descriptor: Any, lazy: bool = False) -> tuple[LoadedFont | None, str]:
    if descriptor is None:
        return None, "none"
    try:
        if (data := _stream(descriptor.get("/FontFile2"))) is not None:
            return LoadedFont(data), "TrueType"
        if (data := _stream(descriptor.get("/FontFile3"))) is not None:
            if data[:4] in (b"OTTO", b"\0\1\0\0", b"true"):
                return LoadedFont(data), "CFF"
            return LoadedFont.from_cff(data), "CFF"
        if (data := _stream(descriptor.get("/FontFile"))) is not None:
            return type1.load(data) if lazy else LoadedFont.from_type1(data), "Type1"
    except FontError:
        return None, "unreadable"
    return None, "none"


def _simple_names(font: Any) -> dict[int, str]:
    """Character code to text for a font with one-byte codes, from its Encoding."""
    encoding, base, differences = font.get("/Encoding"), "StandardEncoding", None
    if isinstance(encoding, pikepdf.Name):
        base = _name(encoding)
    elif isinstance(encoding, pikepdf.Dictionary):
        base = _name(encoding.get("/BaseEncoding")) or base
        if (listed := encoding.get("/Differences")) is not None:
            differences = [LIT(_name(x)) if isinstance(x, pikepdf.Name) else int(x) for x in listed]
    try:
        return dict(EncodingDB.get_encoding(base, differences))
    except Exception:
        return {}


def _glyph_names(font: Any) -> dict[int, str]:
    """Only the glyph names listed one by one in the Encoding."""
    encoding, out, code = font.get("/Encoding"), {}, 0
    if isinstance(encoding, pikepdf.Dictionary):
        for x in encoding.get("/Differences") or []:
            if isinstance(x, pikepdf.Name):
                out[code] = _name(x)
                code += 1
            else:
                code = int(x)
    return out


def _base_names(font: Any) -> dict[int, str] | None:
    """The table a font's Encoding starts from, or None when that is the font's own."""
    encoding = font.get("/Encoding")
    base = encoding.get("/BaseEncoding") if isinstance(encoding, pikepdf.Dictionary) else encoding
    return BASE_NAMES.get(_name(base)) if isinstance(base, pikepdf.Name) else None


def _simple_gids(font: Any, program: LoadedFont, texts: dict[int, str]) -> dict[int, int]:
    """Character code to glyph number for a font with one-byte codes."""
    listed, base = _glyph_names(font), _base_names(font)
    if program.names is not None:  # bare CFF: codes lead to names, names to glyphs
        place = {n: i for i, n in enumerate(program.names)}
        own = _cff_encoding(program)
        if base is not None:
            # A name the font lacks can still have a code in the font's own table. Viewers draw that.
            own = {**own, **{c: place[n] for c, n in base.items() if n in place}}
        return {**own, **{c: place[n] for c, n in listed.items() if n in place}}
    named = {**(base or {}), **listed}
    try:
        order = {n: i for i, n in enumerate(program.tt.getGlyphOrder())}
    except Exception:
        order = {}
    try:
        tables = {(t.platformID, t.platEncID): t.cmap for t in program.tt["cmap"].tables}
    except Exception:  # no table of characters: only names are left, or the codes are glyph numbers
        return {c: order.get(named.get(c, ""), c) for c in range(256) if c < program.glyph_count or named.get(c) in order}
    unicode = next((tables[k] for k in ((3, 10), (3, 1), (0, 4), (0, 3)) if k in tables), None)
    symbol, mac = tables.get((3, 0)), tables.get((1, 0))
    rest: dict[int, str] = next(iter(tables.values()), {})
    flags = int((font.get("/FontDescriptor") or {}).get("/Flags", 4))
    by_text = font.get("/Encoding") is not None and not flags & 4
    mac_code = {n: c for c, n in BASE_NAMES["MacRomanEncoding"].items()}
    out = {}
    for code in range(256):
        ways = []
        if symbol is not None:
            ways += [symbol.get(0xF000 + code), symbol.get(code)]
        if mac is not None:
            if by_text and code in named:  # the old table goes by the code the letter had on a Mac
                ways.append(mac.get(mac_code.get(named[code], -1)))
            else:
                ways.append(mac.get(code))
        if unicode is not None and len(texts.get(code, "")) == 1:
            way = unicode.get(ord(texts[code]))
            ways = [way, *ways] if by_text else [*ways, way]
        ways += [named.get(code), rest.get(code)]
        for name in ways:
            if order.get(name):
                out[code] = order[name]
                break
    return out


def _cff_encoding(program: LoadedFont) -> dict[int, int]:
    """The codes a font was made with."""
    place = {n: i for i, n in enumerate(program.names or [])}
    names: Any = program.encoding
    if names is None:
        try:
            names = program.tt["CFF "].cff.topDictIndex[0].Encoding
        except Exception:
            names = "StandardEncoding"
    pairs = BASE_NAMES["StandardEncoding"].items() if isinstance(names, str) else enumerate(names)
    return {c: place[n] for c, n in pairs if n in place and n != ".notdef"}


def _has_expert_codes(program: LoadedFont) -> bool:
    """Whether the font's own table is the one for small capitals and old figures."""
    if program.names is None or program.encoding is not None:
        return False
    try:
        return bool(program.tt["CFF "].cff.topDictIndex[0].Encoding == "ExpertEncoding")
    except Exception:
        return False


class _CodeTable(FileCMap):  # type: ignore[misc]
    """The code table of a font, when the file brings its own."""

    def add_cid2unichr(self, cid: int, code: Any) -> None:  # what the parser calls for every pair
        if isinstance(code, bytes) and code:
            self.add_code2cid(code.decode("latin-1"), cid)


class _CodeTableParser(CMapParser):  # type: ignore[misc]
    def do_keyword(self, pos: int, token: Any) -> None:
        if token is self.KEYWORD_ENDCIDCHAR:  # pdfminer reads these pairs the wrong way round
            objs = [obj for _, obj in self.popall()]
            for code, cid in zip(objs[::2], objs[1::2], strict=False):
                if isinstance(cid, int):
                    self.cmap.add_cid2unichr(cid, code)
            return
        super().do_keyword(pos, token)


def _cid_widths(listed: Any) -> dict[int, float]:
    out: dict[int, float] = {}
    items = list(listed or [])
    i = 0
    while i + 1 < len(items):
        first = int(items[i])
        if isinstance(items[i + 1], pikepdf.Array):
            for j, w in enumerate(items[i + 1]):
                out[first + j] = float(w)
            i += 2
        elif i + 2 < len(items):
            last, w = int(items[i + 1]), float(items[i + 2])
            out.update(dict.fromkeys(range(first, min(last, first + 65535) + 1), w))
            i += 3
        else:
            break
    return out


def load_font(font: Any, lazy: bool = False) -> PdfFont:
    """Everything needed to read text set in one PDF font. With `lazy`, some outlines are read when they are needed."""
    raw = _name(font.get("/BaseFont"))
    subtype = _name(font.get("/Subtype"))
    out = PdfFont(name=_TAG.sub("", raw), kind="none", raw_name=raw)
    if (data := _stream(font.get("/ToUnicode"))) is not None:
        out._to_unicode = _parse_to_unicode(data)
    if subtype == "Type0":
        _load_composite(font, out)
        return out
    first = int(font.get("/FirstChar", 0))
    out._widths = {first + i: float(w) for i, w in enumerate(font.get("/Widths") or [])}
    out._names = _simple_names(font)
    if subtype == "Type3":
        out.kind = "Type3"
        out.name = out.name or _name(font.get("/Name"))
        out.unit = abs(float((font.get("/FontMatrix") or [0.001])[0])) or 0.001
        return out
    descriptor = font.get("/FontDescriptor")
    out.program, out.kind = _program(descriptor, lazy)
    out._default_width = float((descriptor or {}).get("/MissingWidth", 0)) if out._widths else 500
    if out.program is not None:
        texts = {**out._names, **{c: t for c, t in out._to_unicode.items() if len(t) == 1 and c < 256}}
        if font.get("/Encoding") is not None:
            texts = {**texts, **out._names}
        out._gids = _simple_gids(font, out.program, texts)
        out._unsure = _base_names(font) is None and _has_expert_codes(out.program)
    return out


def _load_composite(font: Any, out: PdfFont) -> None:
    descendant = font.get("/DescendantFonts")[0]
    encoding = font.get("/Encoding")
    name = _name(encoding) if isinstance(encoding, pikepdf.Name) else _name(getattr(encoding, "CMapName", None))
    if name.startswith("Identity"):
        out._identity = True
    elif (data := _stream(encoding)) is not None:
        out._cmap = _CodeTable()
        _CodeTableParser(out._cmap, io.BytesIO(data)).run()
        if not out._cmap.code2cid:
            out._cmap, out._identity = None, True
    else:
        try:
            out._cmap = CMapDB.get_cmap(name)
        except CMapDB.CMapNotFound:
            out._identity = True
        if isinstance(out._cmap, CMap) and not out._cmap.code2cid:
            out._cmap, out._identity = None, True
    info = descendant.get("/CIDSystemInfo") or {}
    ordering = str(info.get("/Ordering", ""))
    if not out._to_unicode and ordering in ("GB1", "CNS1", "Japan1", "Korea1"):
        try:
            out._collection = CMapDB.get_unicode_map(f"Adobe-{ordering}")
        except CMapDB.CMapNotFound:
            out._collection = None
    out._widths = _cid_widths(descendant.get("/W"))
    out._default_width = float(descendant.get("/DW", 1000))
    out.program, out.kind = _program(descendant.get("/FontDescriptor"))
    out._cid_to_gid = _stream(descendant.get("/CIDToGIDMap"))
    if out.program is not None and out.kind == "CFF":
        out._cid_names = _cid_names(out.program)


def _cid_names(program: LoadedFont) -> dict[int, int] | None:
    """Number to glyph, for a font whose glyphs are called by number."""
    names = program.names
    if names is None:
        try:
            top = program.tt["CFF "].cff.topDictIndex[0]
            names = list(top.charset) if hasattr(top, "ROS") else []
        except Exception:
            return None
    if not any(n.startswith("cid") for n in names[1:2]):
        return None
    return {int(n[3:]): i for i, n in enumerate(names) if n.startswith("cid")}


@dataclass
class _State:
    ctm: Matrix = IDENTITY
    font: PdfFont | None = None
    asked: str = ""  # name of a font that was chosen but is not in the file
    size: float = 0
    leading: float = 0
    spacing: float = 0
    word: float = 0
    scale: float = 1
    rise: float = 0
    mode: int = 0

    def copy(self) -> _State:
        return _State(self.ctm, self.font, self.asked, self.size, self.leading, self.spacing, self.word, self.scale,
                      self.rise, self.mode)


class Reader:
    """Walks through the pages of one open PDF."""

    def __init__(self, pdf: pikepdf.Pdf, lazy: bool = False) -> None:
        """With `lazy`, using a damaged font can raise FontError later on."""
        self.pdf, self.lazy = pdf, lazy
        self.fonts: dict[tuple[int, int], PdfFont] = {}
        self.actual: list[str] = [""]  # ActualText by number
        self.images = 0
        self.blocks = 0
        self.fontless: dict[tuple[int, str], None] = {}  # page and name, where text has no font to be drawn with
        self.letters: dict[str, PdfFont] = {}  # fonts whose letters are stored as drawings
        self.letter_codes: dict[str, int] = {}

    def font(self, obj: Any) -> PdfFont:
        if obj.is_indirect and obj.objgen in self.fonts:
            return self.fonts[obj.objgen]
        try:
            font = load_font(obj, self.lazy)
        except Exception:  # damaged files hold every kind of nonsense
            raw = _name(obj.get("/BaseFont")) if isinstance(obj, pikepdf.Dictionary) else ""
            font = PdfFont(_TAG.sub("", raw), "unreadable", raw_name=raw)
        if obj.is_indirect:
            self.fonts[obj.objgen] = font
        return font

    def _resources(self, page: Any) -> Any:
        resources = page.obj.get("/Resources")
        parent: Any = page.obj
        while resources is None and (parent := parent.get("/Parent")) is not None:
            resources = parent.get("/Resources")
        return resources

    @staticmethod
    def _commands(source: Any, operators: str, page: int, inside: tuple[Any, ...]) -> Any:
        if len(inside) > DEEPEST:
            raise UnreadablePdf(f"page {page} has more than {DEEPEST} drawings inside each other")
        try:
            return pikepdf.parse_content_stream(source, operators)
        except (pikepdf.PdfError, pikepdf.DependencyError, TypeError, ValueError) as e:
            raise UnreadablePdf(f"page {page} can't be read: {e}") from e

    def skim(self, number: int, plain: Callable[[PdfFont, bytes], bool | None]) -> int | None:
        """How many pieces of text a page has, or None when one of them isn't plain.

        `plain` answers True for plain text, None for spaces and False for text that needs a closer look.

        Without places on the page this takes much less time than `page`.
        """
        page, images = self.pdf.pages[number - 1], self.images
        count = self._skim(page, self._resources(page), None, 0, number, plain, ())
        if count is None:
            self.images = images
        return count

    def _skim(self, source: Any, resources: Any, font: PdfFont | None, mode: int, page: int,
              plain: Callable[[PdfFont, bytes], bool | None], inside: tuple[Any, ...]) -> int | None:
        resources = resources if resources is not None else pikepdf.Dictionary()
        fonts, count, in_block = resources.get("/Font") or {}, 0, 0
        local: dict[str, PdfFont] = {}
        stack: list[tuple[PdfFont | None, int]] = []
        for operands, operator in self._commands(source, SKIMMED, page, inside):
            try:
                op = str(operator)
                if op == "Tj" or op == "TJ" or op == "'" or op == '"':
                    if mode in (3, 7):
                        continue
                    if font is None:
                        return None
                    if SEARCH_LAYER.search(font.name):
                        continue
                    in_block += 1
                    if in_block > 1 and font.raw_name.startswith(FPDF_TAG):
                        return None  # it can tear words apart
                    found = {plain(font, bytes(i)) for i in (operands[0] if op == "TJ" else [operands[-1]]) if isinstance(i, pikepdf.String)}
                    if False in found:
                        return None
                    count += True in found
                elif op == "Tf":
                    name = str(operands[0])
                    if name not in local and name in fonts:
                        local[name] = self.font(fonts[name])
                    font = local.get(name)
                elif op == "BT":
                    in_block = 0
                elif op == "q":
                    stack.append((font, mode))
                elif op == "Q":
                    font, mode = stack.pop() if stack else (font, mode)
                elif op == "Tr":
                    mode = int(operands[0])
                elif op == "gs":
                    chosen = ((resources.get("/ExtGState") or {}).get(str(operands[0])) or {}).get("/Font")
                    font = font if chosen is None else self.font(chosen[0])
                elif op == "Do":
                    form: Any = (resources.get("/XObject") or {}).get(str(operands[0]))
                    kind = form.get("/Subtype") if form is not None else None
                    if kind == "/Image":
                        self.images += 1
                    elif kind == "/Form" and LETTER_FORM.match(str(operands[0])):
                        return None
                    elif kind == "/Form" and form.objgen not in inside:
                        own = form.get("/Resources")
                        below = self._skim(form, own if own is not None else resources, font, mode, page, plain, (*inside, form.objgen))
                        if below is None:
                            return None
                        count += below
            except _NONSENSE:
                continue
        return count

    def page(self, number: int) -> Iterator[DrawnRun]:
        page = self.pdf.pages[number - 1]
        yield from self._walk(page, self._resources(page), _State(), number, ())

    def _walk(self, source: Any, resources: Any, state: _State, page: int, inside: tuple[Any, ...]) -> Iterator[DrawnRun]:
        commands = self._commands(source, OPERATORS, page, inside)
        resources = resources if resources is not None else pikepdf.Dictionary()
        fonts = resources.get("/Font") or {}
        local: dict[str, PdfFont] = {}
        stack: list[_State] = []
        tm = line = IDENTITY
        marks: list[int] = []
        s = state.copy()
        for operands, operator in commands:
            try:
                op = str(operator)
                if op == "TJ" or op == "Tj" or op == "'" or op == '"':
                    if op == '"':
                        s.word, s.spacing = float(operands[0]), float(operands[1])
                    if op in "'\"":
                        tm = line = multiply((1, 0, 0, 1, 0, -s.leading), line)
                    items = operands[0] if op == "TJ" else [operands[-1]]
                    actual = next((m for m in reversed(marks) if m), 0)
                    tm, run = self._show(items, s, tm, page, actual)
                    if run is not None:
                        yield run
                elif op == "Td" or op == "TD":
                    x, y = float(operands[0]), float(operands[1])
                    if op == "TD":
                        s.leading = -y
                    tm = line = multiply((1, 0, 0, 1, x, y), line)
                elif op == "Tm":
                    tm = line = to_matrix(operands)
                elif op == "T*":
                    tm = line = multiply((1, 0, 0, 1, 0, -s.leading), line)
                elif op == "Tf":
                    name, s.size = str(operands[0]), float(operands[1])
                    s.font, s.asked = None, name.lstrip("/")  # stays so if the font can't be read
                    if name not in local and name in fonts:
                        local[name] = self.font(fonts[name])
                    s.font = local.get(name)
                elif op == "BT":
                    tm = line = IDENTITY
                    self.blocks += 1
                elif op == "q":
                    stack.append(s.copy())
                elif op == "Q":
                    s = stack.pop() if stack else s
                elif op == "cm":
                    s.ctm = multiply(to_matrix(operands), s.ctm)
                elif op == "Tc":
                    s.spacing = float(operands[0])
                elif op == "Tw":
                    s.word = float(operands[0])
                elif op == "Tz":
                    s.scale = float(operands[0]) / 100
                elif op == "TL":
                    s.leading = float(operands[0])
                elif op == "Ts":
                    s.rise = float(operands[0])
                elif op == "Tr":
                    s.mode = int(operands[0])
                elif op == "gs":
                    states = resources.get("/ExtGState") or {}
                    chosen = (states.get(str(operands[0])) or {}).get("/Font")
                    if chosen is not None:
                        s.font, s.size = self.font(chosen[0]), float(chosen[1])
                elif op == "BMC":
                    marks.append(0)
                elif op == "BDC":
                    marks.append(self._mark(operands, resources))
                elif op == "EMC":
                    if marks:
                        marks.pop()
                elif op == "Do":
                    form: Any = (resources.get("/XObject") or {}).get(str(operands[0]))
                    kind = form.get("/Subtype") if form is not None else None
                    if kind == "/Image":
                        self.images += 1
                    elif kind == "/Form" and (letter := LETTER_FORM.match(str(operands[0]))):
                        yield self._drawing(letter, s, page)
                    elif kind == "/Form" and form.objgen not in inside:
                        below = s.copy()
                        if (m := form.get("/Matrix")) is not None:
                            below.ctm = multiply(to_matrix(m), below.ctm)
                        own = form.get("/Resources")
                        yield from self._walk(form, own if own is not None else resources, below, page, (*inside, form.objgen))
            except _NONSENSE:
                continue  # a malformed command is ignored, as PDF viewers do

    def _mark(self, operands: Any, resources: Any) -> int:
        properties = operands[1]
        if isinstance(properties, pikepdf.Name):
            properties = (resources.get("/Properties") or {}).get(str(properties)) or {}
        text = properties.get("/ActualText")
        if text is None:
            return 0
        self.actual.append(str(text).lstrip("\ufeff"))
        return len(self.actual) - 1

    def _drawing(self, letter: re.Match[str], s: _State, page: int) -> DrawnRun:
        """A letter that matplotlib before 3.11 stored as a drawing, named after its font and glyph."""
        from fontTools.agl import toUnicode

        name, glyph = letter.groups()
        font = self.letters.setdefault(name, PdfFont(name, "Type3", raw_name=name))
        a, b, c, d, e, f = s.ctm
        size = 1000 * math.hypot(c, d)
        drawn = DrawnGlyph(self.letter_codes.setdefault(glyph, len(self.letter_codes)), None, toUnicode(glyph) or None, e, f, 0.6 * size, 0)
        return DrawnRun(page, font, size, math.degrees(math.atan2(b, a)), [drawn], visible=True)

    def _show(self, items: Any, s: _State, tm: Matrix, page: int, actual: int) -> tuple[Matrix, DrawnRun | None]:
        font = s.font
        if font is None:
            if s.mode not in (3, 7) and any(bytes(i).strip(b"\0 \t\r\n") for i in items if isinstance(i, pikepdf.String)):
                self.fontless[page, s.asked] = None
            return tm, None
        glyphs: list[DrawnGlyph] = []
        whole = multiply(tm, s.ctm)
        a, b, c, d, e, f = whole
        across = math.hypot(a, b)
        at = 0.0  # distance along the line in text space
        for item in items:
            if not isinstance(item, pikepdf.String):
                at -= float(item) / 1000 * s.size * s.scale
                continue
            for code, length, cid in font.decode(bytes(item)):
                gid, text, width = font.glyph(code, cid)
                step = width * s.size + s.spacing + (s.word if length == 1 and code == 32 else 0)
                step *= s.scale
                glyphs.append(DrawnGlyph(
                    code, gid, text, a * at + c * s.rise + e, b * at + d * s.rise + f, step * across, actual, 1000 * width,
                ))
                at += step
        moved = multiply((1, 0, 0, 1, at, 0), tm)
        if not glyphs:
            return moved, None
        run = DrawnRun(page, font, abs(s.size) * math.hypot(c, d), math.degrees(math.atan2(b, a)), glyphs,
                       visible=s.mode not in (3, 7) and not SEARCH_LAYER.search(font.name), block=self.blocks)
        return moved, run


def open_pdf(path: Path) -> pikepdf.Pdf:
    try:
        return pikepdf.open(path)
    except pikepdf.PasswordError as e:
        raise UnreadablePdf("this PDF needs a password, so its text can't be read", "encrypted") from e
    except FileNotFoundError as e:
        raise UnreadablePdf("no such file", "missing") from e
    except (pikepdf.PdfError, OSError) as e:
        if path.is_dir():  # Windows says "permission denied"
            raise UnreadablePdf("this is a folder, not a file", "missing") from e
        raise UnreadablePdf(f"this isn't a PDF that can be read ({str(e).splitlines()[0]})") from e


def read_runs(path: Path) -> Iterator[DrawnRun]:
    """Every piece of text the file draws, page by page, in drawing order."""
    with open_pdf(path) as pdf:
        reader = Reader(pdf)
        for number in range(1, len(pdf.pages) + 1):
            yield from reader.page(number)

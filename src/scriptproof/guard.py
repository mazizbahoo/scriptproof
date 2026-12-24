"""Check text while matplotlib or Pillow draws it.

A finished picture doesn't say what its text was. At the moment of drawing, the exact text, font and
settings are known, so nothing has to be guessed from pixels.
"""

from __future__ import annotations

import builtins
import functools
import importlib.util
import logging
import re
import sys
import types
import unicodedata
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from importlib.machinery import ModuleSpec
from pathlib import Path
from typing import Any

from . import fixes
from .check import missing_letters, pieces
from .compare import FINAL_ONLY, Look, look_without_shaping
from .fontfile import FontError, LoadedFont
from .forms import order_of_forms
from .model import Finding, Report
from .reference import FontShelf
from .scripts import is_rtl, main_script, needs_shaping, script_name

MEMORY = 10_000  # how many reversed texts to remember


class BrokenText(Exception):
    """Raised by `guard()` when text was drawn wrongly. `report` holds the findings."""

    def __init__(self, report: Report) -> None:
        self.report = report
        errors = [f for f in report.findings if f.level == "error"]
        lines = [f"{f.code} {f.text!r}: {f.message} {f.fix}" for f in errors]
        super().__init__("Text was drawn wrongly.\n" + "\n".join(lines))


class _Watch:
    """Collects what is drawn and judges it."""

    def __init__(self, path: str) -> None:
        self.report = Report(path)
        self.shelf = FontShelf(use_installed=False)
        self.seen: set[tuple[Any, ...]] = set()
        self.turned: dict[str, str] = {}  # what get_display returned, and what it was given
        self.libraries: dict[str, str] = {}

    def text(self, library: str, text: str, fonts: Sequence[LoadedFont], shapes: bool, where: str, fix: str = "") -> None:
        """One piece of text on its way to the page. `shapes`: the library shapes and orders it itself."""
        key = (library, text, tuple(id(f) for f in fonts), shapes)
        if key in self.seen or not text.strip():
            return
        self.seen.add(key)
        if not fonts:
            if any(needs_shaping(script) for _, script in pieces(text)):
                self.cannot_check(library, text, "Its font can't be read.", "Use a TrueType or OpenType font file.", where)
            return
        found = self._judge(library, text, fonts, shapes, where, fix)
        self.report.findings += found
        if any(f.level == "info" for f in found):
            self.report.unchecked_runs += 1
        else:
            self.report.checked_runs += 1
        self.report.settle()

    def cannot_check(self, library: str, text: str, why: str, fix: str, where: str) -> None:
        self.report.unchecked_runs += 1
        self.report.findings.append(Finding(
            "SP007", "info", None, text, script_name(main_script(text)), f"This text can't be checked. {why}", fix,
            {"library": self.libraries.get(library, library), "where": where}))
        self.report.settle()

    def _judge(self, library: str, text: str, fonts: Sequence[LoadedFont], shapes: bool, where: str, fix: str) -> list[Finding]:
        evidence = {"library": self.libraries.get(library, library), "where": where}
        found = []
        lost = {c for c in text if _should_show(c) and not any(_has(f, c, shapes) for f in fonts)}
        typed, turned = self._as_typed(text)
        if lost:
            words = [w for w in text.split() if lost & set(w)]
            if any(_presentation(c) for c in lost):  # nobody typed those
                words = [w for w in typed.split() if is_rtl(main_script(w))] or words
            found.append(missing_letters(
                None, _name(fonts[0]), " ".join(words), "".join(c for c in dict.fromkeys(text) if c in lost), **evidence))
        if shapes:
            words = [w for w, script in pieces(typed) if is_rtl(script)]
            script = main_script("".join(words))
            if turned and any(len(w) > 1 for w in words):
                found.append(Finding(
                    "SP003", "error", None, " ".join(words), script_name(script), fixes.backwards(script),
                    fixes.direction_fix(library, True), {**evidence, "font": _name(fonts[0])}))
            elif any(_presentation(c) for c in text):
                found.append(Finding(
                    "SP004", "warning", None, typed, "Arabic",
                    "This Arabic text was joined by hand before it was drawn. The library does that itself.",
                    fixes.hand_joined_fix(None).split(". ")[0] + ".", evidence))
            return found
        wrong: dict[tuple[Look, str], list[str]] = {}
        for word, script in pieces(typed):
            font = next((f for f in fonts if all(_has(f, c, shapes) or not _should_show(c) for c in word)), None)
            if font is None or not needs_shaping(script):
                continue
            if turned and any(_presentation(c) for c in text):
                continue  # joined and turned around by hand, as a library without shaping needs it
            look = look_without_shaping(font, word, script, turned)
            if look is Look.BACKWARDS and script == "Hebr" and not _ends_right(typed):
                look = Look.UNSURE
            if look not in (Look.SAME, Look.SHAPED):
                wrong.setdefault((look, script), []).append(word)
        for (look, script), words in wrong.items():
            code, level, message, repair = {
                Look.UNSHAPED: ("SP001", "error", fixes.not_shaped(script), fixes.shaping_fix(library)),
                Look.BACKWARDS: ("SP003", "error", fixes.backwards(script), fixes.shaping_fix(library)),
                Look.MARKS: ("SP006", "warning", fixes.marks_astray(script), fixes.shaping_fix(library)),
                Look.UNSURE: (
                    "SP007", "info", "This Hebrew text has no letter that shows whether it was reversed before drawing.",
                    fixes.shaping_fix(library)),
            }[look]
            found.append(Finding(
                code, level, None, " ".join(words), script_name(script), message, fix or repair,  # type: ignore[arg-type]
                {**evidence, "font": _name(fonts[0])}))
        return found

    def _as_typed(self, text: str) -> tuple[str, bool]:
        """The text as someone would type it, and whether it was handed over in reverse."""
        plain = unicodedata.normalize("NFKC", text) if any(_presentation(c) for c in text) else text
        for turned, given in self.turned.items():
            if turned in text:
                return unicodedata.normalize("NFKC", text.replace(turned, given)), True
        order = order_of_forms(text)
        if order == "turned" or (order is None and _starts_with_an_ending(plain)):
            return " ".join(w[::-1] if is_rtl(main_script(w)) else w for w in reversed(plain.split())), True
        return plain, False

    def remember(self, given: object, turned: object) -> None:
        both_text = isinstance(given, str) and isinstance(turned, str)
        if both_text and given != turned and len(str(turned).strip()) > 1 and len(self.turned) < MEMORY:
            self.turned[str(turned)] = str(given)


def _presentation(c: str) -> bool:
    return "\ufb50" <= c <= "\ufdff" or "\ufe70" <= c <= "\ufefc"


def _should_show(c: str) -> bool:
    return not c.isspace() and unicodedata.category(c) not in ("Cf", "Cc", "Cn", "Co", "Cs", "Zs")


def _has(font: LoadedFont, c: str, shapes: bool) -> bool:
    if ord(c) in font.cmap:
        return True
    parts = unicodedata.normalize("NFD", c)  # a shaping engine builds a letter from its parts
    return shapes and len(parts) > 1 and all(ord(p) in font.cmap for p in parts)


def _hebrew_words(text: str) -> list[str]:
    return ["".join(c for c in w if unicodedata.category(c) == "Lo") for w, script in pieces(text) if script == "Hebr"]


def _ends_right(text: str) -> bool:
    """A Hebrew letter that only ends words is where it should be, so the text is in typing order."""
    return any(w[-1:] in FINAL_ONLY and w[0] not in FINAL_ONLY for w in _hebrew_words(text) if len(w) > 1)


def _starts_with_an_ending(text: str) -> bool:
    words = [w for w in _hebrew_words(text) if len(w) > 1]
    return any(w[0] in FINAL_ONLY for w in words) and not any(w[-1] in FINAL_ONLY for w in words)


def _name(font: LoadedFont) -> str:
    return font.full_name or font.ps_name or (font.path.stem if font.path else "in use")


def _caller() -> str:
    """The line in the person's own code that is responsible, as file:line."""
    frame = sys._getframe(1)
    while frame is not None:
        name = frame.f_code.co_filename
        ours = Path(name).parent == Path(__file__).parent
        if not ours and not re.search(r"[\\/](site|dist)-packages[\\/]|^<", name) and not name.startswith(_STDLIB):
            return f"{name}:{frame.f_lineno}"
        if frame.f_back is None:
            break
        frame = frame.f_back
    return ""


_STDLIB = str(Path(functools.__file__).parent)


# What to change in each library, once it is imported


class _Patches:
    def __init__(self, watch: _Watch) -> None:
        self.watch = watch
        self.undo: list[tuple[Any, str, Any]] = []
        self.ready: dict[str, Callable[[types.ModuleType], None]] = {
            "matplotlib.text": self._matplotlib, "PIL.ImageFont": self._pillow,
            "bidi.algorithm": self._bidi, "bidi.wrapper": self._bidi, "bidi": self._bidi,
        }
        self.finder = _Finder(self.ready)

    def start(self) -> None:
        for name, change in self.ready.items():
            if (module := sys.modules.get(name)) is not None:
                change(module)
        sys.meta_path.insert(0, self.finder)

    def stop(self) -> None:
        if self.finder in sys.meta_path:
            sys.meta_path.remove(self.finder)
        for owner, name, old in reversed(self.undo):
            setattr(owner, name, old)

    def _swap(self, owner: Any, name: str, new: Any) -> None:
        old = getattr(owner, name)
        self.undo.append((owner, name, old))
        setattr(owner, name, functools.wraps(old)(new))

    @staticmethod
    def _as_part_of(module: types.ModuleType, new: Any) -> types.FunctionType:
        """Count a function as part of a library, so the library's warnings still name the person's own line."""
        code = new.__code__.replace(co_filename=str(module.__file__))
        inside = {**new.__globals__, "__name__": module.__name__}
        return types.FunctionType(code, inside, new.__name__, new.__defaults__, new.__closure__)

    def _bidi(self, module: types.ModuleType) -> None:
        old = getattr(module, "get_display", None)
        if old is None or hasattr(old, "_scriptproof"):
            return

        def get_display(text: Any, *args: Any, **kwargs: Any) -> Any:
            out = old(text, *args, **kwargs)
            self.watch.remember(text, out)
            return out

        self._swap(module, "get_display", get_display)
        module.get_display._scriptproof = True

    def _matplotlib(self, module: types.ModuleType) -> None:
        import matplotlib

        self.watch.libraries["matplotlib"] = f"matplotlib {matplotlib.__version__}"
        new_enough = matplotlib.__version_info__ >= (3, 11)
        draw, set_text = module.Text.draw, module.Text.set_text
        log = logging.getLogger("matplotlib.font_manager")

        def fonts_of(text: Any) -> list[LoadedFont]:
            from matplotlib import font_manager

            manager: Any = font_manager.fontManager  # older versions don't declare the method used here
            quiet, log.disabled = log.disabled, True  # matplotlib prints its own warnings, once is enough
            try:
                paths = manager._find_fonts_by_props(text.get_fontproperties())
            except Exception:
                paths = [font_manager.findfont(text.get_fontproperties())]
            finally:
                log.disabled = quiet
            loaded = (self.watch.shelf.load(Path(p), getattr(p, "face_index", 0)) for p in paths)
            return [f for f in loaded if f is not None]

        def watched_set_text(text: Any, s: Any) -> None:
            set_text(text, s)
            if isinstance(s, str) and not s.isascii():
                text._scriptproof_where = _caller()

        def watched_draw(text: Any, renderer: Any, *args: Any, **kwargs: Any) -> Any:
            if text.get_visible() and (words := text.get_text()):
                _quietly(look, text, words, renderer)
            return draw(text, renderer, *args, **kwargs)

        def look(text: Any, words: str, renderer: Any) -> None:
            where, fonts = getattr(text, "_scriptproof_where", ""), fonts_of(text)
            shapes = new_enough and not type(renderer).__module__.endswith("backend_cairo")
            for line in words.split("\n"):
                clean, math = text._preprocess_math(line)
                if math == "TeX":
                    if any(needs_shaping(script) for _, script in pieces(line)):
                        self.watch.cannot_check("matplotlib", line, "TeX draws it.", "Check the PDF that comes out.", where)
                elif math:
                    outside = " ".join(re.split(r"(?<!\\)\$", clean)[::2])
                    self.watch.text("matplotlib", outside, fonts[:1], False, where,
                                    fixes.MATH_FIX + ("" if new_enough else " " + fixes.shaping_fix("matplotlib")))
                else:
                    self.watch.text("matplotlib", clean, fonts, shapes, where)

        self._swap(module.Text, "set_text", self._as_part_of(module, watched_set_text))
        self._swap(module.Text, "draw", self._as_part_of(module, watched_draw))

    def _pillow(self, module: types.ModuleType) -> None:
        import PIL

        self.watch.libraries["Pillow"] = f"Pillow {PIL.__version__}"
        getmask2 = module.FreeTypeFont.getmask2
        from_memory: dict[int, LoadedFont] = {}

        def font_of(font: Any) -> LoadedFont | None:
            if isinstance(font.path, (str, bytes, Path)) and font.path:
                path = font.path.decode() if isinstance(font.path, bytes) else font.path
                return self.watch.shelf.load(Path(path), font.index)
            data = getattr(font, "font_bytes", None)
            if data and id(data) not in from_memory:
                from_memory[id(data)] = LoadedFont(data, font.index)
            return from_memory.get(id(data))

        def watched_getmask2(font: Any, text: Any, *args: Any, **kwargs: Any) -> Any:
            _quietly(look, font, text)
            return getmask2(font, text, *args, **kwargs)

        def look(font: Any, text: Any) -> None:
            if isinstance(text, bytes):
                text = text.decode("latin-1")
            try:
                loaded = font_of(font)
            except FontError:
                loaded = None
            shapes = font.layout_engine == module.Layout.RAQM
            self.watch.text("Pillow", text, [loaded] if loaded else [], shapes, "" if text.isascii() else _caller())

        self._swap(module.FreeTypeFont, "getmask2", watched_getmask2)


def _quietly(look: Callable[..., None], *args: Any) -> None:
    """A check must never stop someone's program."""
    try:
        look(*args)
    except Exception:
        logging.getLogger("scriptproof").debug("a text could not be checked", exc_info=True)


class _Finder:
    """Runs a change right after a module has been imported, so nothing is imported needlessly."""

    def __init__(self, ready: dict[str, Callable[[types.ModuleType], None]]) -> None:
        self.ready = ready
        self.busy: set[str] = set()

    def find_spec(self, name: str, path: Any = None, target: Any = None) -> ModuleSpec | None:
        if name not in self.ready or name in self.busy:
            return None
        self.busy.add(name)
        try:
            spec = importlib.util.find_spec(name)
        finally:
            self.busy.discard(name)
        if spec is None or spec.loader is None:
            return spec
        run = spec.loader.exec_module

        def exec_module(module: types.ModuleType) -> None:
            run(module)
            self.ready[name](module)

        spec.loader.exec_module = exec_module  # type: ignore[method-assign]
        return spec


@contextmanager
def _watching(path: str) -> Iterator[Report]:
    watch = _Watch(path)
    patches = _Patches(watch)
    patches.start()
    try:
        yield watch.report
    finally:
        patches.stop()
        watch.report.producer = ", ".join(watch.libraries.values()) or None
        watch.report.settle()


@contextmanager
def guard(raise_if_broken: bool = True) -> Iterator[Report]:
    """Check everything matplotlib and Pillow draw inside a `with` block, or a decorated function.

    Raises `BrokenText` at the end of the block when something was drawn wrongly. With
    `raise_if_broken=False` it only fills in the report.
    """
    with _watching(_caller()) as report:
        yield report
    if raise_if_broken and any(f.level == "error" for f in report.findings):
        raise BrokenText(report)


def run_script(argv: list[str]) -> Report:
    """Run a Python script with its arguments and check the text it draws."""
    return execute(argv)[0]


def execute(argv: list[str]) -> tuple[Report, int]:
    """The same, with the exit code the script ended with."""
    path = Path(argv[0])
    source = path.read_bytes()
    main = types.ModuleType("__main__")
    main.__dict__.update(__file__=str(path), __builtins__=builtins, __cached__=None)
    before = sys.argv, sys.path[:], sys.modules["__main__"]
    sys.argv, sys.modules["__main__"] = list(argv), main
    sys.path[:1] = [str(path.resolve().parent)]
    try:
        with _watching(str(path)) as report:
            code = _execute(source, str(path), main)
    finally:
        sys.argv, sys.path[:], sys.modules["__main__"] = before
    return report, code


def _execute(source: bytes, name: str, main: types.ModuleType) -> int:
    try:
        exec(compile(source, name, "exec"), main.__dict__)
    except SystemExit as e:
        if e.code is None or isinstance(e.code, int):
            return e.code or 0
        print(e.code, file=sys.stderr)
        return 1
    except BaseException as e:
        trace = e.__traceback__.tb_next if e.__traceback__ else None  # leave this file out of it
        sys.excepthook(type(e), e.with_traceback(trace), trace)
        return 130 if isinstance(e, KeyboardInterrupt) else 1
    finally:
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:
                stream.flush()
    return 0

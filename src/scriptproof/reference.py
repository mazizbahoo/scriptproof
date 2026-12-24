"""Find the full font behind a cut-down one inside a PDF."""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Callable, Iterable, Iterator
from functools import lru_cache
from pathlib import Path

from fontTools.ttLib import TTCollection, TTFont

from .fontfile import FontError, LoadedFont

SUFFIXES = {".ttf", ".otf", ".ttc", ".otc"}


def system_folders() -> list[Path]:
    """Where this computer keeps its fonts, plus the ones `scriptproof fonts install` saved."""
    home = Path.home()
    if sys.platform == "win32":
        found = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"]
        if local := os.environ.get("LOCALAPPDATA"):
            found.append(Path(local) / "Microsoft/Windows/Fonts")
    elif sys.platform == "darwin":
        found = [home / "Library/Fonts", Path("/Library/Fonts"), Path("/System/Library/Fonts")]
    else:
        data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
        found = [data / "fonts", home / ".fonts", Path("/usr/local/share/fonts"), Path("/usr/share/fonts")]
    return [own_folder(), *found]


def own_folder() -> Path:
    """Fonts downloaded by ScriptProof itself."""
    if folder := os.environ.get("SCRIPTPROOF_FONTS"):
        return Path(folder)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return base / "scriptproof" / "fonts"


def font_files(folder: Path) -> Iterator[Path]:
    if folder.is_file():
        yield folder
        return
    for base, _, names in os.walk(folder):
        for name in sorted(names):
            if os.path.splitext(name)[1].lower() in SUFFIXES:
                yield Path(base) / name


def plain_name(name: str) -> str:
    """"Noto Sans Devanagari Regular" and "NotoSansDevanagari-Regular" become the same."""
    return re.sub(r"(regular|roman|mt|ps)$", "", re.sub(r"[^a-z0-9]", "", name.lower()))


@lru_cache(maxsize=4096)
def _names_in(path: Path) -> tuple[tuple[int, frozenset[str]], ...]:
    """The names each font in a file answers to."""
    out = []
    try:
        if path.suffix.lower() in (".ttc", ".otc"):
            with TTCollection(path, lazy=True) as collection:
                fonts = list(enumerate(collection.fonts))
                out = [(i, _names(f)) for i, f in fonts]
        else:
            with TTFont(path, lazy=True) as f:
                out = [(0, _names(f))]
    except Exception:  # not a font after all, or damaged: it can't be a reference
        return ()
    return tuple(out)


def _names(font: TTFont) -> frozenset[str]:
    table = font["name"]
    wanted = {1, 4, 6, 16, 25}
    if "fvar" in font:
        for instance in font["fvar"].instances:
            wanted |= {instance.subfamilyNameID, instance.postscriptNameID}
    names = {plain_name(table.getDebugName(n) or "") for n in wanted}
    family = plain_name(table.getDebugName(16) or table.getDebugName(1) or "")
    if "fvar" in font:
        names |= {family + plain_name(table.getDebugName(i.subfamilyNameID) or "") for i in font["fvar"].instances}
    return frozenset(names - {""})


@lru_cache(maxsize=256)
def _open(path: Path, index: int, variations: tuple[tuple[str, float], ...], _changed: float) -> LoadedFont | None:
    try:
        return LoadedFont.open(path, index, dict(variations))
    except FontError:
        return None


class FontShelf:
    """The fonts a check may use as references."""

    def __init__(self, fonts: Iterable[Path] = (), folders: Iterable[Path] = (), use_installed: bool = True) -> None:
        self.given = [p for given in (*fonts, *folders) for p in font_files(Path(given))]
        self.folders = system_folders() if use_installed else []
        self._installed: list[Path] | None = None

    @property
    def installed(self) -> list[Path]:
        if self._installed is None:
            self._installed = [p for folder in self.folders for p in font_files(folder)]
        return self._installed

    def load(self, path: Path, index: int = 0, variations: dict[str, float] | None = None) -> LoadedFont | None:
        try:
            changed = path.stat().st_mtime
        except OSError:
            return None
        return _open(path, index, tuple(sorted((variations or {}).items())), changed)

    def candidates(
        self, names: Iterable[str], text: str = "", alike: Callable[[LoadedFont], bool] = lambda _: True
    ) -> Iterator[LoadedFont]:
        """Fonts that may be the original, most likely first. The caller compares outlines.

        Fonts with another name are only offered when they have the letters in `text` and are `alike`, a quick
        look that saves comparing every glyph of every font.
        """
        letters = {ord(c) for c in text if c.isalpha()}
        wanted = {plain_name(n) for n in names if n} - {""}
        for given, files in ((True, self.given), (False, self.installed)):
            named, rest = [], []
            for path in files:
                for index, own in _names_in(path):
                    if wanted & own:
                        named.append((path, index))
                    elif given or any(o.startswith(w) or w.startswith(o) for w in wanted for o in own if len(o) > 5):
                        rest.append((path, index))
            for path, index in named:
                yield from self._versions(path, index)
            for path, index in rest:
                font = self.load(path, index)
                if font is not None and letters and len(letters & font.cmap.keys()) * 2 > len(letters):
                    yield from (f for f in self._versions(path, index) if alike(f))

    def _versions(self, path: Path, index: int) -> Iterator[LoadedFont]:
        """The font itself, then each named style if it is a variable font."""
        font = self.load(path, index)
        if font is None:
            return
        yield font
        if "fvar" not in font.tables:
            return
        try:
            instances = [dict(i.coordinates) for i in font.tt["fvar"].instances]
            regular = {a.axisTag: a.defaultValue for a in font.tt["fvar"].axes}
        except Exception:
            return
        if "wght" in regular:
            instances.insert(0, {**regular, "wght": 400.0})
        for coordinates in instances:
            if coordinates != regular and (version := self.load(path, index, coordinates)) is not None:
                yield version

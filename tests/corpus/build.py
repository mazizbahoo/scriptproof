"""Build the labelled corpus: broken and correct files, plus labels.json.

    python -m tests.corpus.build [--out DIR] [--only fpdf2,reportlab]

A label comes from how the file was made and from the hand-typed notes in `strings.py`. ScriptProof
never makes its own labels. `verify_labels.py` checks them by comparing pixels.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from .fonts import CACHE, font, fontconfig
from .makers import MAKERS, fodt, html
from .strings import WORDS, Word

OUT = CACHE.parent / "corpus"
JOINED = {"Arabic", "Nastaliq", "Persian"}
# One glyph per character, in the order the characters were typed.
PLAIN = {"fpdf2-default", "fpdf2-letters", "reportlab-default", "cairo-plain"}
SHAPED = {"fpdf2-shaped", "reportlab-shaped", "matplotlib-raw", "weasyprint", "chromium", "libreoffice"}

def _version(package: str) -> tuple[int, ...]:
    try:
        return tuple(int(n) for n in version(package).split(".")[:2])
    except PackageNotFoundError:
        return ()


MATPLOTLIB_SHAPES = _version("matplotlib") >= (3, 11)

# Cases where a library was asked to shape and still drew something wrong. Each was found by the
# pixel comparison and then looked at.
LIBRARY_BUGS: dict[tuple[str, str, str], tuple[str, list[str], str]] = {
    ("fpdf2-shaped", "Arabic", "marks"): (
        "broken", ["SP001"], "fpdf2 splits the word at every vowel mark, so the letters lose their joins"),
    ("fpdf2-shaped", "Sinhala", "zwj"): (
        "broken", ["SP005"], "fpdf2 splits the word at the zero-width joiner, so the conjunct is lost"),
    ("reportlab-shaped", "Arabic", "marks"): (
        "ok", ["SP006"], "ReportLab leaves the letter after a raised mark below the line"),
}


def _covered(way: str, text: str) -> bool:
    """True when the font used by the "no font" makers has every letter after all."""
    from fontTools.ttLib import TTFont

    if way.startswith("matplotlib"):
        from matplotlib import font_manager

        path = Path(font_manager.findfont("DejaVu Sans"))
    else:
        path = font("NotoSans")
    if path not in _CMAPS:
        _CMAPS[path] = set(TTFont(path).getBestCmap())
    return {ord(c) for c in text} <= _CMAPS[path]


_CMAPS: dict[Path, set[int]] = {}


def label(way: str, w: Word) -> tuple[str, list[str], str] | None:
    """Verdict, expected finding codes and the reason; None when the pair makes no sense."""
    if way in ("matplotlib-raw", "matplotlib-reshaper") and not MATPLOTLIB_SHAPES:
        way = "reportlab-" + ("default" if way == "matplotlib-raw" else "reshaper")
    if bug := LIBRARY_BUGS.get((way, w.script, w.key)):
        return bug
    if way in SHAPED:
        return "ok", [], "the library shaped the text"
    if way in PLAIN:
        if w.rtl:
            return "broken", ["SP001" if w.plain == "broken" else "SP003"], "right-to-left text drawn left to right"
        if w.plain == "broken":
            return "broken", ["SP001"], "one glyph per character in a script that needs shaping"
        if w.plain == "marks":
            return "ok", ["SP006"], "letters right, marks not positioned"
        return "ok", [], "this word looks the same without shaping"
    if way == "matplotlib-reshaper" and w.script == "Nastaliq":
        return "broken", ["SP002"], "the font has no glyphs for hand-joined letters"
    if way == "matplotlib-reshaper" and w.rtl:
        return "broken", ["SP003"], "text reversed by hand, then reversed again by matplotlib"
    if way == "reportlab-reshaper" and w.script in JOINED - {"Nastaliq"} and w.key != "marks":
        return "ok", ["SP004"], "joined forms chosen by hand, in a library that never shapes"
    if way == "reportlab-bidi" and w.script == "Hebrew":
        if w.plain == "marks":
            return "ok", ["SP006"], "letters right, vowel points not placed"
        return "ok", [], "Hebrew letters don't join, so turning them around is enough"
    if way.endswith("-no-font") and w.key == "name" and not _covered(way, w.text):
        if way.startswith("fpdf2"):
            return "broken", ["SP005"], "fpdf2 leaves out every letter the font lacks"
        return "broken", ["SP002"], "the font has no glyphs for this script"
    if way == "matplotlib-type3" and w.key == "name" and w.script in ("Latin", "Japanese", "Chinese", "Korean"):
        return "ok", [], "this script needs no shaping"
    if way in ("matplotlib-type3", "pillow-image") and w.key == "name":
        return "unchecked", ["SP007"], "no readable glyph codes in this file"
    return None


def _has(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def available() -> dict[str, bool]:
    ways = {way: _has("matplotlib" if "matplotlib" in way else "fpdf" if "fpdf2" in way else "reportlab")
            for way in MAKERS}
    ways["cairo-plain"] = _has("cairo") and sys.platform == "linux"
    ways["pillow-image"] = _has("PIL")
    try:
        ways["weasyprint"] = bool(_has("weasyprint") and __import__("weasyprint"))
    except OSError:  # Pango is not installed
        ways["weasyprint"] = False
    probe = "require('playwright')"
    ways["chromium"] = bool(shutil.which("node")) and not subprocess.run(
        ["node", "-e", probe], capture_output=True).returncode
    ways["libreoffice"] = bool(shutil.which("soffice"))
    return ways


def _make(job: tuple[str, Word, str]) -> str | None:
    way, w, out = job
    try:
        MAKERS[way](w, font(w.font), Path(out))
    except Exception as e:
        return f"{way} {w.script}/{w.key}: {type(e).__name__}: {e}"
    return None


def _chromium(jobs: list[tuple[Word, Path]], tmp: Path) -> None:
    plan = []
    for i, (w, out) in enumerate(jobs):
        page = tmp / f"{i}.html"
        page.write_text(html(w, font(w.font)), "utf-8")
        plan.append({"html": str(page), "out": str(out)})
    subprocess.run(["node", str(Path(__file__).with_name("chromium.cjs"))], input=json.dumps(plan),
                   text=True, check=True)


def _libreoffice(jobs: list[tuple[Word, Path]], tmp: Path) -> None:
    sources = []
    for w, out in jobs:
        source = tmp / f"{out.stem}.fodt"
        source.write_text(fodt(w, font(w.font)), "utf-8")
        sources.append(str(source))
    for i in range(0, len(sources), 100):  # it stops without a word after 247 files
        subprocess.run(["soffice", f"-env:UserInstallation={(tmp / 'profile').as_uri()}", "--headless",
                        "--convert-to", "pdf", "--outdir", str(jobs[0][1].parent), *sources[i : i + 100]],
                       check=True, capture_output=True)


def cases(ways: list[str]) -> Iterator[tuple[str, Word, tuple[str, list[str], str]]]:
    for w in WORDS:
        for way in ways:
            if found := label(way, w):
                yield way, w, found


def build(out: Path, only: list[str] | None = None) -> list[dict[str, Any]]:
    out.mkdir(parents=True, exist_ok=True)
    os.environ["FONTCONFIG_FILE"] = str(fontconfig())
    ready = available()
    ways = [w for w, ok in ready.items() if ok and (not only or any(w.startswith(o) for o in only))]
    if missing := [w for w, ok in ready.items() if not ok]:
        print("not available here, so left out:", ", ".join(missing))
    rows, jobs = [], []
    outside: dict[str, list[tuple[Word, Path]]] = {"chromium": [], "libreoffice": []}
    for way, w, (verdict, codes, why) in cases(ways):
        name = f"{way}_{w.script}_{w.key}.pdf"
        rows.append({
            "file": name, "way": way, "library": way.split("-")[0], "script": w.script,
            "key": w.key, "lang": w.lang,
            "font": w.font, "text": w.text, "expected": verdict, "codes": codes, "why": why,
            "text_source": w.source,
        })
        if way in outside:
            outside[way].append((w, out / name))
        else:
            jobs.append((way, w, str(out / name)))
    for name in {w.font for w in WORDS} | {"NotoSans"}:
        font(name)
    with tempfile.TemporaryDirectory() as tmp, ProcessPoolExecutor() as pool:
        for way in outside:
            (Path(tmp) / way).mkdir()
        futures = [pool.submit(run, outside[way], Path(tmp) / way)
                   for way, run in (("chromium", _chromium), ("libreoffice", _libreoffice)) if outside[way]]
        errors = [e for e in pool.map(_make, jobs, chunksize=8) if e]
        for f in futures:
            f.result()
    if errors:
        raise SystemExit("\n".join(errors))
    if absent := [r["file"] for r in rows if not (out / r["file"]).exists()]:
        raise SystemExit(f"not written: {absent}")
    (out / "labels.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", "utf-8")
    return rows


def _fingerprint() -> str:
    parts = [p.read_bytes() for p in sorted(Path(__file__).parent.glob("*.*")) if p.suffix in (".py", ".cjs", ".json")]
    for package in ("fpdf2", "reportlab", "matplotlib", "pillow", "weasyprint", "pycairo"):
        try:
            parts.append(f"{package} {version(package)}".encode())
        except PackageNotFoundError:
            parts.append(package.encode())
    return hashlib.sha256(b"\0".join(parts)).hexdigest()


def ensure() -> Path:
    """Build the corpus unless this exact one is already there. Safe with parallel test workers."""
    OUT.parent.mkdir(parents=True, exist_ok=True)
    stamp, lock = OUT / "built", OUT.with_suffix(".lock")
    wanted = _fingerprint()
    started = time.monotonic()
    while not (stamp.exists() and stamp.read_text() == wanted):
        try:
            lock.mkdir()
        except FileExistsError:
            if time.monotonic() - started > 600:
                raise RuntimeError(f"{lock} is left over from a stopped build; delete it") from None
            time.sleep(0.5)
            continue
        try:
            if not (stamp.exists() and stamp.read_text() == wanted):
                shutil.rmtree(OUT, ignore_errors=True)
                build(OUT)
                stamp.write_text(wanted)
        finally:
            lock.rmdir()
    return OUT


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=OUT)
    p.add_argument("--only", type=lambda s: s.split(","))
    a = p.parse_args()
    if a.out == OUT and not a.only:
        rows = json.loads((ensure() / "labels.json").read_text("utf-8"))
    else:
        rows = build(a.out, a.only)
    counts = {v: sum(r["expected"] == v for r in rows) for v in ("ok", "broken", "unchecked")}
    print(f"{len(rows)} files in {a.out}: {counts}")


if __name__ == "__main__":
    main()

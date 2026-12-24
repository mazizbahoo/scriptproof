"""Real words that ScriptProof was not built on: month, day, country and language names from Unicode CLDR.

Nobody labels these by hand. The truth is the picture: each PDF is rendered with PDFium and compared
with the same word drawn by Pillow through Raqm (HarfBuzz and FriBidi), as `tests/corpus/verify_labels.py`
does. None of that uses ScriptProof's code.
"""

from __future__ import annotations

import hashlib
import os
import random
import shutil
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from tests.corpus.build import _chromium, _fingerprint, _libreoffice, _make, available
from tests.corpus.fonts import CACHE, font, fontconfig
from tests.corpus.strings import WORDS, Word
from tests.corpus.verify_labels import SAME, Mask, off, reference, rendered

OUT = CACHE.parent / "fresh"
EACH = 20  # words per script
SEED = 20261223
WAYS = ("fpdf2-default", "fpdf2-letters", "fpdf2-shaped", "reportlab-default", "reportlab-shaped", "matplotlib-raw",
        "cairo-plain", "weasyprint", "chromium", "libreoffice")


def names(lang: str, latin: bool = False) -> list[str]:
    """Months, days, countries and languages in one language."""
    from babel import Locale

    locale = Locale(lang)
    found = [
        *(n for kind in ("format", "stand-alone") for n in locale.months[kind]["wide"].values()),
        *locale.days["format"]["wide"].values(), *locale.territories.values(), *locale.languages.values()]
    return sorted({n for n in found if len(n) <= 24 and "&" not in n
                   and (latin or not any(c.isascii() and c.isalnum() for c in n))})


def words() -> list[Word]:
    known = {w.text for w in WORDS}
    out = []
    for first in {w.script: w for w in reversed(WORDS)}.values():
        cmap = font_cmap(first.font)
        fit = [n for n in names(first.lang, first.script == "Latin") if n not in known and {ord(c) for c in n} <= cmap]
        for i, text in enumerate(random.Random(SEED).sample(fit, EACH)):
            out.append(Word(first.script, first.lang, first.font, f"cldr{i:02}", text, "", "cldr", first.rtl))
    return sorted(out, key=lambda w: (w.script, w.key))


def font_cmap(name: str) -> set[int]:
    from fontTools.ttLib import TTFont

    return set(TTFont(font(name)).getBestCmap())


GAP = 10  # pixels, a tenth of an em
# Told that the text is Gujarati, this font leaves out its joins. Without the language they are right.
IGNORE_LANGUAGE = {"MuktaVaani"}


def distance(path: Path, w: Word) -> float:
    """How far the picture is from the same word drawn right.

    Some programs tell the font which language it is, which can change the style of a digit. Both are right.
    Programs also differ in how wide a space is, so wide gaps are cut to the same width.
    """
    drawn = rendered(path)
    best = 99.0
    for lang in dict.fromkeys(("", w.lang) if w.font not in IGNORE_LANGUAGE else ("",)):
        wanted = reference(w.text, w.font, lang, w.rtl)
        best = min(best, off(drawn, wanted), off(narrow(drawn), narrow(wanted)))
    return best


def narrow(mask: Mask) -> Mask:
    """The picture with every empty stretch wider than GAP cut down to GAP."""
    from PIL import Image

    columns = [any(row) for row in zip(*[iter(mask.transpose(Image.Transpose.TRANSPOSE).tobytes())] * mask.height, strict=True)]
    kept, empty = [], 0
    for x, inked in enumerate(columns):
        empty = 0 if inked else empty + 1
        if empty <= GAP:
            kept.append(x)
    out = Image.new("L", (max(1, len(kept)), mask.height))
    start = 0
    while start < len(kept):  # paste stretches of neighbouring columns at once
        end = start
        while end + 1 < len(kept) and kept[end + 1] == kept[end] + 1:
            end += 1
        out.paste(mask.crop((kept[start], 0, kept[end] + 1, mask.height)), (start, 0))
        start = end + 1
    return out


def look(job: tuple[str, Word, Path]) -> dict[str, Any]:
    from scriptproof.check import Options, check_pdf

    way, w, path = job
    options = Options(fonts=[font(w.font)], use_installed=False)
    report = check_pdf(path, options)
    options.expect = w.text
    told = check_pdf(path, options)
    difference = distance(path, w)
    row = {"way": way, "script": w.script, "text": w.text, "file": path.name, "off": round(difference, 4)}
    wrong = difference > SAME
    return {**row, **answer(report), "outcome": outcome(report, wrong), "with_text": outcome(told, wrong)}


def answer(report: Any) -> dict[str, Any]:
    return {"verdict": report.verdict.value, "codes": sorted({f"{f.code} {f.level}" for f in report.findings})}


def outcome(report: Any, drawn_wrong: bool) -> str:
    """right, false alarm, false warning, missed or unchecked."""
    verdict = report.verdict.value
    if verdict == "unchecked":
        return "unchecked"
    warned = any(f.code == "SP006" for f in report.findings)
    if not drawn_wrong:
        return "false alarm" if verdict == "broken" else "false warning" if warned else "right"
    return "right" if verdict == "broken" or warned else "missed"


def _stamp(jobs: list[tuple[str, Word, Path]]) -> str:
    return hashlib.sha256(repr([(way, w) for way, w, _ in jobs]).encode() + _fingerprint().encode()).hexdigest()


def make(jobs: list[tuple[str, Word, Path]], pool: ProcessPoolExecutor) -> None:
    outside = {"chromium": _chromium, "libreoffice": _libreoffice}
    with tempfile.TemporaryDirectory() as tmp:
        futures = []
        for way, run in outside.items():
            if mine := [(w, p) for k, w, p in jobs if k == way]:
                (Path(tmp) / way).mkdir()
                futures.append(pool.submit(run, mine, Path(tmp) / way))
        inside = [(way, w, str(p)) for way, w, p in jobs if way not in outside]
        if errors := [e for e in pool.map(_make, inside, chunksize=8) if e]:
            raise SystemExit("\n".join(errors))
        for f in futures:
            f.result()


def run(asked: list[Word] | None = None, folder: Path = OUT) -> list[dict[str, Any]]:
    os.environ["FONTCONFIG_FILE"] = str(fontconfig())
    ready = available()
    if missing := [w for w in WAYS if not ready.get(w)]:
        print("not available here, so left out:", ", ".join(missing))
    jobs = [(way, w, folder / f"{way}_{w.script}_{w.key}.pdf") for w in asked or words() for way in WAYS if ready.get(way)]
    done, stamp = folder / "made", _stamp(jobs)
    with ProcessPoolExecutor() as pool:
        if not (done.exists() and done.read_text() == stamp):
            print(f"Making {len(jobs):,} files, which takes some minutes the first time ...", flush=True)
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True)
            make(jobs, pool)
            done.write_text(stamp)
        return list(pool.map(look, jobs, chunksize=8))

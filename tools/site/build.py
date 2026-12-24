"""Build the website into site/: python -m tools.site.build

Needs the dev extras, Node with Playwright (for the cards) and, the first time, the internet for the fonts.
Every picture comes from a PDF that is made here, and every verdict from checking that PDF.
"""

from __future__ import annotations

import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any

from fontTools import subset
from fontTools.ttLib import TTFont
from pdfminer.high_level import extract_text

from scriptproof.check import Options, check_pdf
from scriptproof.gallery import WAYS, Word, _pictures, alt, draw, verdict
from scriptproof.reference import FontShelf
from tests.corpus.fonts import COMMIT, STATIC, _get, font
from tools.numbers import blocks

HERE = Path(__file__).parent
ROOT = HERE.parents[1]
REPO = "https://github.com/mazizbahoo/scriptproof"
HOME = "https://mazizbahoo.github.io/scriptproof/"
ANEK = "ofl/aneklatin/AnekLatin[wdth,wght].ttf"
PICKS = ("Devanagari", "Nastaliq", "Arabic", "Bengali", "Tamil", "Khmer", "Myanmar", "Thai", "Hebrew")
# Noto Nastaliq draws nothing at all without shaping, which looks like a missing picture. In Gulzar the letters come apart.
URDU = Word("Urdu", "Urdu", "ur", "رسید", "Receipt")
# The most spoken languages among those that go wrong. They share one picture, for links and the README.
FOUR = ("Devanagari", "Arabic", "Bengali", "Nastaliq")
FACTS = {
    "passes-fails": "A text layer stores letters, not their shapes, so the broken file passes. The file that is drawn right fails the same test.",
    "passes-passes": "A text layer stores letters, not their shapes. The broken file and the right one both pass, so the test can’t tell them apart.",
    "fails-fails": "This test fails on the broken file, and on the file that is drawn right. It can’t tell them apart.",
    "fails-passes": "Here the test happens to notice.",
}
e = html.escape


def put(template: str, values: dict[str, str]) -> str:
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values[m[1]], template)


def small_font(data: bytes | Path, out: Path, text: str) -> None:
    """Only the letters that are needed, as WOFF2. Shaping rules and variable axes stay."""
    options = subset.Options(flavor="woff2", layout_features=["*"], notdef_outline=True)
    source = TTFont(io.BytesIO(data) if isinstance(data, bytes) else data)
    cutter = subset.Subsetter(options)
    cutter.populate(text=text)
    cutter.subset(source)
    source.flavor = "woff2"
    out.parent.mkdir(parents=True, exist_ok=True)
    source.save(out)


def style(script: dict[str, Any], em: int, at: dict[str, Any] | None = None) -> str:
    height = (at or script["drawn"][0])["height"]
    return f"--tall:{height / em:.3f};--rise:{script['line'] / height:.3f}"


def faces(data: dict[str, Any]) -> str:
    """The families in the pictures, from the fonts themselves."""
    names = {re.sub(r"^(Noto) .*", r"\1", str(TTFont(STATIC / s["font"])["name"].getDebugName(1))) for s in data["scripts"]}
    first, last = sorted(names)[:-1], sorted(names)[-1]
    return f"{', '.join(first)} and {last}"


def says(script: dict[str, Any]) -> str:
    broken = script["drawn"][0]
    if broken["blank"]:
        return "The font has no shapes for letters that are not joined, so the page stays empty."
    return str(broken["message"]).split("without text shaping. ")[-1]


def output(pdf: Path) -> str:
    """What the command prints, for a copy of the file with an ordinary name."""
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(pdf, Path(folder) / "report.pdf")
        env = {**os.environ, "SCRIPTPROOF_FONTS": str(STATIC), "PYTHONUTF8": "1", "COLUMNS": "200"}
        done = subprocess.run([sys.executable, "-m", "scriptproof", "check", "report.pdf"], cwd=folder, env=env,
                              capture_output=True, encoding="utf-8")
    assert done.returncode == 1, done.stderr
    text = e(done.stdout.strip())
    text = re.sub(r"^(BROKEN)", r"<span class='bad'>\1</span>", text)
    text = re.sub(r"(?m)^(\s+)(Fix: .*)$", r"\1<span class='fix'>\2</span>", text)
    return f"$ uvx scriptproof check report.pdf\n\n{text}"


def figure(kind: str, picture: Path, label: str, how: str, blank: bool) -> str:
    return (f"<div class='{kind}'><div class='word{' blank' * blank}'><img src='{picture.as_uri()}'></div>"
            f"<p><b>{label}</b><br>{how}</p></div>")


def make_cards(site: Path, data: dict[str, Any]) -> list[tuple[str, str, str]]:
    """One picture of 1200 by 630 for each script."""
    template, cards, jobs = (HERE / "card.html").read_text("utf-8"), [], []
    (site / "cards").mkdir()
    with tempfile.TemporaryDirectory() as folder:
        for s in data["scripts"]:
            broken, right = s["drawn"][0], s["drawn"][1]
            name = s["script"].lower()
            goes_wrong = broken["verdict"] == "broken"
            title = f"“{s['meaning']}” in {s['language']}, from the same PDF library" if goes_wrong else (
                f"“{s['meaning']}” in {s['language']} is right even without shaping")
            size = min(170, *(int(480 * data["em"] / d["width"]) for d in (broken, right)),
                       int(225 * data["em"] / broken["height"]))
            figures = figure("good", site / right["picture"], "Right", "fpdf2 as it comes", False)
            if goes_wrong:
                figures = (figure("bad", site / broken["picture"], "Broken", "fpdf2 as it comes", broken["blank"])
                           + figure("good", site / right["picture"], "Right", "<code>set_text_shaping(True)</code>", False))
            page = Path(folder) / f"{name}.html"
            page.write_text(put(template, {
                "font": (site / "fonts/anek-latin.woff2").as_uri(), "title": e(title), "one": "" if goes_wrong else "one",
                "style": f"{style(s, data['em'])};--size:{size}px", "figures": figures}), "utf-8")
            jobs.append({"html": str(page), "out": str(site / "cards" / f"{name}.png")})
            cards.append((name, s["script"], title))
        subprocess.run(["node", str(HERE / "shoot.cjs")], input=json.dumps(jobs), encoding="utf-8", check=True)
    return cards


def four(site: Path, scripts: dict[str, dict[str, Any]], em: int) -> None:
    """One picture of 1200 by 630 with four languages, broken above and right below."""
    chosen = [scripts[name] for name in FOUR]
    assert all([d["verdict"] for d in s["drawn"][:2]] == ["broken", "ok"] and not s["drawn"][0]["blank"] for s in chosen)
    sizes = [min(82, *(int(204 * em / d["width"]) for d in s["drawn"][:2])) for s in chosen]
    cells = "<span></span>" + "".join(f"<span class='language'>{s['language']}</span>" for s in chosen)
    for row, (kind, label) in enumerate((("bad", "Broken"), ("good", "Right"))):
        cells += f"<b class='{kind}'>{label}</b>" + "".join(
            f"<img style='{style(s, em)};--size:{size}px' src='{(site / s['drawn'][row]['picture']).as_uri()}'>"
            for s, size in zip(chosen, sizes, strict=True))
    with tempfile.TemporaryDirectory() as folder:
        page = Path(folder) / "four.html"
        page.write_text(put((HERE / "four.html").read_text("utf-8"), {
            "font": (site / "fonts/anek-latin.woff2").as_uri(), "cells": cells}), "utf-8")
        subprocess.run(["node", str(HERE / "shoot.cjs")], encoding="utf-8", check=True,
                       input=json.dumps([{"html": str(page), "out": str(site / "cards/four.png")}]))


def trap(site: Path, em: int) -> dict[str, str]:
    """The Arabic word drawn by matplotlib, with and without the old workaround."""
    from arabic_reshaper import reshape
    from bidi.algorithm import get_display

    word, face = "العربية", font("NotoSansArabic")
    with tempfile.TemporaryDirectory() as folder:
        files = {}
        for name, text, wanted in (("broken", get_display(reshape(word)), "broken"), ("right", word, "ok")):
            files[name] = Path(folder) / f"{name}.pdf"
            WAYS["matplotlib"].draw(text, face, files[name])
            report = check_pdf(files[name], Options(fonts=[face], use_installed=False))
            assert report.verdict.value == wanted, report
        both = {}
        for name, path in files.items():
            pictures, line = _pictures({"matplotlib": path}, em)
            picture = pictures["matplotlib"]
            picture.save(site / "pictures" / f"trap-{name}.png", optimize=True)
            both[f"trap_{name}_style"] = style({"line": line}, em, {"height": picture.height})
    return both


def build(site: Path) -> None:
    shutil.rmtree(site, ignore_errors=True)
    site.mkdir()
    for name in ("style.css", "site.js", "icon.svg"):
        shutil.copy(HERE / name, site / name)
    # The words come first, so that a missing font is noticed before anything slow.
    from scriptproof.gallery import WORDS

    for name in ("NotoSans", "NotoNastaliqUrdu", "Vazirmatn", "Hind", "SawarabiGothic", "ZCOOLXiaoWei", "NanumGothic"):
        font(name)
    data = draw(site, WORDS, FontShelf(folders=[STATIC], use_installed=False), em=240)
    em, scripts = data["em"], {s["script"]: s for s in data["scripts"]}
    urdu = draw(site, (URDU,), FontShelf(use_installed=False), em=em, fonts={URDU: font("Gulzar")})["scripts"][0]
    scripts["Nastaliq"] = {**urdu, "script": "Nastaliq"}
    for unused in urdu["drawn"][2:]:
        (site / unused["picture"]).unlink()

    small_font(_get(ANEK), site / "fonts/anek-latin.woff2", "".join(map(chr, (*range(32, 127), 0xA0, 0xD7, *range(0x2013, 0x2027)))))
    css = []
    for name in PICKS:
        s = scripts[name]
        small_font(STATIC / s["font"], site / f"fonts/{name.lower()}.woff2", s["text"])
        css.append(f"@font-face {{ font-family: '{name} word'; src: url({name.lower()}.woff2) format('woff2') }}\n"
                   f".w-{name.lower()} {{ font-family: '{name} word', sans-serif }}")
    (site / "fonts/words.css").write_text("\n".join(css) + "\n", "utf-8")
    (site / "fonts/README.txt").write_text(
        "Cut-down copies of Anek Latin, Gulzar and Noto, all under the SIL Open Font License 1.1 (https://openfontlicense.org).\n"
        f"Source: https://github.com/google/fonts/tree/{COMMIT}/ofl\n", "utf-8")

    words = {}
    for name in PICKS:
        s = scripts[name]
        broken, right = s["drawn"][0], s["drawn"][1]
        result = ["passes" if s["text"] in extract_text(site / d["pdf"]) else "fails" for d in (broken, right)]
        words[name.lower()] = {
            "language": s["language"], "text": s["text"], "lang": s["lang"], "says": says(s), "blank": broken["blank"],
            "test": result[0], "why": FACTS["-".join(result)], "style": f"{style(s, em)};--wide:{max(broken['width'], right['width']) / em:.3f}",
            "broken": {"picture": broken["picture"], "alt": alt(s, broken)},
            "right": {"picture": right["picture"], "alt": alt(s, right)}}
    first = words["devanagari"]

    rows = []
    for s in data["scripts"]:
        cells = "".join(
            f"<td class='{d['verdict']}'><img src='{d['picture']}' alt='{e(alt(s, d))}' width='{d['width']}' height='{d['height']}' "
            f"loading='lazy'>{verdict(d)}</td>" for d in s["drawn"])
        rows.append(f"      <tr style='{style(s, em)}'><th scope='row'>{s['script']}<small>“{s['meaning']}” in {s['language']}</small></th>{cells}</tr>")
    verdicts = {"versions": data["versions"], "scripts": [
        {"script": s["script"], "language": s["language"], "meaning": s["meaning"], "text": s["text"],
         "verdicts": {d["way"]: verdict(d) for d in s["drawn"]}} for s in data["scripts"]]}
    (ROOT / "bench/results/gallery.json").write_text(json.dumps(verdicts, ensure_ascii=False, indent=1) + "\n", "utf-8")
    numbers = blocks()
    cards = make_cards(site, {**data, "scripts": list(scripts.values())})
    four(site, scripts, em)
    page = put((HERE / "page.html").read_text("utf-8"), {
        "home": HOME, "repo": REPO, "hero_style": first["style"],
        "hero_broken": first["broken"]["picture"], "hero_broken_alt": e(first["broken"]["alt"]),
        "hero_right": first["right"]["picture"], "hero_right_alt": e(first["right"]["alt"]),
        "hero_says": e(first["says"]), "hero_text": f'"{first["text"]}"', "hero_test": first["test"], "hero_why": first["why"],
        "picker": "".join(
            f"<button type='button' value='{k}' aria-pressed='{str(k == 'devanagari').lower()}'>{w['language']} "
            f"<bdi lang='{w['lang']}' class='w-{k}'>{w['text']}</bdi></button>" for k, w in words.items()),
        "output": output(site / scripts["Devanagari"]["drawn"][0]["pdf"]),
        "text_sentence": f"<!-- numbers:text_sentence -->{numbers['text_sentence']}<!-- /numbers -->",
        "sentence": f"<!-- numbers:sentence -->{numbers['sentence']}<!-- /numbers -->",
        "columns": "".join(f"<th scope='col'>{w.label} {data['versions'][w.package]}<small>{e(w.note)}</small></th>" for w in WAYS.values()),
        "rows": "\n".join(rows),
        "faces": faces({"scripts": [*data["scripts"], urdu]}), "cards": "\n".join(
            f"    <li><a href='cards/{n}.png'><img src='cards/{n}.png' alt='{e(t)}' width='1200' height='630' loading='lazy'>"
            f"<span>{s}</span></a></li>" for n, s, t in cards),
        "words": json.dumps(words, ensure_ascii=False).replace("<", "\\u003c"), **trap(site, em)})
    (site / "index.html").write_text(page, "utf-8")
    shutil.rmtree(site / "pdf")  # the pictures are enough here; `scriptproof gallery` makes the files
    (site / "gallery.json").unlink()
    print(f"{urllib.parse.unquote(site.as_uri())}/index.html")


if __name__ == "__main__":
    build(ROOT / "site")

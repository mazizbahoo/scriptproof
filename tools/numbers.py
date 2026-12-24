"""Write the measured numbers into the Markdown and HTML files, between <!-- numbers:NAME --> and <!-- /numbers -->.

    python tools/numbers.py [--check]     # after: python -m bench.run

With --check nothing is changed, and a file that is out of date is an error.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parents[1]
FILES = ("README.md", "bench/README.md", "site/index.html")
WAYS = {
    "fpdf2-default": "fpdf2, as it comes", "fpdf2-letters": "fpdf2, letter by letter", "fpdf2-shaped": "fpdf2 with shaping",
    "reportlab-default": "ReportLab, as it comes", "reportlab-shaped": "ReportLab with `shapeStr`",
    "matplotlib-raw": "matplotlib 3.11", "cairo-plain": "Cairo `show_text`", "weasyprint": "WeasyPrint",
    "chromium": "Chrome", "libreoffice": "LibreOffice",
}


MATRIX = {"fpdf2": "fpdf2", "reportlab": "ReportLab", "matplotlib": "matplotlib"}


def load(name: str) -> Any:
    return json.loads((ROOT / "bench" / "results" / f"{name}.json").read_text("utf-8"))


def table(head: list[str], rows: list[list[Any]]) -> str:
    lines = [head, ["---", *["---:"] * (len(head) - 1)], *rows]
    return "\n".join("| " + " | ".join(f"{x:,}" if isinstance(x, int) else str(x) for x in line) + " |" for line in lines)


def blocks() -> dict[str, str]:
    accuracy, first, text, speed = load("accuracy"), load("first-run"), load("text-layer"), load("speed")
    corpus, fresh, other = accuracy["corpus"], accuracy["fresh"], accuracy["other"]
    sets = (corpus, fresh, other)
    gallery = load("gallery")
    head = ["", "Files", "Right", "False alarm", "Missed", "Can't check"]

    def row(name: str, c: dict[str, int]) -> list[Any]:
        return [name, c["files"], c["right"], c["false alarm"] + c["false warning"], c["missed"], c["unchecked"]]

    total = sum(s["all"]["files"] for s in sets)
    alarms = sum(s[k]["false alarm"] for s in sets for k in ("all", "with_text"))
    broken, correct = text["broken"], text["correct"]
    seen = [["", "Files", *[f"Text reads back right with {r}" for r in broken["reads_back"]]]]
    long = [f for f in speed["files"] if f["pages"] == 500]
    seconds = sorted(max(1, round(f["seconds"])) for f in long)
    return {
        "sentence": f"On {total:,} test files it called {alarms or 'no'} correct file{'s' * (alarms != 1)} broken.",
        "accuracy": table(head, [
            row("Labelled files", corpus["all"]), row("Labelled files, with `--expect`", corpus["with_text"]),
            row("New words", fresh["all"]), row("New words, with `--expect`", fresh["with_text"]),
            row("Other fonts", other["all"]), row("Other fonts, with `--expect`", other["with_text"])]),
        "first": table(head, [row("New words, first run", first["fresh"]["all"]), row("New words, now", fresh["all"]),
                              row("With `--expect`, first run", first["fresh"]["with_text"]),
                              row("With `--expect`, now", fresh["with_text"])]),
        "ways": table(head, [row(WAYS[n], c) for n, c in fresh["by_way"].items()]),
        "scripts": table(head, [row(n, c) for n, c in fresh["by_script"].items()]),
        "matrix": table(
            ["Script", *[f"{MATRIX[w]} {gallery['versions'][w.split('-')[0]]}" for w in ("fpdf2", "reportlab", "matplotlib")],
             "fpdf2, shaping on", "ReportLab, `shapeStr`"],
            [[s["script"], *[s["verdicts"][w] for w in ("fpdf2", "reportlab", "matplotlib", "fpdf2-shaped", "reportlab-shaped")]]
             for s in gallery["scripts"]]).replace("---:", "---"),
        "text": table(seen[0], [["Drawn wrong", broken["files"], *broken["reads_back"].values()],
                                ["Drawn right", correct["files"], *correct["reads_back"].values()]]),
        "text_sentence": (
            f"Of {broken['files']} files whose letters are drawn wrong, {broken['reads_back']['pdfminer.six']} give back "
            f"exactly the right text with pdfminer.six. Of {correct['files']} files drawn right, "
            f"only {correct['reads_back']['pdfminer.six']} do."),
        "speed": (
            f"a PDF with 500 pages and {long[0]['letters'] / 1e6:.1f} million letters takes {seconds[0]} to {seconds[-1]} seconds, "
            "depending on the library that made it"),
        "speeds": table(["500 pages from", "Seconds"], [[f["library"], str(f["seconds"])] for f in long]),
    }


def quoted() -> list[str]:
    accuracy, text = load("accuracy"), load("text-layer")
    fresh = accuracy["fresh"]["all"]
    total = sum(s["all"]["files"] for s in accuracy.values())
    broken, correct = text["broken"], text["correct"]
    return [
        f"{broken['files']} files with broken text", f"{broken['reads_back']['pdfminer.six']} gave exactly the right text",
        f"Of {correct['files']} files that were drawn right, only {correct['reads_back']['pdfminer.six']} did",
        f"on {total:,} files, it called no correct file broken", f"In {total:,} test files it called no correct file broken",
        f"Of {fresh['files']:,} single words", f"missed {fresh['missed']} broken", f"couldn't check {fresh['unchecked']}"]


def main(check: bool) -> int:
    new, late = blocks(), []
    for name in FILES:
        path = ROOT / name
        if not path.exists():
            continue
        old = path.read_text("utf-8")

        def fill(m: re.Match[str]) -> str:
            text = new[m[2]]
            return f"{m[1]}\n{text}\n{m[4]}" if "\n" in m[3] else f"{m[1]}{text}{m[4]}"

        filled = re.sub(r"(<!-- numbers:(\w+) -->)(.*?)(<!-- /numbers -->)", fill, old, flags=re.DOTALL)
        if filled != old:
            late.append(name)
            if not check:
                path.write_text(filled, "utf-8")
    # The launch notes are for pasting elsewhere, so they have no markers. This looks for the numbers they quote.
    notes = ROOT / "docs" / "launch.md"
    missing = [part for part in quoted() if notes.exists() and part not in notes.read_text("utf-8")]
    if missing:
        print("docs/launch.md should say:", *missing, sep="\n  ")
        return 1
    if late:
        print(f"{', '.join(late)}: {'out of date. Run: python tools/numbers.py' if check else 'updated'}")
    return int(check and bool(late))


if __name__ == "__main__":
    raise SystemExit(main("--check" in sys.argv))

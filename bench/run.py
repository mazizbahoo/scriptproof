"""Measure ScriptProof and write bench/results/*.json.

    python -m bench.run            # everything; the first run also makes about 8,300 files, which takes ten minutes or more
    python -m bench.run accuracy   # or: text-layer, speed

Ends with an error when a correct file is called broken.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parents[1]))

from bench import fresh, other_fonts, speed, text_layer
from tests.corpus.build import ensure
from tests.corpus.fonts import STATIC

RESULTS = Path(__file__).with_name("results")
OUTCOMES = ("right", "false alarm", "false warning", "missed", "unchecked")


def _look(job: tuple[Path, dict[str, Any]]) -> dict[str, Any]:
    from scriptproof.check import Options, check_pdf

    folder, row = job
    options = Options(font_dirs=[STATIC], use_installed=False)
    report = check_pdf(folder / row["file"], options)
    options.expect = row["text"]
    told = check_pdf(folder / row["file"], options)
    wrong = row["expected"] == "broken" or "SP006" in row["codes"]
    return {"way": row["way"], "script": row["script"], "file": row["file"], **fresh.answer(report),
            "outcome": fresh.outcome(report, wrong), "with_text": fresh.outcome(told, wrong)}


def tally(rows: list[dict[str, Any]], by: str) -> dict[str, dict[str, int]]:
    names = list(dict.fromkeys(r[by] for r in rows))
    return {n: count([r for r in rows if r[by] == n]) for n in names}


def count(rows: list[dict[str, Any]], key: str = "outcome") -> dict[str, int]:
    found = Counter(r[key] for r in rows)
    return {"files": len(rows), **{o: found[o] for o in OUTCOMES}}


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "all": count(rows), "with_text": count(rows, "with_text"),
        "by_way": tally(rows, "way"), "by_script": tally(rows, "script"),
        "not_right": [r for r in rows if r["outcome"] in ("missed", "false alarm", "false warning")
                      or r["with_text"] in ("missed", "false alarm", "false warning")]}


def show(title: str, table: dict[str, dict[str, int]]) -> None:
    print(f"\n{title:<20}{'files':>8}" + "".join(f"{o:>15}" for o in OUTCOMES))
    for name, c in table.items():
        print(f"{name:<20}{c['files']:>8}" + "".join(f"{c[o]:>15}" for o in OUTCOMES))


def save(name: str, data: Any) -> None:
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", "utf-8")


def accuracy(corpus: Path, labels: list[dict[str, Any]]) -> bool:
    with ProcessPoolExecutor() as pool:
        known = summary(list(pool.map(_look, [(corpus, r) for r in labels], chunksize=8)))
    new, other = summary(fresh.run()), summary(other_fonts.run())
    save("accuracy", {"corpus": known, "fresh": new, "other": other})
    for name, s in (("Labelled corpus", known), ("New words", new), ("Other fonts", other)):
        show(name, {"without the text": s["all"], "with --expect": s["with_text"]})
        show("  by library", s["by_way"])
        show("  by script", s["by_script"])
    return not any(s[k]["false alarm"] for s in (known, new, other) for k in ("all", "with_text"))


def main(asked: list[str]) -> int:
    asked = asked or ["accuracy", "text-layer", "speed"]
    if unknown := set(asked) - {"accuracy", "text-layer", "speed"}:
        print(f"unknown: {', '.join(unknown)}", file=sys.stderr)
        return 2
    corpus = ensure()
    labels = json.loads((corpus / "labels.json").read_text("utf-8"))
    good = True
    if "accuracy" in asked:
        good = accuracy(corpus, labels)
    if "text-layer" in asked:
        found = text_layer.run(corpus, labels)
        save("text-layer", found)
        print()
        for name, group in found.items():
            for reader, n in group["reads_back"].items():
                print(f"{n} of {group['files']} {name} files give back the exact text with {reader}")
    if "speed" in asked:
        times = speed.run()
        save("speed", times)
        print(f"\nOn {times['computer']}:")
        for f in times["files"]:
            print(f"  {f['library']}, {f['name']}: {f['seconds']} s for {f['letters']:,} letters, {f['verdict']}")
    if not good:
        print("\nA correct file was called broken.", file=sys.stderr)
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

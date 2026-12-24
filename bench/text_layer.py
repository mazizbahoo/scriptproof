"""Does a test that reads the text back notice broken text? Compares extracted text with what was written."""

from __future__ import annotations

import unicodedata
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

READERS = ("pdfminer.six", "PDFium")


def read(path: Path, reader: str) -> str:
    if reader == "pdfminer.six":
        from pdfminer.high_level import extract_text

        return str(extract_text(path))
    import pypdfium2

    return str(pypdfium2.PdfDocument(path)[0].get_textpage().get_text_range())


def same(a: str, b: str) -> bool:
    """Equal after the clean-up a careful test would do: Unicode NFC and one space between words."""
    return " ".join(unicodedata.normalize("NFC", a).split()) == " ".join(unicodedata.normalize("NFC", b).split())


def _look(job: tuple[Path, dict[str, Any]]) -> dict[str, Any]:
    folder, row = job
    return {**row, "reads_back": {r: same(read(folder / row["file"], r), row["text"]) for r in READERS}}


def run(corpus: Path, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Files with a word in a script that needs shaping, from fpdf2 and ReportLab, broken and correct."""
    plain = ("Japanese", "Chinese", "Korean", "Latin")
    ways = ("fpdf2-default", "reportlab-default", "fpdf2-shaped", "reportlab-shaped")
    picked = [(corpus, r) for r in rows if r["way"] in ways and r["script"] not in plain
              and r["expected"] == ("broken" if r["way"].endswith("default") else "ok")]
    with ProcessPoolExecutor() as pool:
        looked = list(pool.map(_look, picked, chunksize=8))
    out = {}
    for name, verdict in (("broken", "broken"), ("correct", "ok")):
        group = [r for r in looked if r["expected"] == verdict]
        out[name] = {"files": len(group), "reads_back": {x: sum(r["reads_back"][x] for r in group) for x in READERS}}
    return out

"""Copy a few files made by programs that aren't on every machine into tests/samples.

    python -m tests.corpus.samples     # needs Chromium, LibreOffice, Cairo and WeasyPrint
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from .build import ensure

SAMPLES = Path(__file__).parents[1] / "samples"
WAYS = ("chromium", "libreoffice", "weasyprint", "cairo-plain")
PICKED = {("Devanagari", "mixed"), ("Tamil", "mixed"), ("Thai", "invoice"), ("Khmer", "invoice"),
          ("Arabic", "number"), ("Nastaliq", "sentence"), ("Hebrew", "finals"), ("Latin", "ligature")}


def main() -> None:
    corpus = ensure()
    rows = [r for r in json.loads((corpus / "labels.json").read_text("utf-8"))
            if r["way"] in WAYS and (r["script"], r["key"]) in PICKED]
    if len(rows) != len(WAYS) * len(PICKED):
        raise SystemExit("some of these programs are missing here; nothing was changed")
    SAMPLES.mkdir(exist_ok=True)
    for old in SAMPLES.glob("*.pdf"):
        old.unlink()
    for r in rows:
        shutil.copy(corpus / r["file"], SAMPLES / r["file"])
    (SAMPLES / "labels.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"{len(rows)} files, {sum(f.stat().st_size for f in SAMPLES.glob('*.*')) // 1024} kB")


if __name__ == "__main__":
    main()

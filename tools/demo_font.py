"""Make the small font that `scriptproof demo` uses: Noto Sans Devanagari with only the letters it needs."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scriptproof.demo import LINES  # noqa: E402
from tests.corpus.fonts import font, original  # noqa: E402

DATA = ROOT / "src/scriptproof/data"


def main() -> None:
    options = subset.Options(layout_features=["*"], hinting=False, name_IDs=["*"], notdef_outline=True)
    f = TTFont(font("NotoSansDevanagari"))
    f["head"].modified = f["head"].created  # the same bytes on every run
    f.recalcTimestamp = False
    cutter = subset.Subsetter(options)
    cutter.populate(text="".join(LINES) + " \u25cc")
    cutter.subset(f)
    f.save(DATA / "demo.ttf")
    shutil.copy(original("NotoSansDevanagari").with_name("OFL.txt"), DATA / "OFL.txt")
    print(f"{DATA / 'demo.ttf'}: {(DATA / 'demo.ttf').stat().st_size} bytes")


if __name__ == "__main__":
    main()

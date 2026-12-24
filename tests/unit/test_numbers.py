"""Every number in the README files comes from a saved measurement."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]


def test_published_numbers_match_the_results() -> None:
    done = subprocess.run([sys.executable, "tools/numbers.py", "--check"], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "<!-- numbers:accuracy -->" in (ROOT / "bench" / "README.md").read_text("utf-8")


def test_no_correct_file_was_called_broken() -> None:
    results = json.loads((ROOT / "bench" / "results" / "accuracy.json").read_text("utf-8"))
    for group in results.values():
        assert group["all"]["false alarm"] == group["with_text"]["false alarm"] == 0
    assert re.search(r"\d", json.dumps(results["fresh"]["all"]))

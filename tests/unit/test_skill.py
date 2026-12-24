"""Every recipe in the skill is taken from the Markdown, run as it stands, and its file is checked."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

import pytest

from scriptproof import __version__
from scriptproof.check import Options, check_pdf
from scriptproof.model import Verdict
from tests.corpus.build import MATPLOTLIB_SHAPES, available
from tests.corpus.fonts import STATIC, fontconfig, original

ROOT = Path(__file__).parents[2]
SKILL = (ROOT / "skill" / "scriptproof" / "SKILL.md").read_text("utf-8")
MODULES = ROOT / "tests" / "corpus" / "javascript" / "node_modules"
_BLOCK = re.compile(r"^## (.+?)$|^```(\w+)\n(.*?)^```$", re.MULTILINE | re.DOTALL)


def _recipes() -> list[tuple[str, str, str]]:
    title, found = "", []
    for heading, language, code in _BLOCK.findall(SKILL):
        title = heading or title
        if language in ("python", "javascript"):
            found.append((title, language, code))
    return found


RECIPES = _recipes()
# The file each recipe makes, and the text that must be on it.
MAKES = {
    "fpdf2": ("fpdf2.pdf", "हिन्दी में रसीद"),
    "ReportLab": ("reportlab.pdf", "हिन्दी में रसीद"),
    "matplotlib": ("matplotlib.pdf", "المبيعات الشهرية"),
    "Pillow": ("pillow.png", ""),
    "HTML to PDF with WeasyPrint": ("weasyprint.pdf", "اردو میں رسید"),
    "HTML to PDF with Chrome": ("chrome.pdf", "தமிழ் ரசீது"),
    "PDFKit (JavaScript)": ("pdfkit.pdf", "हिन्दी में रसीद"),
    "pdf-lib (JavaScript)": ("pdf-lib.pdf", "हिन्दी में रसीद"),
}


def _missing(title: str) -> str | None:
    """What this computer lacks for a recipe."""
    if title == "matplotlib" and not MATPLOTLIB_SHAPES:
        return "this matplotlib doesn't shape text"
    if title.endswith("WeasyPrint") and not available()["weasyprint"]:
        return "WeasyPrint or Pango is not installed"
    if title.endswith("Chrome") and not available()["chromium"]:
        return "Playwright for Node is not installed"
    if title.endswith("(JavaScript)") and not (MODULES.is_dir() and shutil.which("node")):
        return "run npm install in tests/corpus/javascript"
    if title == "Pillow" and not find_spec("PIL"):
        return "Pillow is not installed"
    if title == "Pillow" and not __import__("PIL.features").features.check("raqm"):  # the recipe says so and stops
        return "Pillow needs FriBiDi"
    return None


def test_every_recipe_is_known() -> None:
    assert [title for title, _, _ in RECIPES] == list(MAKES)


@pytest.mark.parametrize(("title", "language", "code"), RECIPES, ids=[r[0] for r in RECIPES])
def test_recipe(title: str, language: str, code: str, corpus: Path, tmp_path: Path) -> None:
    if why := _missing(title):
        pytest.skip(why)
    for name in re.findall(r"\w+-Regular\.ttf", code):
        shutil.copy(STATIC / name, tmp_path)
    script = tmp_path / ("make.py" if language == "python" else "make.cjs")
    script.write_text(code, "utf-8")
    env = {**os.environ, "FONTCONFIG_FILE": str(fontconfig()), "MPLCONFIGDIR": str(tmp_path / "mpl"),
           "NODE_PATH": os.pathsep.join(filter(None, [str(MODULES), os.environ.get("NODE_PATH")]))}
    start = [sys.executable] if language == "python" else ["node"]
    out, text = MAKES[title]
    if out.endswith(".png"):
        start = [sys.executable, "-m", "scriptproof", "run", "--strict"]
    done = subprocess.run([*start, script.name], cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    assert (tmp_path / out).stat().st_size > 500
    if out.endswith(".png"):
        assert done.stderr.startswith("ok") and "1 text looked at" in done.stderr
        return
    report = check_pdf(tmp_path / out, Options(font_dirs=[tmp_path], use_installed=False, expect=text))
    assert (report.verdict, report.findings) == (Verdict.OK, [])
    assert report.checked_runs


def test_chrome_with_a_variable_font_gets_a_useful_answer(corpus: Path, tmp_path: Path) -> None:
    """Chrome stores variable fonts, which Google Fonts serves, as drawings without a name."""
    if why := _missing("HTML to PDF with Chrome"):
        pytest.skip(why)
    (code,) = [code for title, _, code in RECIPES if title.endswith("Chrome")]
    shutil.copy(original("NotoSansTamil"), tmp_path / "NotoSansTamil-Regular.ttf")
    (tmp_path / "make.cjs").write_text(code, "utf-8")
    subprocess.run(["node", "make.cjs"], cwd=tmp_path, check=True, capture_output=True)
    report = check_pdf(tmp_path / "chrome.pdf", Options(font_dirs=[STATIC], use_installed=False))
    assert report.verdict is Verdict.UNCHECKED
    (finding,) = report.findings
    assert "  " not in finding.message and "static" in finding.fix and "wght" in finding.fix


def test_plugin_files_fit_together() -> None:
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text("utf-8"))
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text("utf-8"))
    assert plugin["name"] == market["plugins"][0]["name"] == "scriptproof"
    assert plugin["version"] == __version__
    assert (ROOT / plugin["skills"] / "scriptproof" / "SKILL.md").is_file()


def test_hook_settings_run_the_hook() -> None:
    (example,) = re.findall(r"^```json\n(.*?)^```$", SKILL, re.MULTILINE | re.DOTALL)
    for settings in (json.loads(example), json.loads((ROOT / "hooks" / "hooks.json").read_text("utf-8"))):
        (entry,) = settings["hooks"]["PostToolUse"]
        assert entry["matcher"] == "Bash"
        assert "scriptproof hook" in entry["hooks"][0]["command"]


@pytest.mark.skipif(not shutil.which("sh"), reason="needs a shell")
def test_the_plugin_hook_does_nothing_without_scriptproof(tmp_path: Path) -> None:
    settings = json.loads((ROOT / "hooks" / "hooks.json").read_text("utf-8"))
    command = settings["hooks"]["PostToolUse"][0]["hooks"][0]["command"]
    done = subprocess.run([shutil.which("sh") or "sh", "-c", command], input="{}", capture_output=True, text=True,
                          env={"PATH": str(tmp_path)})
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")

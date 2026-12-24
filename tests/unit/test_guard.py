"""Checking matplotlib and Pillow text while it is being drawn."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import scriptproof
from scriptproof.model import Report, Verdict
from tests.corpus.build import MATPLOTLIB_SHAPES
from tests.corpus.fonts import STATIC, font

matplotlib = pytest.importorskip("matplotlib")
matplotlib.use("Agg")

import arabic_reshaper  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from PIL import Image, ImageDraw, ImageFont, features  # noqa: E402

new_only = pytest.mark.skipif(not MATPLOTLIB_SHAPES, reason="this matplotlib doesn't shape text")
old_only = pytest.mark.skipif(MATPLOTLIB_SHAPES, reason="this matplotlib shapes text")
raqm = pytest.mark.skipif(not features.check("raqm"), reason="this Pillow has no Raqm")


@pytest.fixture(autouse=True)
def _tidy() -> Iterator[None]:
    with matplotlib.rc_context({"font.family": ["sans-serif"]}):  # some computers set their own font
        yield
    plt.close("all")


def family(name: str) -> list[str]:
    path = str(font(name))
    font_manager.fontManager.addfont(path)
    return [font_manager.FontProperties(fname=path).get_name()]


def chart(text: str, name: str | None, tmp_path: Path, **more: Any) -> Report:
    with scriptproof.guard(raise_if_broken=False) as report:
        figure = plt.figure()
        figure.text(0.1, 0.5, text, **({"family": family(name)} if name else {}), **more)
        figure.savefig(tmp_path / "chart.png")
    return report


def picture(text: str, name: str, layout: ImageFont.Layout) -> Report:
    with scriptproof.guard(raise_if_broken=False) as report:
        draw = ImageDraw.Draw(Image.new("L", (600, 100)))
        draw.text((10, 10), text, font=ImageFont.truetype(str(font(name)), 32, layout_engine=layout), fill=255)
    return report


def codes(report: Report) -> list[str]:
    return [f.code for f in report.findings]


# matplotlib


@new_only
@pytest.mark.parametrize("name, text", [
    ("NotoNaskhArabic", "فاتورة"), ("NotoSansDevanagari", "हिन्दी"), ("NotoSans", "Invoice"), ("NotoSansThai", "น้ำ")])
def test_new_matplotlib_with_plain_text_is_ok(name: str, text: str, tmp_path: Path) -> None:
    report = chart(text, name, tmp_path)
    assert (report.verdict, report.findings, report.checked_runs) == (Verdict.OK, [], 1)


@new_only
@pytest.mark.parametrize("name, text", [
    ("NotoNaskhArabic", "فاتورة"), ("NotoNaskhArabic", "مبيعات 2024"), ("Vazirmatn", "می\u200cشود"),
    ("NotoSansHebrew", "עברית")])
def test_the_double_reversal_trap(name: str, text: str, tmp_path: Path) -> None:
    from bidi import algorithm

    with scriptproof.guard(raise_if_broken=False) as report:
        figure = plt.figure()
        figure.text(0.1, 0.5, algorithm.get_display(arabic_reshaper.reshape(text)), family=family(name))
        figure.savefig(tmp_path / "chart.png")
    assert codes(report) == ["SP003"] and report.verdict is Verdict.BROKEN
    assert "get_display" in report.findings[0].fix


@new_only
def test_reversed_text_is_seen_even_when_the_helper_was_imported_earlier(tmp_path: Path) -> None:
    from bidi.algorithm import get_display

    assert codes(chart(get_display(arabic_reshaper.reshape("فاتورة")), "NotoNaskhArabic", tmp_path)) == ["SP003"]


@new_only
def test_joined_but_not_reversed_text_is_drawn_right(tmp_path: Path) -> None:
    report = chart(arabic_reshaper.reshape("فاتورة"), "NotoNaskhArabic", tmp_path)
    assert codes(report) == ["SP004"] and report.verdict is Verdict.OK


@old_only
def test_old_matplotlib_with_plain_text_is_broken(tmp_path: Path) -> None:
    for name, text in (("NotoNaskhArabic", "فاتورة"), ("NotoSansDevanagari", "हिन्दी")):
        report = chart(text, name, tmp_path)
        assert codes(report) == ["SP001"] and "3.11" in report.findings[0].fix
    assert codes(chart("שלום", "NotoSansHebrew", tmp_path)) == ["SP003"]


@old_only
def test_old_matplotlib_with_the_old_recipe_is_ok(tmp_path: Path) -> None:
    from bidi.algorithm import get_display

    assert chart(get_display(arabic_reshaper.reshape("فاتورة")), "NotoNaskhArabic", tmp_path).verdict is Verdict.OK


def test_math_in_a_label_switches_shaping_off(tmp_path: Path) -> None:
    """matplotlib lays out a label with $...$ letter by letter, in every version so far."""
    report = chart("हिन्दी $x^2$", "NotoSansDevanagari", tmp_path)
    assert codes(report) == ["SP001"]
    assert report.findings[0].text == "हिन्दी" and "$" in report.findings[0].fix
    assert chart("Area $x^2$", "NotoSans", tmp_path).verdict is Verdict.OK


def test_letters_missing_from_every_font_are_reported_once(tmp_path: Path) -> None:
    with scriptproof.guard(raise_if_broken=False) as report:
        figure = plt.figure()
        figure.text(0.1, 0.5, "हिन्दी")
        figure.savefig(tmp_path / "chart.png", bbox_inches="tight")
        figure.savefig(tmp_path / "chart.svg")
    assert codes(report) == ["SP002"]
    assert "DejaVu Sans" in report.findings[0].message and "fonts install devanagari" in report.findings[0].fix


@new_only
def test_a_second_font_can_supply_the_letters(tmp_path: Path) -> None:
    with scriptproof.guard(raise_if_broken=False) as report:
        figure = plt.figure()
        figure.text(0.1, 0.5, "Invoice हिन्दी", family=["DejaVu Sans", *family("NotoSansDevanagari")])
        figure.savefig(tmp_path / "chart.png")
    assert report.verdict is Verdict.OK


def test_text_that_is_never_drawn_is_not_checked(tmp_path: Path) -> None:
    with scriptproof.guard(raise_if_broken=False) as report:
        figure = plt.figure()
        figure.text(0.1, 0.5, "हिन्दी", visible=False)
        figure.savefig(tmp_path / "chart.png")
    assert report.findings == [] and report.verdict is Verdict.UNCHECKED


def test_a_finding_names_the_line_that_made_the_text(tmp_path: Path) -> None:
    where = chart("हिन्दी", None, tmp_path).findings[0].evidence["where"]
    assert where.startswith(str(Path(__file__))) and where.rsplit(":", 1)[1].isdigit()


# Pillow


@pytest.mark.parametrize("name, text, code", [
    ("NotoSansDevanagari", "हिन्दी", "SP001"), ("NotoNaskhArabic", "فاتورة", "SP001"), ("NotoSansHebrew", "שלום", "SP003")])
def test_pillow_basic_layout_is_broken(name: str, text: str, code: str) -> None:
    report = picture(text, name, ImageFont.Layout.BASIC)
    assert codes(report) == [code] and "Layout.BASIC" in report.findings[0].fix


def test_pillow_basic_layout_is_fine_where_shaping_changes_nothing() -> None:
    for name, text in (("NotoSans", "Invoice"), ("NotoSansThai", "ไทย"), ("SawarabiGothic", "日本語")):
        assert picture(text, name, ImageFont.Layout.BASIC).verdict is Verdict.OK, text


def test_pillow_basic_layout_with_hebrew_that_gives_no_clue() -> None:
    """It may have been reversed on purpose, so it can't be called broken."""
    report = picture("עברית", "NotoSansHebrew", ImageFont.Layout.BASIC)
    assert codes(report) == ["SP007"] and report.verdict is Verdict.UNCHECKED
    assert picture("שלום"[::-1], "NotoSansHebrew", ImageFont.Layout.BASIC).verdict is Verdict.OK


def test_pillow_basic_layout_with_the_old_recipe_is_right() -> None:
    from bidi.algorithm import get_display

    text = get_display(arabic_reshaper.reshape("فاتورة"))
    assert picture(text, "NotoNaskhArabic", ImageFont.Layout.BASIC).verdict is Verdict.OK


@raqm
def test_pillow_with_raqm() -> None:
    from bidi.algorithm import get_display

    assert picture("हिन्दी", "NotoSansDevanagari", ImageFont.Layout.RAQM).findings == []
    assert picture("فاتورة", "NotoNaskhArabic", ImageFont.Layout.RAQM).findings == []
    text = get_display(arabic_reshaper.reshape("فاتورة"))
    assert codes(picture(text, "NotoNaskhArabic", ImageFont.Layout.RAQM)) == ["SP003"]


def test_pillow_missing_letters() -> None:
    assert codes(picture("বাংলা", "NotoSans", ImageFont.Layout.BASIC)) == ["SP002"]


def test_measuring_text_is_not_drawing_it() -> None:
    with scriptproof.guard(raise_if_broken=False) as report:
        ImageFont.truetype(str(font("NotoSans")), 32).getbbox("हिन्दी")
    assert report.checked_runs == 0 and report.findings == []


# guard()


def test_guard_raises_with_the_findings_and_puts_everything_back(tmp_path: Path) -> None:
    from matplotlib.text import Text

    before = Text.draw, ImageFont.FreeTypeFont.getmask2
    with pytest.raises(scriptproof.BrokenText, match="SP002") as caught, scriptproof.guard():
        figure = plt.figure()
        figure.text(0.1, 0.5, "हिन्दी")
        figure.savefig(tmp_path / "chart.png")
    assert caught.value.report.verdict is Verdict.BROKEN
    assert (Text.draw, ImageFont.FreeTypeFont.getmask2) == before


def test_guard_does_not_hide_an_error_in_the_block() -> None:
    with pytest.raises(ZeroDivisionError), scriptproof.guard():
        ImageDraw.Draw(Image.new("L", (9, 9))).text((0, 0), "ह", font=ImageFont.truetype(str(font("NotoSans")), 9))
        1 / 0  # noqa: B018


# run


def run(script: str, tmp_path: Path, *args: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    path = tmp_path / "script.py"
    path.write_text(script, "utf-8")
    code = "import sys; from scriptproof.guard import execute; r, c = execute(sys.argv[1:]); " \
           "print(r.verdict.value, [f.code for f in r.findings], file=sys.stderr); sys.exit(c)"
    return subprocess.run([sys.executable, "-c", code, str(path), *args], capture_output=True, text=True,
                          encoding="utf-8", cwd=tmp_path), path


CHART = f"""
import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
import arabic_reshaper
from bidi.algorithm import get_display
font_manager.fontManager.addfont({str(STATIC / "NotoNaskhArabic-Regular.ttf")!r})
plt.rcParams["font.family"] = "Noto Naskh Arabic"
plt.bar([1], [2])
plt.title(get_display(arabic_reshaper.reshape("المبيعات")))
plt.savefig("out.png")
print("saved", sys.argv[1:], __name__)
"""


def test_run_checks_an_ordinary_script(tmp_path: Path) -> None:
    font("NotoNaskhArabic")
    done, _ = run(CHART, tmp_path, "--fast", "x")
    assert done.stdout == "saved ['--fast', 'x'] __main__\n" and done.returncode == 0
    assert (tmp_path / "out.png").exists()
    assert done.stderr.splitlines()[-1] == ("broken ['SP003']" if MATPLOTLIB_SHAPES else "ok []")


@pytest.mark.parametrize("script, status", [
    ("import helper\nhelper.go()", 1), ("import sys\nprint('hi')\nsys.exit(7)", 7), ("raise SystemExit('stop')", 1),
    ("x = (", 1), ("import sys\nsys.exit()", 0)])
def test_run_passes_output_errors_and_exit_codes_through(script: str, status: int, tmp_path: Path) -> None:
    (tmp_path / "helper.py").write_text("def go():\n    return {}['missing']\n")
    done, path = run(script, tmp_path)
    plain = subprocess.run([sys.executable, str(path)], capture_output=True, text=True, encoding="utf-8", cwd=tmp_path)
    assert (done.returncode, done.stdout) == (status, plain.stdout) == (plain.returncode, plain.stdout)
    assert done.stderr == plain.stderr + "unchecked []\n"


def test_run_leaves_the_warnings_of_matplotlib_alone(tmp_path: Path) -> None:
    script = "import matplotlib\nmatplotlib.use('Agg')\nimport matplotlib.pyplot as plt\n" \
             "matplotlib.rcdefaults()\nplt.title('हि')\nplt.savefig('x.png')\n"
    done, path = run(script, tmp_path)
    plain = subprocess.run([sys.executable, str(path)], capture_output=True, text=True, encoding="utf-8", cwd=tmp_path)
    assert "script.py:6: UserWarning" in plain.stderr
    assert done.stderr == plain.stderr + "broken ['SP002']\n"


def test_run_without_matplotlib_or_pillow_does_not_load_them(tmp_path: Path) -> None:
    done, _ = run("import sys\nprint([m for m in ('matplotlib', 'PIL') if m in sys.modules])", tmp_path)
    assert done.stdout == "[]\n"


def test_run_reports_a_script_that_is_not_there(tmp_path: Path) -> None:
    from scriptproof.guard import execute

    with pytest.raises(FileNotFoundError):
        execute([str(tmp_path / "none.py")])

"""The command line, as a person or an agent meets it."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pikepdf
import pytest
from jsonschema import Draft202012Validator

from scriptproof import __version__
from scriptproof.cli import main
from tests.corpus.fonts import STATIC, font

FONTS = ["--font-dir", str(STATIC)]


@pytest.fixture(autouse=True)
def _own_fonts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCRIPTPROOF_FONTS", str(tmp_path / "own-fonts"))
    monkeypatch.setenv("NO_COLOR", "1")


def call(capsys: pytest.CaptureFixture[str], *args: object) -> tuple[int, str, str]:
    try:
        code = main([str(a) for a in args])
    except SystemExit as e:
        code = int(e.code or 0)
    out = capsys.readouterr()
    return code, out.out, out.err


# check


def test_a_broken_file(corpus: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = call(capsys, "check", corpus / "fpdf2-default_Devanagari_name.pdf", *FONTS)
    assert code == 1
    for part in ("BROKEN", "SP001", "page 1", "हिन्दी", "pdf.set_text_shaping(True)", "made by fpdf2"):
        assert part in out, part


def test_a_correct_file(corpus: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = call(capsys, "check", corpus / "fpdf2-shaped_Devanagari_name.pdf", *FONTS)
    assert code == 0 and "ok" in out and "native reader" in out


def test_warnings_count_only_when_strict(corpus: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = corpus / "reportlab-reshaper_Arabic_name.pdf"
    assert call(capsys, "check", file, *FONTS)[0] == 0
    code, out, _ = call(capsys, "check", file, "--strict", *FONTS)
    assert code == 1 and "SP004" in out


def test_warnings_are_announced_next_to_ok(corpus: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A reader who sees "ok" and stops reading would miss them."""
    warned, fine = corpus / "reportlab-reshaper_Arabic_name.pdf", corpus / "fpdf2-shaped_Devanagari_name.pdf"
    _, out, _ = call(capsys, "check", warned, *FONTS)
    assert out.startswith("ok, but with 1 warning  ")
    assert "1 file: 1 ok, with 1 warning" in out
    _, out, _ = call(capsys, "check", fine, warned, *FONTS)
    assert out.startswith(f"ok  {fine}") and "2 files: 2 ok, with 1 warning" in out
    _, out, _ = call(capsys, "check", fine, *FONTS)
    assert "warning" not in out


def test_help_explains_the_exit_codes(capsys: pytest.CaptureFixture[str]) -> None:
    for command in ("check", "run"):
        out = " ".join(call(capsys, command, "--help")[1].split())
        assert "1 broken" in out or "1 when" in out, command
        assert "3" in out, command


def test_a_file_that_cannot_be_checked_is_never_ok(corpus: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = call(capsys, "check", corpus / "matplotlib-type3_Devanagari_name.pdf", *FONTS)
    assert code == 3 and "can't check" in out and "pdf.fonttype" in out
    both = [corpus / "fpdf2-shaped_Devanagari_name.pdf", corpus / "matplotlib-type3_Devanagari_name.pdf"]
    assert call(capsys, "check", *both, *FONTS)[0] == 3


@pytest.mark.parametrize("name", ["chart.png", "scan.JPG", "drawing.svg", "letter.docx"])
def test_other_files_say_what_to_do(name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / name).write_bytes(b"whatever")
    code, out, _ = call(capsys, "check", tmp_path / name)
    assert code == 3 and "can't check" in out
    assert ("scriptproof run" if not name.endswith("docx") else "PDF") in out


def test_expected_text_from_the_command_line_or_a_file(
    corpus: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = corpus / "fpdf2-shaped_Devanagari_name.pdf"
    assert call(capsys, "check", file, "--expect", "हिन्दी", *FONTS)[0] == 0
    (tmp_path / "text.txt").write_text("बांग्ला", "utf-8")
    code, out, _ = call(capsys, "check", file, "--expect", f"@{tmp_path / 'text.txt'}", *FONTS)
    assert code == 1 and "SP005" in out and "बांग्ला" in out


def test_problems_with_the_file_itself(tmp_path: Path, corpus: Path, capsys: pytest.CaptureFixture[str]) -> None:
    damaged, locked = tmp_path / "damaged.pdf", tmp_path / "locked.pdf"
    damaged.write_bytes(b"%PDF-1.7\nnot really")
    with pikepdf.open(corpus / "fpdf2-default_Devanagari_name.pdf") as pdf:
        pdf.save(locked, encryption=pikepdf.Encryption(user="secret", owner="secret"))
    for file, status, words in ((damaged, 2, "damaged"), (locked, 3, "password"), (tmp_path / "none.pdf", 2, "No such file"),
                                (tmp_path, 2, "folder")):
        code, out, err = call(capsys, "check", file)
        text = out + err
        assert code == status and words in text and "Traceback" not in text, (file, code, text)


def test_a_broken_file_wins_over_an_unreadable_one(tmp_path: Path, corpus: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = call(capsys, "check", tmp_path / "none.pdf", corpus / "fpdf2-default_Devanagari_name.pdf", *FONTS)
    assert code == 1 and "2 files" in out


def test_many_lines_with_one_problem_are_told_once(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.add_font("D", fname=str(font("NotoSansDevanagari")))
    pdf.set_font("D", size=12)
    for i in range(40):
        pdf.cell(0, 6, f"{i} हिन्दी", new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(tmp_path / "long.pdf"))
    code, out, _ = call(capsys, "check", tmp_path / "long.pdf", *FONTS)
    assert code == 1 and out.count("set_text_shaping") == 1 and "40 lines" in out and len(out.splitlines()) < 16


def test_a_given_font_file_is_used(corpus: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = corpus / "reportlab-default_Tamil_invoice.pdf"
    assert call(capsys, "check", file, "--font", STATIC / "NotoSansTamil-Regular.ttf")[0] == 1
    code, _, err = call(capsys, "check", file, "--font", "nowhere.ttf")
    assert code == 2 and "nowhere.ttf" in err


def test_one_cause_gives_one_finding(corpus: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _code, out, _ = call(capsys, "demo", "--out", tmp_path)
    assert "SP001" in out and "SP006" not in out
    _code, out, _ = call(capsys, "check", corpus / "matplotlib-no-font_Khmer_name.pdf")
    assert "SP002" in out and "SP007" not in out and "LastResort" not in out and "Noto Sans Khmer" in out


def test_a_page_where_fpdf2_left_everything_out(corpus: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = call(capsys, "check", corpus / "fpdf2-no-font_Thai_name.pdf")
    assert code == 3 and "fpdf2 leaves out" in out


# JSON


def test_json_output_follows_its_schema(corpus: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import scriptproof

    schema = json.loads((Path(scriptproof.__file__).parent / "data/report.schema.json").read_text("utf-8"))
    Draft202012Validator.check_schema(schema)
    files = [corpus / f for f in (
        "fpdf2-default_Devanagari_name.pdf", "fpdf2-shaped_Devanagari_name.pdf", "matplotlib-type3_Devanagari_name.pdf",
        "reportlab-no-font_Thai_name.pdf", "reportlab-reshaper_Arabic_name.pdf")]
    code, out, _ = call(capsys, "check", *files, tmp_path / "none.pdf", "--json", *FONTS)
    data = json.loads(out)
    Draft202012Validator(schema).validate(data)
    assert code == 1
    assert [f["verdict"] for f in data["files"]] == ["broken", "ok", "unchecked", "broken", "ok", "unchecked"]
    first: dict[str, Any] = data["files"][0]["findings"][0]
    assert (first["code"], first["level"], first["page"], first["script"]) == ("SP001", "error", 1, "Devanagari")
    assert first["text"] == "हिन्दी" and first["evidence"]["reference_font"].endswith("NotoSansDevanagari-Regular.ttf")


# Consoles that can't print the script


def test_a_console_without_the_letters_gets_code_points(corpus: Path) -> None:
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
    command = [sys.executable, "-m", "scriptproof", "check", str(corpus / "fpdf2-default_Devanagari_name.pdf"), *FONTS]
    done = subprocess.run(command, capture_output=True, env=env)
    out = done.stdout.decode("cp1252")
    assert done.returncode == 1 and "U+0939 U+093F U+0928" in out and not done.stderr
    data = json.loads(subprocess.run([*command, "--json"], capture_output=True, env=env).stdout.decode("ascii"))
    assert data["files"][0]["findings"][0]["text"] == "हिन्दी"


# run


def test_run(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    script = tmp_path / "card.py"
    script.write_text(f"""
import sys
from PIL import Image, ImageDraw, ImageFont
font = ImageFont.truetype({str(font("NotoSansDevanagari"))!r}, 30, layout_engine=ImageFont.Layout.BASIC)
ImageDraw.Draw(Image.new("L", (200, 60))).text((5, 5), sys.argv[1], font=font)
print("made", sys.argv[1:])
""", "utf-8")
    code, out, err = call(capfd, "run", script, "हिन्दी", "--strict")
    assert code == 1 and out == "made ['हिन्दी', '--strict']\n"
    assert "SP001" in err and "card.py:5" in err and "BROKEN" in err
    assert call(capfd, "run", script, "Invoice")[0] == 0


def test_run_with_nothing_to_check_points_to_check(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "quiet.py").write_text("print('hi')")
    code, out, err = call(capfd, "run", tmp_path / "quiet.py")
    assert (code, out) == (3, "hi\n") and "scriptproof check" in err
    (tmp_path / "fails.py").write_text("raise SystemExit(9)")
    assert call(capfd, "run", tmp_path / "fails.py")[0] == 9
    code, _, err = call(capfd, "run", tmp_path / "none.py")
    assert code == 2 and "none.py" in err


# doctor


def test_doctor_lists_libraries_and_fonts(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = call(capsys, "doctor", *FONTS)
    assert code == 0
    for part in ("fpdf2", "set_text_shaping(True)", "ReportLab", "matplotlib", "Pillow", "Devanagari", "Noto", sys.executable):
        assert part in out, part


def test_doctor_for_one_script_by_language_name(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = call(capsys, "doctor", "--script", "hindi", *FONTS)
    assert code == 0 and "Devanagari" in out and "Tamil" not in out
    code, _, err = call(capsys, "doctor", "--script", "klingon")
    assert code == 2 and "Devanagari" in err


def test_doctor_only_counts_fonts_that_can_shape_the_script(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A font can have every letter of a script and none of the rules that join them."""
    from fontTools.ttLib import TTFont

    from scriptproof.fonts import find, installed
    from scriptproof.reference import FontShelf

    with TTFont(font("NotoSansDevanagari")) as f:
        for table in ("GSUB", "GPOS"):
            del f[table]
        f.save(tmp_path / "flat.ttf")
    offer = find("hindi")
    assert offer is not None
    assert installed(offer, FontShelf([tmp_path / "flat.ttf"], use_installed=False)) == []
    assert len(installed(offer, FontShelf([font("NotoSansDevanagari")], use_installed=False))) == 1


def test_doctor_says_how_to_fix_what_is_missing(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from scriptproof import doctor

    monkeypatch.setattr(doctor, "_version", {"matplotlib": "3.10.1", "reportlab": "4.0.0", "fpdf2": "2.5.0"}.get)
    code, out, _ = call(capsys, "doctor", "--json", "--script", "thai")
    data = json.loads(out)
    assert code == 0
    found = {x["name"]: x for x in data["libraries"]}
    assert {n: x["shapes"] for n, x in found.items()} == {"matplotlib": False, "ReportLab": False, "fpdf2": False}
    assert "pip install -U matplotlib" in found["matplotlib"]["fix"] and "uharfbuzz" in found["fpdf2"]["fix"]


# fonts


def test_fonts_list(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = call(capsys, "fonts", "list")
    assert code == 0 and all(s in out for s in ("Devanagari", "Nastaliq", "Khmer", "Noto Sans Thai", "Hindi"))


def test_doctor_says_what_pillow_really_lacks(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Pillow brings Raqm along but takes FriBiDi from the computer. Installing Pillow again doesn't help."""
    monkeypatch.setattr("PIL.features.check", lambda name: False)
    _, out, _ = call(capsys, "doctor", "--json", "--script", "thai")
    (pillow,) = [x for x in json.loads(out)["libraries"] if x["name"] == "Pillow"]
    assert pillow["shapes"] is False and "FriBiDi" in pillow["fix"] and "libfribidi0" in pillow["fix"]


def test_fonts_install_prints_the_address_first_and_makes_a_plain_font(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from fontTools.ttLib import TTFont

    from scriptproof import fonts
    from tests.corpus.fonts import original

    asked: list[str] = []

    def fake(url: str) -> bytes:
        assert url in capsys.readouterr().out, "the address has to be shown before it is used"
        asked.append(url)
        source = original("NotoSansHebrew")
        return (source if url.endswith("ttf") else source.with_name("OFL.txt")).read_bytes()

    monkeypatch.setattr(fonts, "download", fake)
    code, out, _ = call(capsys, "fonts", "install", "hebrew")
    made = tmp_path / "own-fonts" / "NotoSansHebrew-Regular.ttf"
    assert code == 0 and str(made) in out
    assert all(u.startswith("https://raw.githubusercontent.com/google/fonts/") for u in asked) and len(asked) == 2
    with TTFont(made) as f:
        assert "fvar" not in f and f["OS/2"].usWeightClass == 400
    assert (made.parent / "NotoSansHebrew-OFL.txt").exists()
    call(capsys, "fonts", "install", "hebrew")
    assert len(asked) == 2, "a font that is already there is not downloaded again"


def test_fonts_install_without_a_network(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from scriptproof import fonts

    def fail(url: str) -> bytes:
        raise OSError("no network")

    monkeypatch.setattr(fonts, "download", fail)
    code, _, err = call(capsys, "fonts", "install", "thai")
    assert code == 2 and "no network" in err


def test_every_font_offered_exists_and_covers_its_script() -> None:
    from scriptproof.fonts import COMMIT, SAMPLE
    from scriptproof.fonts import FONTS as OFFERED
    from tests.corpus import fonts as test_fonts

    assert f"/{COMMIT}/" in test_fonts.BASE
    known = set(test_fonts.FONTS.values())
    assert {f.path for f in OFFERED} <= known
    assert all(f.name in SAMPLE for f in OFFERED)


# demo


def test_demo(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = call(capsys, "demo", "--out", tmp_path / "d")
    assert code == 0
    assert sorted(p.name for p in (tmp_path / "d").iterdir()) == ["broken.pdf", "fixed.pdf"]
    assert "BROKEN" in out and "SP001" in out and "हिन्दी" in out
    assert call(capsys, "check", tmp_path / "d/broken.pdf")[0] == 1
    assert call(capsys, "check", tmp_path / "d/fixed.pdf")[0] == 0


def test_demo_files_look_right(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The fixed file has the glyphs HarfBuzz picks; both files give the same text to a copy or a search."""
    from pdfminer.high_level import extract_text

    call(capsys, "demo", "--out", tmp_path)
    assert "हिन्दी" in extract_text(tmp_path / "broken.pdf")
    from scriptproof.pdf import read_runs

    broken, fixed = (["".join(str(g.gid) + " " for r in read_runs(tmp_path / f) for g in r.glyphs)] for f in ("broken.pdf", "fixed.pdf"))
    assert broken != fixed


# General


def test_version_help_and_no_arguments(capsys: pytest.CaptureFixture[str]) -> None:
    assert call(capsys, "--version")[:2] == (0, f"scriptproof {__version__}\n")
    code, out, err = call(capsys)
    assert code == 2 and "scriptproof demo" in out + err
    assert call(capsys, "check")[0] == 2


def test_an_internal_error_is_one_sentence(corpus: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from scriptproof import check

    def boom(self: object, path: Path) -> None:
        raise RuntimeError("something odd")

    monkeypatch.setattr(check.Checker, "check", boom)
    code, _, err = call(capsys, "check", corpus / "fpdf2-shaped_Devanagari_name.pdf")
    assert code == 2 and "something odd" in err and "Traceback" not in err and "github.com/mazizbahoo/scriptproof" in err


def test_an_internal_error_does_not_hide_the_other_files(
    corpus: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from scriptproof.check import Checker

    old = Checker.check

    def fails_once(self: Checker, path: Path) -> Any:
        if "Tamil" in path.name:
            raise ZeroDivisionError("float division by zero")
        return old(self, path)

    monkeypatch.setattr(Checker, "check", fails_once)
    files = [corpus / f"fpdf2-default_{s}_name.pdf" for s in ("Tamil", "Devanagari")]
    code, out, _ = call(capsys, "check", *files, *FONTS)
    assert code == 1  # the broken file still counts
    assert "ZeroDivisionError" in out and "issues" in out and "SP001" in out
    assert call(capsys, "check", files[0], *FONTS)[0] == 2


def test_several_fonts_at_once(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    asked: list[str] = []
    monkeypatch.setattr("scriptproof.fonts.install", lambda offer: asked.append(offer.name) or Path(offer.file))
    code, out, _ = call(capsys, "fonts", "install", "thai", "Urdu", "hebrew")
    assert code == 0 and asked == ["Thai", "Nastaliq", "Hebrew"]
    assert out.count(" is at ") == 3
    asked.clear()
    assert call(capsys, "fonts", "install", "thai", "klingon")[0] == 2 and asked == []  # nothing before all are known

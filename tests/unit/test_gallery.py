"""`scriptproof gallery`: the same word from each library, broken next to fixed."""

from __future__ import annotations

import json
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from scriptproof.cli import main
from scriptproof.gallery import WAYS, WORDS
from tests.corpus.build import MATPLOTLIB_SHAPES
from tests.corpus.fonts import STATIC, font
from tests.corpus.strings import WORDS as CORPUS_WORDS

ROOT = Path(__file__).parents[2]
CJK = {"Japanese", "Chinese", "Korean"}


@pytest.fixture(scope="module")
def gallery(tmp_path_factory: pytest.TempPathFactory, corpus: Path) -> tuple[Path, dict[str, Any]]:
    out = tmp_path_factory.mktemp("gallery")
    assert main(["gallery", "--out", str(out), "--font-dir", str(STATIC)]) == 0
    return out, json.loads((out / "gallery.json").read_text("utf-8"))


def test_every_script_of_the_corpus_is_in_it(gallery: tuple[Path, dict[str, Any]]) -> None:
    _, data = gallery
    assert [s["script"] for s in data["scripts"]] == [w.script for w in WORDS]
    assert {w.script for w in WORDS} == {w.script for w in CORPUS_WORDS} - {"Latin"}
    for s in data["scripts"]:
        assert [d["way"] for d in s["drawn"]] == list(WAYS)


def test_verdicts(gallery: tuple[Path, dict[str, Any]]) -> None:
    _, data = gallery
    for s in data["scripts"]:
        verdicts = {d["way"]: d["verdict"] for d in s["drawn"]}
        plain = "ok" if s["script"] in CJK else "broken"
        wanted = {"fpdf2": plain, "fpdf2-shaped": "ok", "reportlab": plain, "reportlab-shaped": "ok",
                  "matplotlib": "ok" if MATPLOTLIB_SHAPES else plain}
        assert verdicts == wanted, s["script"]


def test_pictures(gallery: tuple[Path, dict[str, Any]]) -> None:
    """Dark ink on nothing, so that a page can put any color behind it. One height for each script."""
    out, data = gallery
    for s in data["scripts"]:
        sizes = set()
        for d in s["drawn"]:
            image = Image.open(out / d["picture"])
            assert image.mode == "LA"
            assert image.getchannel("A").getextrema() == ((0, 0) if d["blank"] else (0, 255))
            sizes.add(image.height)
        assert len(sizes) == 1
    assert {(s["script"], d["way"]) for s in data["scripts"] for d in s["drawn"] if d["blank"]} >= {
        ("Nastaliq", "fpdf2"), ("Nastaliq", "reportlab")}  # Noto Nastaliq has empty glyphs until text is shaped


def test_the_page_names_every_picture(gallery: tuple[Path, dict[str, Any]]) -> None:
    out, data = gallery
    found: list[dict[str, str | None]] = []

    class Images(HTMLParser):
        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            if tag == "img":
                found.append(dict(attrs))

    Images().feed((out / "index.html").read_text("utf-8"))
    assert len(found) == sum(len(s["drawn"]) for s in data["scripts"])
    for image in found:
        assert image["alt"] and (out / str(image["src"])).is_file()


def test_a_missing_font_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("SCRIPTPROOF_FONTS", str(tmp_path / "none"))
    monkeypatch.setattr("scriptproof.reference.system_folders", list)
    assert main(["gallery", "--out", str(tmp_path / "g"), "--script", "thai"]) == 2
    assert "scriptproof fonts install thai" in capsys.readouterr().err
    assert main(["gallery", "--out", str(tmp_path / "g"), "--font", str(font("NotoSansThai"))]) == 2
    said = capsys.readouterr().err  # all of them, so nobody has to try twenty times
    assert "fonts install devanagari bengali " in said and " korean" in said and "thai" not in said


def test_one_script(tmp_path: Path, corpus: Path) -> None:
    assert main(["gallery", "--out", str(tmp_path), "--script", "Urdu", "--font-dir", str(STATIC)]) == 0
    assert [s["language"] for s in json.loads((tmp_path / "gallery.json").read_text("utf-8"))["scripts"]] == ["Urdu"]


def test_no_script_is_shown_as_reviewed_without_a_name_or_date() -> None:
    rows = [r.split("|")[1:-1] for r in (ROOT / "docs/native-readers.md").read_text("utf-8").splitlines() if "/cards/" in r]
    assert [r[0].strip() for r in rows] == [w.script for w in WORDS]
    for *_, status, by in rows:
        assert status.strip() == "needs review" or by.strip()

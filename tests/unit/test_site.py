"""The website in site/, as it is committed. Built by `python -m tools.site.build`."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

from scriptproof.gallery import WAYS, WORDS

ROOT = Path(__file__).parents[2]
SITE = ROOT / "site"
HOME = "https://mazizbahoo.github.io/scriptproof/"
NODE_MODULES = ROOT / "tests" / "corpus" / "javascript" / "node_modules"


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str, str]] = []
        self.ids: list[str] = []
        self.no_alt = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        found = dict(attrs)
        self.no_alt += tag == "img" and "alt" not in found
        if name := found.get("id"):
            self.ids.append(name)
        self.links += [(tag, k, v) for k in ("src", "href") if (v := found.get(k))]


@pytest.fixture(scope="module")
def page() -> _Page:
    parsed = _Page()
    parsed.feed((SITE / "index.html").read_text("utf-8"))
    return parsed


def test_every_file_is_there_and_the_page_loads_nothing_from_elsewhere(page: _Page) -> None:
    for tag, _, link in page.links:
        if link.startswith("#"):
            assert link[1:] in page.ids
        elif link.startswith("https://"):
            assert tag == "a", link
        else:
            assert not link.startswith("/"), f"{link} breaks when the site is in a folder"
            assert (SITE / link).exists(), link
    assert page.no_alt == 0
    assert len(page.ids) == len(set(page.ids))
    assert "http" not in re.sub(r"/\*.*?\*/", "", (SITE / "style.css").read_text("utf-8"))


def test_the_matrix_and_the_cards_are_complete(page: _Page) -> None:
    pictures = [link for tag, _, link in page.links if tag == "img"]
    for word in WORDS:
        assert f"cards/{word.script.lower()}.png" in pictures
        for way in WAYS:
            assert f"pictures/{word.script.lower()}-{way}.png" in pictures


def test_a_shared_link_shows_four_languages() -> None:
    assert f'{HOME}cards/four.png">' in (SITE / "index.html").read_text("utf-8")
    assert (SITE / "cards/four.png").read_bytes()[16:24] == (1200).to_bytes(4, "big") + (630).to_bytes(4, "big")


def test_the_site_was_built_from_the_present_sources() -> None:
    for name in ("style.css", "site.js", "icon.svg"):
        assert (SITE / name).read_text("utf-8") == (ROOT / "tools" / "site" / name).read_text("utf-8")
    assert "{{" not in (SITE / "index.html").read_text("utf-8")


def test_in_a_browser() -> None:
    """Desktop and phone, light and dark, every language on the proof sheet, from a folder."""
    env = {**os.environ, "NODE_PATH": os.pathsep.join(filter(None, [str(NODE_MODULES), os.environ.get("NODE_PATH", "")]))}
    node = shutil.which("node")
    if not node or subprocess.run([node, "-e", "require('playwright')"], env=env, capture_output=True).returncode:
        pytest.skip("needs Node with Playwright")
    done = subprocess.run([node, str(ROOT / "tests" / "site.cjs"), str(SITE)], env=env, capture_output=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == []

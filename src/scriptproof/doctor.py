"""What the installed libraries can do, and what to change."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from importlib import metadata
from typing import Any

from . import fixes
from .fonts import FONTS, Offer, installed
from .reference import FontShelf


def _version(package: str) -> str | None:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def _at_least(version: str, *wanted: int) -> bool:
    return tuple(int(n) for n in re.findall(r"\d+", version)[: len(wanted)]) >= wanted


def _fpdf2(version: str) -> tuple[bool, str]:
    if not _at_least(version, 2, 7, 5):
        return False, "pip install -U fpdf2 uharfbuzz, then call pdf.set_text_shaping(True) before writing the text."
    if not _version("uharfbuzz"):
        return False, "pip install uharfbuzz, then call pdf.set_text_shaping(True) before writing the text."
    return True, "Off until you call pdf.set_text_shaping(True) on each document. pdf.text() never shapes."


def _reportlab(version: str) -> tuple[bool, str]:
    if not _at_least(version, 4, 4) or not _version("uharfbuzz"):
        return False, "pip install -U reportlab uharfbuzz, then draw shapeStr(text, font, size) in place of the text."
    return True, (
        "Off until you use shapeStr from reportlab.pdfbase.ttfonts: "
        "canvas.drawString(x, y, shapeStr(text, font, size)). In a Paragraph: ParagraphStyle(..., shaping=1)."
    )


def _matplotlib(version: str) -> tuple[bool, str]:
    if not _at_least(version, 3, 11):
        return False, "pip install -U matplotlib (3.11 or newer shapes text; it needs Python 3.11 or newer)."
    return True, "Always on. Pass plain text, without arabic_reshaper or get_display. Labels with $math$ are not shaped."


def _pillow(version: str) -> tuple[bool, str]:
    try:
        from PIL import features

        raqm = bool(features.check("raqm"))
    except ImportError:
        raqm = False
    if not raqm:
        return False, "Pillow needs FriBiDi on this computer to shape text.\n" + fixes.FRIBIDI.rsplit("\n", 1)[0]
    return True, "On, unless the font is loaded with layout_engine=ImageFont.Layout.BASIC."


def _always(_version: str) -> tuple[bool, str]:
    return True, "Always on."


LIBRARIES: tuple[tuple[str, str, Callable[[str], tuple[bool, str]]], ...] = (
    ("fpdf2", "fpdf2", _fpdf2), ("ReportLab", "reportlab", _reportlab), ("matplotlib", "matplotlib", _matplotlib),
    ("Pillow", "Pillow", _pillow), ("WeasyPrint", "weasyprint", _always),
)


def examine(shelf: FontShelf, only: Offer | None = None) -> dict[str, Any]:
    libraries = []
    for name, package, look in LIBRARIES:
        if version := _version(package):
            shapes, advice = look(version)
            libraries.append({"name": name, "version": version, "shapes": shapes, "fix" if not shapes else "note": advice})
    scripts = []
    for offer in (only,) if only else FONTS:
        found = installed(offer, shelf)
        scripts.append({
            "script": offer.name, "used_for": list(offer.used_for),
            "font": found[0][0] if found else None, "path": str(found[0][1]) if found else None,
            "fonts_found": len(found),
            "fix": None if found else f"scriptproof fonts install {offer.name.lower()}",
        })
    return {"python": sys.executable, "libraries": libraries, "scripts": scripts}


def report(result: dict[str, Any]) -> str:
    lines = [f"Python: {result['python']}", ""]
    if result["libraries"]:
        lines.append("Libraries that draw text")
        for x in result["libraries"]:
            lines.append(f"  {x['name']} {x['version']}: {'can shape text' if x['shapes'] else 'CAN NOT SHAPE TEXT'}")
            lines += [f"    {line}" for line in str(x.get("fix") or x.get("note")).splitlines()]
    else:
        lines += [
            "No PDF or chart library is installed for this Python.",
            "To look at a project, run ScriptProof with the project's own Python:",
            "  pip install scriptproof   (or: uv run --with scriptproof scriptproof doctor)",
        ]
    lines += ["", "Fonts"]
    width = max(len(s["script"]) for s in result["scripts"])
    for s in result["scripts"]:
        found = f"{s['font']}  {s['path']}" if s["font"] else f"none found. {s['fix']}"
        lines.append(f"  {s['script']:<{width}}  {found}")
    if not all(x["shapes"] for x in result["libraries"]):
        lines += ["", "Then check a file you made: scriptproof check FILE"]
    lines += ["", fixes.NATIVE_READER]
    return "\n".join(lines)

"""How long long files take, in one process.

The same text from four libraries, because they write it in very different ways: ReportLab puts a whole line in
one command, and Chrome puts every letter in a command of its own.
"""

from __future__ import annotations

import os
import platform
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from tests.corpus.build import available
from tests.corpus.fonts import font

ENGLISH = (
    "The committee met on Tuesday to review the report for the second quarter. Sales in the northern region rose, "
    "while the cost of transport stayed the same. The members asked for a list of suppliers, a new timetable for the "
    "warehouse and a short note about the change in the price of paper. They will meet again in six weeks. "
)
HINDI = "हिन्दी में रसीद और कुल राशि की सूची। बिक्री का विवरण अगले पृष्ठ पर दिया गया है। "


def text(page: int, hindi: bool) -> str:
    return f"{page}. " + (HINDI if hindi else ENGLISH) * 8


def fpdf2(path: Path, pages: int, hindi_every: int, always_shape: bool = False) -> None:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_font("latin", fname=font("NotoSans"))
    pdf.add_font("hindi", fname=font("NotoSansDevanagari"))
    pdf.set_auto_page_break(False)
    for page in range(1, pages + 1):
        pdf.add_page()
        hindi = page % hindi_every == 0
        pdf.set_text_shaping(hindi or always_shape)
        pdf.set_font("hindi" if hindi else "latin", size=10)
        pdf.multi_cell(0, 5, text(page, hindi))
    pdf.output(str(path))


def fpdf2_shaped(path: Path, pages: int, hindi_every: int) -> None:
    fpdf2(path, pages, hindi_every, always_shape=True)


def reportlab(path: Path, pages: int, hindi_every: int) -> None:
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate

    pdfmetrics.registerFont(TTFont("latin", str(font("NotoSans"))))
    pdfmetrics.registerFont(TTFont("hindi", str(font("NotoSansDevanagari"))))
    story: list[Any] = []
    for page in range(1, pages + 1):
        hindi = page % hindi_every == 0
        style = ParagraphStyle("body", fontName="hindi" if hindi else "latin", fontSize=10, leading=14, shaping=1)
        story += [Paragraph(text(page, hindi), style), PageBreak()]
    SimpleDocTemplate(str(path)).build(story)


def chrome(path: Path, pages: int, hindi_every: int) -> None:
    faces = "".join(f"@font-face{{font-family:{name};src:url({font(file).as_uri()})}}"
                    for name, file in (("latin", "NotoSans"), ("hindi", "NotoSansDevanagari")))
    body = "".join(f"<p style='font-family:{'hindi' if page % hindi_every == 0 else 'latin'}'>{text(page, page % hindi_every == 0)}</p>"
                   for page in range(1, pages + 1))
    page = path.with_suffix(".html")
    page.write_text(f"<!doctype html><meta charset=utf-8><style>{faces}p{{font-size:10pt;break-after:page}}</style>{body}", "utf-8")
    subprocess.run(["node", "-e", f"""
        const {{ chromium }} = require('playwright');
        (async () => {{
          const browser = await chromium.launch(), page = await browser.newPage();
          await page.goto({page.as_uri()!r});
          await page.evaluate(() => document.fonts.ready);
          await page.pdf({{ path: {str(path)!r} }});
          await browser.close();
        }})()"""], check=True)


LIBRARIES: dict[str, Callable[[Path, int, int], None]] = {
    "fpdf2": fpdf2, "fpdf2 with shaping": fpdf2_shaped, "ReportLab": reportlab, "Chrome": chrome}


def measure(library: str, name: str, pages: int, hindi_every: int, tmp: Path) -> dict[str, Any]:
    from scriptproof.check import Options, check_pdf
    from scriptproof.pdf import read_runs

    path = tmp / f"{library.replace(' ', '-')}-{pages}-{hindi_every}.pdf"
    LIBRARIES[library](path, pages, hindi_every)
    started = time.perf_counter()
    report = check_pdf(path, Options(fonts=[font("NotoSansDevanagari"), font("NotoSans")], use_installed=False))
    seconds = time.perf_counter() - started
    return {"library": library, "name": name, "pages": pages, "letters": sum(len(r.glyphs) for r in read_runs(path)),
            "seconds": round(seconds, 1), "verdict": report.verdict.value, "findings": len(report.findings)}


def run() -> dict[str, Any]:
    ready = {name: available()["chromium"] if name == "Chrome" else True for name in LIBRARIES}
    with tempfile.TemporaryDirectory() as tmp:
        files = [measure(library, "500 pages, English with every tenth page in Hindi", 500, 10, Path(tmp))
                 for library in LIBRARIES if ready[library]]
        files.append(measure("fpdf2", "100 pages, all in Hindi", 100, 1, Path(tmp)))
    return {"computer": f"{os.cpu_count()} cores, {platform.system()} {platform.machine()}, Python {platform.python_version()}",
            "files": files}

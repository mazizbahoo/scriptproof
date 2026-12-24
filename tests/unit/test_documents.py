"""Whole pages as people make them: paragraphs, tables, headings, prices, dates and phone numbers in several scripts.

The other tests mostly look at single words. Nothing here is drawn wrong, so nothing may be reported.
"""

from __future__ import annotations

import html
from pathlib import Path

import pytest

from scriptproof.check import Options, check_pdf
from tests.corpus.build import available
from tests.corpus.fonts import font

TEXTS = {
    "NotoSans": ("ltr", "The committee met on Tuesday to review the AVATAR report. To pay $1,250.00 by 24/12/2026, call 052-1234567. "),
    "NotoSansDevanagari": ("ltr", "हिन्दी में रसीद और कुल राशि की सूची। कृपया 24/12/2026 तक ₹1,250.00 का भुगतान करें। "),
    "NotoSansThai": ("ltr", "กรุณารอสักครู่ ใบแจ้งหนี้เลขที่ 1024 ยอดรวม 1,250.00 น้ำดื่มที่นี่ "),
    "Amiri": ("rtl", "المبلغ الإجمالي للفاتورة 1,250.00 ريال بتاريخ 24/12/2026 رقم الهاتف 052-1234567 والدفع عبر PayPal أو Visa. "),
    "NotoSansHebrew": ("rtl", "סכום לתשלום 1,250.00 עד תאריך 24/12/2026 טלפון 052-1234567 בכרטיס Visa או PayPal. "),
    "NotoNastaliqUrdu": ("rtl", "کل رقم 1,250 روپے ہے اور ادائیگی 24/12/2026 تک کریں۔ "),
}


def findings(out: Path, expect: str | None = None) -> list[tuple[str, str, str]]:
    options = Options(fonts=[font(n) for n in TEXTS], use_installed=False, expect=expect)
    report = check_pdf(out, options)
    assert report.findings or report.verdict.value == "ok"
    return [(f.code, f.level, f.text) for f in report.findings]


@pytest.mark.parametrize("align", ["L", "J", "C", "R"])
def test_fpdf2_paragraphs(tmp_path: Path, align: str) -> None:
    from fpdf import FPDF

    class Bill(FPDF):
        def footer(self) -> None:
            self.set_y(-15)
            self.set_font("NotoSans", size=9)
            self.cell(0, 10, f"Page {self.page_no()} of {{nb}}, AVA", align="C")

    pdf = Bill()
    pdf.set_text_shaping(True)
    for name in TEXTS:
        pdf.add_font(name, fname=font(name))
        pdf.add_font(name, style="B", fname=font(name))  # for the table's headings
    pdf.add_page()
    for name, (_, text) in TEXTS.items():
        pdf.set_font(name, size=12)
        pdf.multi_cell(0, 12, text * 3, align=align, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("NotoSansDevanagari", size=11)
    with pdf.table(text_align=("LEFT", "RIGHT", "CENTER")) as table:
        for cells in [("विवरण", "राशि", "दिनांक")] * 2 + [("हिन्दी में रसीद", "₹1,250.00", "24/12/2026")] * 3:
            row = table.row()
            for cell in cells:
                row.cell(cell)
    pdf.output(str(tmp_path / "t.pdf"))
    assert findings(tmp_path / "t.pdf") == []


@pytest.mark.parametrize("align", ["start", "justify"])
def test_html_pages(tmp_path: Path, align: str) -> None:
    if not available()["weasyprint"]:
        pytest.skip("WeasyPrint or Pango is not installed")
    from weasyprint import HTML

    faces = "".join(f"@font-face{{font-family:{n};src:url({font(n).as_uri()})}}" for n in TEXTS)
    page = f"<!doctype html><meta charset=utf-8><style>{faces}body{{text-align:{align};line-height:2.4}}h2,th{{font-weight:400}}</style>"
    for name, (way, text) in TEXTS.items():
        short = html.escape(" ".join(text.split()[:3]))
        page += (f"<div dir={way} style='font-family:{name},NotoSans'><h2>{short}</h2><p>{html.escape(text) * 3}</p>"
                 f"<table><tr><th>{short}<td>1,250.00<td>24/12/2026<td>2026-12-24</table><p dir=ltr>Invoice {short} 1,250.00 052,5</div>")
    HTML(string=page).write_pdf(str(tmp_path / "t.pdf"))
    assert findings(tmp_path / "t.pdf") == []
    assert findings(tmp_path / "t.pdf", "\n".join(text for _, text in TEXTS.values())) == []

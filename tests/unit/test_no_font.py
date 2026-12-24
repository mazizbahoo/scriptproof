"""Text that a file draws before it has chosen a font. PDFium and Poppler show nothing for it."""

from __future__ import annotations

from pathlib import Path

import pikepdf
import pytest

from scriptproof.check import check_pdf

N, D = pikepdf.Name, pikepdf.Dictionary
GOOD = b"BT /F1 24 Tf 20 10 Td (Good) Tj ET"


def make(content: bytes, out: Path) -> Path:
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(300, 100))
    page.obj.Resources = D(Font=D(F1=pdf.make_indirect(D(Type=N.Font, Subtype=N.Type1, BaseFont=N.Helvetica))))
    page.obj.Contents = pdf.make_stream(content)
    pdf.save(out)
    return out


@pytest.mark.parametrize("content, verdict, found", [
    (b"BT 20 40 Td (Invoice) Tj ET " + GOOD, "broken", [("SP002", "error")]),
    (b"q BT /F1 24 Tf ET Q BT 20 40 Td (Invoice) Tj ET " + GOOD, "broken", [("SP002", "error")]),  # forgotten after Q
    (b"BT 20 40 Td [(Invoice) 20 (s)] TJ T* (again) Tj ET", "broken", [("SP002", "error")]),
    (b"BT /F9 24 Tf 20 40 Td (Invoice) Tj ET " + GOOD, "unchecked", [("SP007", "info")]),
    (b"BT 20 40 Td ( ) Tj () Tj ET " + GOOD, "ok", []),
    (b"q BT 3 Tr 20 40 Td (unseen) Tj ET Q " + GOOD, "ok", []),
])
def test_text_without_a_font(tmp_path: Path, content: bytes, verdict: str, found: list[tuple[str, str]]) -> None:
    report = check_pdf(make(content, tmp_path / "t.pdf"))
    assert (report.verdict.value, [(f.code, f.level) for f in report.findings]) == (verdict, found)
    assert all(f.page == 1 for f in report.findings)

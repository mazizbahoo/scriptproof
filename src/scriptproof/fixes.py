"""Which program made a file, and what to change in it."""

from __future__ import annotations

import re

from .order import needs_care
from .pdf import FPDF_TAG
from .scripts import is_rtl, needs_shaping, script_name, script_of

LIBRARIES = [
    ("fpdf2", r"fpdf2|py-pdf/fpdf"), ("ReportLab", r"reportlab"), ("matplotlib", r"matplotlib"),
    ("WeasyPrint", r"weasyprint"), ("Chrome", r"skia/pdf"), ("LibreOffice", r"libreoffice|openoffice"),
    ("Cairo", r"cairo"), ("Pillow", r"pillow|\bPIL\b"), ("mPDF", r"mpdf"), ("TCPDF", r"tcpdf"),
    ("Dompdf", r"dompdf"), ("jsPDF", r"jspdf"), ("PDFKit", r"pdfkit"), ("pdf-lib", r"pdf-lib"),
    ("iText", r"itext"), ("PDFBox", r"pdfbox"), ("Word", r"microsoft.*word|word.*microsoft"),
    ("macOS", r"quartz"), ("wkhtmltopdf", r"wkhtmltopdf|\bqt \d"), ("Prince", r"prince"),
    ("LaTeX", r"xdvipdfmx|pdftex|luatex|xetex"), ("Typst", r"typst"),
]
# These write what each glyph is called in the font, so an Arabic "presentation form" in their
# output says nothing about the text they were given.
NAMES_GLYPHS = {"Chrome", "Cairo", "LibreOffice", "WeasyPrint", "macOS", "Word", "LaTeX", "Typst", "Prince"}


def library(producer: str | None, creator: str | None = None, font_names: list[str] | None = None) -> str | None:
    """The program that made a file, from its Producer and Creator fields."""
    for text in (producer, creator):
        for name, pattern in LIBRARIES:
            if text and re.search(pattern, text, re.IGNORECASE):
                return name
    if any(n.startswith(FPDF_TAG) for n in font_names or []):
        return "fpdf2"
    return None


def not_shaped(script: str, empty: bool = False) -> str:
    """`empty`: the font has no drawing for most letters until shaping picks one of their forms."""
    if not needs_shaping(script):
        return f"The accents in this {script_name(script)} text were drawn as characters of their own, not on their letters."
    if empty:
        harm = "This font keeps its letters empty until they are shaped, so almost nothing is on the page but loose dots and marks."
    elif is_rtl(script):
        harm = "Its letters stand apart where they should join."
    elif script in ("Thai", "Laoo"):
        harm = "Its vowel and tone marks collide or float away from their letters."
    else:
        harm = "Vowel signs stand in the wrong place and joined letters come apart."
    return f"This {script_name(script)} text was drawn one character at a time, without text shaping. {harm}"


def backwards(script: str) -> str:
    return f"This {script_name(script)} text runs from left to right, so every word reads backwards."


def words_turned(script: str) -> str:
    return f"Each {script_name(script)} word is drawn well, but the words follow each other in the wrong order, from left to right."


def numbers_turned(script: str, drawn: str, meant: str, sure: bool = True) -> str:
    text = f"The numbers and Latin words in this {script_name(script)} text"
    return (
        f"{text} run backwards: {drawn} should be {meant}. They read from left to right even in a right-to-left line."
        if sure else f"{text} may run backwards: {drawn} looks like {meant} turned around.")


def letters_apart(script: str) -> str:
    return (
        f"The letters of this {script_name(script)} text are pushed apart, "
        "because the file gives some of its glyphs more room than the font does."
    )


def torn(font: str) -> str:
    return (
        f"This text is torn apart. fpdf2 does that after characters that the font {font} lacks. "
        "Those characters are missing from the page."
    )


NO_FONT = (
    "Set the font right before this text. Inside a PDF, a font that was set between saving and restoring the drawing "
    "state, or on the page before, doesn't count any more."
)


def torn_fix() -> str:
    return (
        "Use a font that has every character of the text, or give fpdf2 more fonts to look in: add them with "
        "pdf.add_font and name them in pdf.set_fallback_fonts([...]). A tab counts as a missing character too."
    )


def marks_astray(script: str) -> str:
    return (
        f"The letters are right, but parts of this {script_name(script)} text, such as vowel marks, "
        "are not where the font puts them."
    )


FRIBIDI = (
    "Debian and Ubuntu: apt install libfribidi0\n"
    "macOS: brew install fribidi\n"
    "Windows: put fribidi.dll in a folder on the PATH\n"
    "Then `scriptproof doctor` shows whether Pillow found it."
)
_SHAPE = {
    "fpdf2": (
        "Install uharfbuzz and call pdf.set_text_shaping(True) before writing the text. "
        "Write it with pdf.cell(), because pdf.text() never shapes."),
    "ReportLab": (
        "Install uharfbuzz and pass the text through shapeStr:\n"
        "from reportlab.pdfbase.ttfonts import shapeStr\n"
        "canvas.drawString(x, y, shapeStr(text, font_name, font_size))"
    ),
    "matplotlib": (
        "Pass the plain text to matplotlib 3.11 or newer (pip install -U matplotlib), which shapes it. A label with "
        "$...$ in it is still drawn one character at a time, so keep formulas in a label of their own."
    ),
    "Pillow": (
        "Don't pass layout_engine=ImageFont.Layout.BASIC. If you didn't, Pillow can't find FriBiDi, which it needs "
        "to shape text:\n" + FRIBIDI),
    "Cairo": "Draw the text with Pango (pangocairo) in place of cairo's show_text.",
}
_FROM_CHROME = "print the page as HTML from Chrome, with Playwright or Puppeteer"
_SHAPE["jsPDF"] = f"jsPDF can't shape text. Use PDFKit for scripts written from left to right, or {_FROM_CHROME}."
_NO_LIBRARY = (
    "Use a library that shapes text with HarfBuzz: fpdf2 with set_text_shaping(True), WeasyPrint, "
    "or printing HTML from Chrome."
)


# They shape all text, so telling their users to shape it would help nobody.
ALWAYS_SHAPE = {"WeasyPrint", "Chrome", "LibreOffice", "Word", "macOS", "Prince", "Typst"}
_VOWELS = (
    "\n\nIf that is already on: fpdf2 (seen in 2.9.0) still draws Arabic letters one by one where they carry vowel marks. "
    f"Leave the marks out, use WeasyPrint, or {_FROM_CHROME}."
)


_TURNS_NUMBERS = (
    "shapeStr turns its whole string around, with the numbers and Latin words in it. Draw each of those with a drawString "
    f"call of its own, or make such lines with fpdf2 and set_text_shaping(True), with WeasyPrint, or {_FROM_CHROME}."
)


def numbers_fix(library: str | None) -> str:
    if library == "ReportLab":
        return _TURNS_NUMBERS
    return (
        "Something turned the whole line around, such as text[::-1]. Pass the text as it is typed, and let the library "
        "set the direction. " + shaping_fix(library))


def _starts_in_latin(text: str) -> str | None:
    """A script that needs shaping and comes after other letters in a line that runs from left to right."""
    for line in text.splitlines():
        first = next((script_of(c) for c in line if c.isalpha()), "")
        other = next((s for c in line if needs_shaping(s := script_of(c))), None)
        if other and not needs_shaping(first) and not is_rtl(other):
            return other
    return None


def shaping_fix(library: str | None, text: str = "") -> str:
    if library in ALWAYS_SHAPE:
        return (
            f"{library} shapes text by itself, so look at the font and the settings: try another font, and remove "
            "letter spacing and font features such as liga or calt that are switched off."
        )
    fix = _SHAPE.get(library or "", _NO_LIBRARY)
    if library == "fpdf2" and any("\u064b" <= c <= "\u0655" or c == "\u0670" for c in text):
        fix += _VOWELS
    if library == "fpdf2" and (script := _starts_in_latin(text)):
        fix += (
            "\n\nIf that is already on: multi_cell, write and write_html shape a line in the script of its first letter. "
            f"Name the right one: pdf.set_text_shaping(True, script=\"{script.lower()}\").")
    if library == "ReportLab":
        if needs_care(text):
            fix += "\n\nBut " + _TURNS_NUMBERS
        if not any(is_rtl(script_of(c)) for c in text):
            fix += "\n\nFor a Paragraph, use a style with shaping on: ParagraphStyle(..., shaping=1)."
    return fix


ACCENTS_FIX = 'Turn the text into whole letters first: unicodedata.normalize("NFC", text)'
MIXED_SCRIPTS = (
    "This text went through shapeStr already, but shapeStr goes by the first letters of a string. Give it one script "
    f"at a time. If marks are still out of place, use WeasyPrint, or {_FROM_CHROME}."
)


def direction_fix(library: str | None, turned_twice: bool | None = None, text: str = "") -> str:
    """`turned_twice`: the text was reversed by hand and then again by the library."""
    if turned_twice is None:
        turned_twice = library == "matplotlib"
    if turned_twice:
        which = {"matplotlib": "matplotlib 3.11 and newer", "Pillow": "Pillow with Raqm"}.get(library or "", "The library")
        return (
            f"{which} already joins letters and sets the direction. Pass the plain text, "
            "and remove arabic_reshaper.reshape() and get_display()."
        )
    return shaping_fix(library, text)


def word_order_fix(library: str | None) -> str:
    who = library if library else "The program that made this file"
    return f"{who} sets the words of a line from left to right. To keep the text whole, {_FROM_CHROME}."


def width_fix(library: str | None) -> str:
    if library == "pdf-lib":
        return "Embed the font with pdfDoc.embedFont(bytes, { subset: true }), which writes the right widths."
    return "Make the file with another version or another library. " + _NO_LIBRARY


MATH_FIX = (
    "matplotlib draws a label one character at a time when it contains $...$, even in 3.11. Draw the formula as "
    "a text of its own, or write it with plain characters such as x\u00b2."
)


def is_named(script: str) -> bool:
    """False for signs and marks that belong to no script, such as a currency sign."""
    return script not in ("", "Common", "Inherited", "Unknown")


def missing_glyph_fix(script: str, font: str) -> str:
    from . import fonts

    if script == "Unknown":
        return f"Use a font that covers the text in place of {font}. `scriptproof fonts list` shows one for each script."
    lead = "Choose a font" if font == LAST_RESORT else f"{font or 'The font in use'} doesn't have them. Use a font"
    if not is_named(script):
        return f"{lead} that has these characters, or write them another way."
    if fonts.find(script) is None:
        return f"{lead} with {script} letters. fonts.google.com/noto has one for most scripts."
    return (
        f"{lead} with {script} letters, such as {suggested_font(script)}. "
        f"`scriptproof fonts install {script.lower()}` downloads {'one' if script in SUGGESTED else 'it'}."
    )


LAST_RESORT = "Last Resort"  # draws a box for every letter that no other font has
SUGGESTED = {
    "Arabic": "Noto Naskh Arabic", "Chinese": "Noto Sans SC", "Japanese": "Noto Sans JP", "Korean": "Noto Sans KR",
    "Latin": "Noto Sans", "Cyrillic": "Noto Sans", "Greek": "Noto Sans", "Common": "Noto Sans",
}


def suggested_font(script: str) -> str:
    return SUGGESTED.get(script, f"Noto Sans {script}")


NATIVE_READER = "This checks how letters are drawn, not what they say. It doesn't replace a native reader."
NO_TEXT = (
    "If the text is inside a picture, check it while it is being drawn: scriptproof run your_script.py"
)


def no_text(library: str | None) -> str:
    if library == "fpdf2":
        return (
            "fpdf2 leaves out letters its font lacks. If words are missing from the page, use a font that has them, "
            "and give the text to check: scriptproof check FILE --expect \"...\""
        )
    return NO_TEXT


def marks_fix(library: str | None, script: str = "") -> str:
    if library == "ReportLab":
        # fpdf2 takes Arabic words apart at every vowel mark.
        better = "" if script == "Arab" else "fpdf2 with set_text_shaping(True), "
        return (
            "ReportLab does not place every mark correctly, even with shapeStr. For text with vowel or tone "
            f"marks, use {better}WeasyPrint, or {_FROM_CHROME}."
        )
    return shaping_fix(library)


def hand_joined_fix(library: str | None) -> str:
    if library == "matplotlib":
        return "Remove arabic_reshaper and get_display, and pass the plain text. matplotlib 3.11 and newer joins the letters itself."
    if library == "ReportLab":
        return (
            "If the page looks right, nothing has to change for people who read or print it. If they have to search or copy "
            f"the text, use WeasyPrint, or {_FROM_CHROME}. Moving from arabic_reshaper to "
            "shapeStr may not help: ReportLab stores the letters of some fonts this way even then, and shapeStr turns the "
            "numbers of a mixed line around."
        )
    return "Remove arabic_reshaper and get_display, and let the library shape the plain text. " + shaping_fix(library)


def font_fix(font: str) -> str:
    """`font` is the name inside the PDF, which is often not the name of the file."""
    from . import fonts

    fix = "Point to the font file that was used: scriptproof check FILE --font PATH"
    if (offer := fonts.offered(font)) is not None:
        fix += f"\n\nIf it was {offer.font} from Google Fonts: scriptproof fonts install {offer.name.lower()}"
    return fix


def type3_fix(library: str | None) -> str:
    if library == "matplotlib":
        return 'Set matplotlib.rcParams["pdf.fonttype"] = 42 before saving, then check the new file.'
    if library == "Chrome":
        return (
            "Chrome stores variable fonts and artificial bold this way. Use static font files, such as one from "
            "`scriptproof fonts install`, not one with [wght] in its name. For bold text, such as headings, load a bold "
            "font file too, or set font-weight: normal. Then check the new file.")
    return "Export with TrueType or OpenType fonts, then check the new file."


def expect_fix(library: str | None, script: str, text: str = "", shaped: bool = False) -> str:
    """`shaped`: other text in the file shows that shaping is on."""
    letters = f"{script} letters" if is_named(script) else "these characters"
    if library == "fpdf2":
        if "\u200d" in text:
            return (
                "fpdf2 (seen in 2.9.0) takes words apart at a zero-width joiner, even with set_text_shaping(True). "
                f"For this text, use WeasyPrint, or {_FROM_CHROME}."
            )
        return f"fpdf2 leaves out what its font lacks. Check that the font has {letters}" + (
            "." if shaped or not is_named(script) else ", and call pdf.set_text_shaping(True).")
    return f"Check that the font has {letters}." + (f" {shaping_fix(library, text)}" if is_named(script) else "")

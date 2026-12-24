---
name: scriptproof
description: Use when code makes a PDF, invoice, report, chart or image with text in Hindi, Bengali, Tamil, Telugu, Thai, Khmer, Burmese, Arabic, Urdu, Persian, Hebrew or another non-Latin script, or when such text shows boxes, loose vowel signs, unjoined letters or reversed words. Has working code for each library and checks the result.
---

# Text that is drawn right in every script

Many PDF and chart libraries draw one glyph per character. Hindi, Tamil, Thai, Arabic, Urdu and about thirty other scripts need text shaping first. Without it, vowel signs stand in the wrong place, joined letters come apart or words run backwards. No error is raised, and extracting the text from the PDF usually gives the right words back. So a test that reads the text proves nothing.

## What to do

1. Pick the recipe for the library in use. Use a font that has the letters of the script.
2. Make the file.
3. Check what was drawn:

   ```text
   scriptproof check invoice.pdf
   ```

   For charts and images, check them while they are drawn:

   ```text
   scriptproof run make_chart.py
   ```

4. Exit code 1 means broken: apply the printed fix and make the file again. Exit code 3 means it couldn't be checked, which is not a pass. Say so to the user.

If the command is missing, install it with `uv tool install scriptproof` or `pip install scriptproof`.

Tell the user that this checks how letters are drawn, not what they say. Someone who reads the language should look at the result once.

## Fonts

`scriptproof fonts list` shows a free font for each script. `scriptproof fonts install hindi` downloads one and prints its path. `scriptproof doctor` shows what the installed libraries can do.

The recipes use a font file next to the script. Change the name to the font you have.

## fpdf2

Shaping is off by default. It needs `pip install fpdf2 uharfbuzz`.

```python
from fpdf import FPDF

pdf = FPDF()
pdf.add_page()
pdf.add_font("body", fname="NotoSansDevanagari-Regular.ttf")
pdf.set_font("body", size=24)
pdf.set_text_shaping(True)  # before writing any text
pdf.cell(text="हिन्दी में रसीद")
pdf.output("fpdf2.pdf")
```

fpdf2 leaves out letters that its font lacks, and can tear the next word apart. Give it more fonts to look in with `pdf.set_fallback_fonts([...])`, and pass the text to the check to catch what is still missing: `scriptproof check FILE --expect "..."`.

With shaping on, some text still breaks:

- `pdf.text()` never shapes. Use `cell`, `multi_cell` or `write`.
- `multi_cell`, `write` and `write_html` shape a whole line in the script of its first letter. For a Hindi, Thai or Tamil line that starts with Latin letters, name the script: `pdf.set_text_shaping(True, script="deva")`, or `"thai"`, or `"taml"`.
- fpdf2 splits Arabic words at vowel marks and Sinhala words at a zero-width joiner. Use HTML for those.

## ReportLab

`drawString` doesn't shape plain strings. Wrap each text in `shapeStr`. It needs ReportLab 4.4 or newer and `pip install uharfbuzz`.

```python
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont, shapeStr
from reportlab.pdfgen.canvas import Canvas

pdfmetrics.registerFont(TTFont("body", "NotoSansDevanagari-Regular.ttf"))
canvas = Canvas("reportlab.pdf")
canvas.setFont("body", 24)
canvas.drawString(72, 700, shapeStr("हिन्दी में रसीद", "body", 24))
canvas.save()
```

In a `Paragraph`, turn shaping on in the style: `ParagraphStyle("body", fontName="body", shaping=1)`.

Don't use either for whole lines of Arabic, Urdu or Hebrew. `shapeStr` turns the numbers and Latin words around as well, so 1,250 becomes 052,1, and `Paragraph` sets the words from left to right. Vowel marks can also end up in the wrong place. Use fpdf2 for lines with numbers and HTML for everything else.

## matplotlib

Use 3.11 or newer, which shapes text by itself. Pass the plain text. Remove `arabic_reshaper` and `get_display`: with 3.11 they turn Arabic backwards.

```python
import matplotlib

matplotlib.use("agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

matplotlib.rcParams["pdf.fonttype"] = 42  # keeps real fonts in the PDF, so it can be checked
font_manager.fontManager.addfont("NotoNaskhArabic-Regular.ttf")
name = font_manager.FontProperties(fname="NotoNaskhArabic-Regular.ttf").get_name()
plt.rcParams["font.family"] = [name, "DejaVu Sans"]

fig, ax = plt.subplots()
ax.bar(["يناير", "فبراير"], [3, 5])
ax.set_title("المبيعات الشهرية")
fig.savefig("matplotlib.pdf")
```

A label with `$...$` in it is drawn letter by letter in every version. Keep formulas and words in separate labels.

## Pillow

Pillow shapes text only when it finds the FriBiDi library on the computer, and says nothing when it doesn't. Install it with `apt install libfribidi0` or `brew install fribidi`; on Windows, put `fribidi.dll` on the PATH. Don't pass `layout_engine=ImageFont.Layout.BASIC`.

```python
from PIL import Image, ImageDraw, ImageFont, features

if not features.check("raqm"):
    raise SystemExit("Pillow can't shape text here. Install FriBiDi.")

font = ImageFont.truetype("NotoSansThai-Regular.ttf", 48)
image = Image.new("RGB", (500, 120), "white")
ImageDraw.Draw(image).text((20, 20), "ใบเสร็จรับเงิน", font=font, fill="black")
image.save("pillow.png")
```

A finished picture can't be checked. Run the script with `scriptproof run`.

## HTML to PDF with WeasyPrint

Shapes every script, joins and turns Arabic, and wraps lines. This is the safest choice for whole pages and for right-to-left text.

```python
from pathlib import Path

from weasyprint import HTML

html = """
<html lang="ur" dir="rtl">
<style>
  @font-face { font-family: body; src: url(NotoNastaliqUrdu-Regular.ttf) }
  body { font: 24px body; line-height: 2.2 }
</style>
<p>اردو میں رسید</p>
</html>
"""
HTML(string=html, base_url=str(Path.cwd())).write_pdf("weasyprint.pdf")
```

Nastaliq needs a line height of about 2, or lines run into each other.

## HTML to PDF with Chrome

Shapes every script as well. Works with Playwright or Puppeteer. Use a static font file: Chrome stores variable fonts, such as many from Google Fonts, as drawings, and then the PDF can't be checked. It does the same with bold text when only a regular font is loaded, so load a bold file for headings or set `font-weight: normal`.

```javascript
const { chromium } = require('playwright');
const fs = require('fs');

(async () => {
  const font = fs.readFileSync('NotoSansTamil-Regular.ttf').toString('base64');
  const browser = await chromium.launch();
  const page = await browser.newPage();
  await page.setContent(`
    <html lang="ta">
    <style>
      @font-face { font-family: body; src: url(data:font/ttf;base64,${font}) }
      body { font: 24px body }
    </style>
    <p>தமிழ் ரசீது</p>
    </html>`);
  await page.evaluate(() => document.fonts.ready);
  await page.pdf({ path: 'chrome.pdf' });
  await browser.close();
})();
```

## PDFKit (JavaScript)

Shapes Hindi, Thai and other scripts written from left to right. It sets the words of an Arabic line in the wrong order, so use Chrome for right-to-left text.

```javascript
const PDFDocument = require('pdfkit');
const fs = require('fs');

const doc = new PDFDocument();
doc.pipe(fs.createWriteStream('pdfkit.pdf'));
doc.font('NotoSansDevanagari-Regular.ttf').fontSize(24).text('हिन्दी में रसीद');
doc.end();
```

## pdf-lib (JavaScript)

Embed the font with `subset: true`. Without it, some letters get the wrong width and words are torn apart.

```javascript
globalThis.regeneratorRuntime = require('regenerator-runtime'); // fontkit needs it for Hindi
const { PDFDocument } = require('pdf-lib');
const fontkit = require('@pdf-lib/fontkit');
const fs = require('fs');

(async () => {
  const doc = await PDFDocument.create();
  doc.registerFontkit(fontkit);
  const font = await doc.embedFont(fs.readFileSync('NotoSansDevanagari-Regular.ttf'), { subset: true });
  doc.addPage().drawText('हिन्दी में रसीद', { x: 50, y: 700, size: 24, font });
  fs.writeFileSync('pdf-lib.pdf', await doc.save());
})();
```

## jsPDF (JavaScript)

It can't shape text. Use PDFKit or Chrome for these scripts.

## Check after every command

Claude Code can run the check by itself after each command and hear about broken PDFs. The ScriptProof plugin sets this up. Without the plugin, put this in `.claude/settings.json`:

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Bash",
        "hooks": [{ "type": "command", "command": "scriptproof hook", "timeout": 60 }]
      }
    ]
  }
}
```

The hook looks only at PDFs that the command has just written. It stays silent when they are fine.

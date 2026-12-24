![Hindi, Arabic, Bangla and Urdu words, each drawn twice by the same PDF library. In the top row the letters have come apart or stand in the wrong place. In the bottom row they are right.](https://raw.githubusercontent.com/mazizbahoo/scriptproof/main/site/cards/four.png)

# ScriptProof

**Your PDF broke Hindi, Arabic, Bangla and Urdu, and your tests say it's fine. ScriptProof looks at what was drawn.**

It checks PDFs and charts with text in Hindi, Bengali, Tamil, Thai, Arabic, Urdu, Persian, Hebrew and other scripts. When letters are drawn wrong, it says where, why, and what to change in your code. See [the same word from each library](https://mazizbahoo.github.io/scriptproof/#scripts).

```bash
uvx scriptproof demo
```

That makes a broken and a fixed PDF and checks both. Then check your own:

```bash
uvx scriptproof check invoice.pdf
```

```
BROKEN  invoice.pdf   made by fpdf2

  SP001 error
    page 1: हिन्दी
    This Devanagari text was drawn one character at a time, without text shaping. Vowel signs stand in the wrong place and joined letters come apart.
    Fix: Install uharfbuzz and call pdf.set_text_shaping(True) before writing the text. Write it with pdf.cell(), because pdf.text() never shapes.
```

To keep it, run `uv tool install scriptproof` or `pip install scriptproof`. It needs Python 3.10 or later.

## Why your tests don't notice

In many scripts, letters change shape or place depending on their neighbours. Finding the right shapes is called text shaping. Libraries that skip it raise no error.

A PDF stores text twice: as shapes to draw and as letters to copy. A test that extracts the text reads the letters, and those can be right when the shapes are wrong. The reverse happens too:

<!-- numbers:text -->
|  | Files | Text reads back right with pdfminer.six | Text reads back right with PDFium |
| --- | ---: | ---: | ---: |
| Drawn wrong | 92 | 76 | 64 |
| Drawn right | 106 | 22 | 38 |
<!-- /numbers -->

<!-- numbers:text_sentence -->Of 92 files whose letters are drawn wrong, 76 give back exactly the right text with pdfminer.six. Of 106 files drawn right, only 22 do.<!-- /numbers --> The files come from fpdf2 and ReportLab, and [the script that counts them](bench/text_layer.py) is in this repo.

ScriptProof reads the shapes. It finds each one in the font by its outline, shapes the text again with HarfBuzz, the engine that Chrome and Firefox use, and compares. It reports an error only when it can prove one.

## What it finds

| Code | | |
| --- | --- | --- |
| SP001 | error | The text was drawn without shaping |
| SP002 | error | A letter is missing from the font, so there is a box, a gap or a torn word |
| SP003 | error | Arabic, Urdu, Persian or Hebrew runs backwards, or a number in it does |
| SP004 | warning | Arabic was stored as ready-joined shapes, which makes searching and copying unreliable |
| SP005 | error | The page doesn't show the text you passed with `--expect` |
| SP006 | warning | A vowel or tone mark is in the wrong place. It is an error when wrong widths tear a word apart |
| SP007 | info | It can't check this text, with the reason |

A file is **ok**, **broken** or **can't check**, and “can't check” never counts as ok. The exit code is 0 for ok, 1 if any file is broken and 3 if something couldn't be checked. 2 means wrong usage or a file that can't be read. `run` gives your script's own exit code, unless that is 0.

```bash
scriptproof check out/*.pdf --font-dir fonts/      # fonts the files were made with
scriptproof check bill.pdf --expect "कुल राशि"      # also check that this text is there
scriptproof run chart.py                           # check matplotlib and Pillow while they draw
scriptproof doctor                                 # what your installed libraries can do
scriptproof fonts install urdu hindi               # get free fonts
```

`run` is for charts and images, because a finished picture no longer has any text in it. `--json` is for scripts, and `--strict` turns warnings into errors. `doctor` looks at the Python it runs in, so in a uv project use `uv run --with scriptproof scriptproof doctor`.

Everything runs on your computer. `fonts install` is the only command that uses the network.

## For coding agents

In Claude Code:

```
/plugin install scriptproof --marketplace mazizbahoo/scriptproof
```

The plugin has [recipes](skill/scriptproof/SKILL.md) for fpdf2, ReportLab, matplotlib, Pillow, WeasyPrint, Chrome, PDFKit and pdf-lib, and each one is run by the tests. After every shell command, a hook checks the PDFs that the command just wrote. If one is broken, the agent gets the message above. The hook needs the `scriptproof` command, so install that too.

For another agent, give it `skill/scriptproof/SKILL.md`.

## What each library does

<!-- numbers:matrix -->
| Script | fpdf2 2.9.0 | ReportLab 5.2.0 | matplotlib 3.11.2 | fpdf2, shaping on | ReportLab, `shapeStr` |
| --- | --- | --- | --- | --- | --- |
| Devanagari | Broken | Broken | Right | Right | Right |
| Bengali | Broken | Broken | Right | Right | Right |
| Tamil | Broken | Broken | Right | Right | Right |
| Telugu | Broken | Broken | Right | Right | Right |
| Gujarati | Broken | Broken | Right | Right | Right |
| Gurmukhi | Broken | Broken | Right | Right | Right |
| Malayalam | Broken | Broken | Right | Right | Right |
| Kannada | Broken | Broken | Right | Right | Right |
| Sinhala | Broken | Broken | Right | Right | Right |
| Thai | Broken | Broken | Right | Right | Right |
| Lao | Broken | Broken | Right | Right | Right |
| Khmer | Broken | Broken | Right | Right | Right |
| Myanmar | Broken | Broken | Right | Right | Right |
| Arabic | Broken | Broken | Right | Right | Right |
| Nastaliq | Broken: nothing is drawn | Broken: nothing is drawn | Right | Right | Right |
| Persian | Broken | Broken | Right | Right | Right |
| Hebrew | Broken | Broken | Right | Right | Right |
| Japanese | Right | Right | Right | Right | Right |
| Chinese | Right | Right | Right | Right | Right |
| Korean | Right | Right | Right | Right | Right |
<!-- /numbers -->

These are the verdicts for one word in each script. Whole lines can still go wrong with shaping on: in Arabic, Urdu and Hebrew, `shapeStr` turns numbers around, so 1,250 becomes 052,1. The [recipes](skill/scriptproof/SKILL.md) list the cases like that.

WeasyPrint and Chrome shape every script. matplotlib before 3.11 shapes none, and in 3.11 the old fix with `arabic_reshaper` and `get_display` turns Arabic backwards.

## How often it is right

<!-- numbers:sentence -->On 9,059 test files it called no correct files broken.<!-- /numbers -->

<!-- numbers:accuracy -->
|  | Files | Right | False alarm | Missed | Can't check |
| --- | ---: | ---: | ---: | ---: | ---: |
| Labelled files | 779 | 691 | 0 | 1 | 87 |
| Labelled files, with `--expect` | 779 | 741 | 0 | 0 | 38 |
| New words | 4,200 | 3,929 | 0 | 44 | 227 |
| New words, with `--expect` | 4,200 | 4,157 | 0 | 43 | 0 |
| Other fonts | 4,080 | 3,720 | 0 | 52 | 308 |
| Other fonts, with `--expect` | 4,080 | 4,016 | 0 | 46 | 18 |
<!-- /numbers -->

Most of the missed files have a mark that is off by a hair or a space that is too wide. In most of the unchecked ones, a single Hebrew word doesn't show which way it runs. [`bench/`](bench/README.md) has the method, the results for each script and what was missed. The first run on the new words found ten false alarms with `--expect`, and a later review found more with other fonts. All of them are fixed and in the tests.

Speed: <!-- numbers:speed -->a PDF with 500 pages and 1.2 million letters takes 1 to 11 seconds, depending on the library that made it<!-- /numbers -->.

## Limits

- **It isn't a native reader.** It checks how letters are drawn, not what they say. Only the Urdu picture has been checked by someone who reads the language. The other pictures and the test words still need that. [That list](docs/native-readers.md) is open, and help is welcome.
- **It needs the font**, because most PDFs hold only a cut-down copy without the shaping rules. It looks at `--font`, `--font-dir` and the fonts on your computer. If it can't find the font, it says “can't check”.
- **Type 3 fonts, outlines and scans can't be checked.** Chrome stores variable fonts as Type 3, and so does matplotlib unless you set `pdf.fonttype` to 42.
- **Some mistakes leave no trace.** fpdf2 leaves out letters that its font lacks, and often nothing in the file shows it. PDFKit and ReportLab's `Paragraph` draw each Arabic word well but in the wrong order. One short word can be a broken drawing of one word and a right drawing of another. Pass the text with `--expect` to catch these.
- It ignores marks that are off by less than 8% of the letter size.
- It doesn't check line breaks, spacing or whether the lines of an Urdu page run into each other.

## Related work

- [universal-render](https://github.com/mbs57/universal-render) picks fonts for matplotlib labels in many scripts, and shapes them for older versions.
- [pdf-arabic-fix](https://github.com/abdobostawe97/pdf-arabic-fix) joins and orders Arabic for ReportLab and fpdf2, with paragraphs.
- [pdfnative-mcp](https://github.com/Nizoka/pdfnative-mcp) gives agents a PDF generator with its own shaping.
- [arabic-ready](https://github.com/jubyuhanna-create/arabic-ready) is a skill for Arabic in web pages, PDFs, Word files and charts, with a linter for source code.

Those help you make the file. ScriptProof checks the file, whatever made it. It stands on [HarfBuzz](https://github.com/harfbuzz/harfbuzz), [fontTools](https://github.com/fonttools/fonttools), [pikepdf](https://github.com/pikepdf/pikepdf) and [pdfminer.six](https://github.com/pdfminer/pdfminer.six).

## Adding a script

It takes a font, a few words and labels, and [CONTRIBUTING.md](CONTRIBUTING.md) goes through it. A PDF that gets the wrong verdict is just as useful.

MIT licence, © 2026 Muhammad Aziz Bahoo

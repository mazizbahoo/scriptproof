# Measurements

```bash
pip install -e ".[dev]"
python -m bench.run          # ten minutes or more the first time, about half of that afterwards
python tools/numbers.py      # writes the results into this file and the main README
```

## Accuracy

Cairo needs `pip install pycairo`. Chrome, LibreOffice and Pango are used if they are there. What is missing is left out, and the numbers change.

Three sets of files:

- **Labelled files.** Made for the tests by 18 combinations of library and settings, in 20 languages. The labels are written by hand and checked against pixels (`tests/corpus/`). ScriptProof was built on these.
- **New words.** Twenty month, day, country and language names from Unicode CLDR for each of 21 fonts, drawn by 10 combinations (`bench/fresh.py`). Nobody labels these. Each PDF is rendered with PDFium and compared with the same word drawn by Pillow through HarfBuzz. None of that uses ScriptProof's code.
- **Other fonts.** Names from CLDR, everyday phrases, prices and text with vowel marks in 46 more fonts, such as Amiri, Mukta and Tiro Telugu, measured in the same way (`bench/other_fonts.py`). It was added after a review found Arabic words with vowel marks in Amiri that were called broken and weren't. No native reader has checked the phrases.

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

“Right” means that a file whose picture is wrong got an error or a warning about marks, and that a file whose picture is right got neither. The benchmark fails if a correct file is called broken.

### New words by library

<!-- numbers:ways -->
|  | Files | Right | False alarm | Missed | Can't check |
| --- | ---: | ---: | ---: | ---: | ---: |
| fpdf2, as it comes | 420 | 386 | 0 | 8 | 26 |
| fpdf2, letter by letter | 420 | 386 | 0 | 8 | 26 |
| fpdf2 with shaping | 420 | 400 | 0 | 1 | 19 |
| ReportLab, as it comes | 420 | 386 | 0 | 8 | 26 |
| ReportLab with `shapeStr` | 420 | 396 | 0 | 5 | 19 |
| matplotlib 3.11 | 420 | 399 | 0 | 2 | 19 |
| Cairo `show_text` | 420 | 377 | 0 | 8 | 35 |
| WeasyPrint | 420 | 400 | 0 | 1 | 19 |
| Chrome | 420 | 398 | 0 | 3 | 19 |
| LibreOffice | 420 | 401 | 0 | 0 | 19 |
<!-- /numbers -->

### New words by script

<!-- numbers:scripts -->
|  | Files | Right | False alarm | Missed | Can't check |
| --- | ---: | ---: | ---: | ---: | ---: |
| Arabic | 200 | 200 | 0 | 0 | 0 |
| Bengali | 200 | 196 | 0 | 0 | 4 |
| Chinese | 200 | 200 | 0 | 0 | 0 |
| Devanagari | 200 | 200 | 0 | 0 | 0 |
| Gujarati | 200 | 200 | 0 | 0 | 0 |
| Gurmukhi | 200 | 200 | 0 | 0 | 0 |
| Hebrew | 200 | 19 | 0 | 1 | 180 |
| Japanese | 200 | 200 | 0 | 0 | 0 |
| Kannada | 200 | 200 | 0 | 0 | 0 |
| Khmer | 200 | 166 | 0 | 12 | 22 |
| Korean | 200 | 197 | 0 | 3 | 0 |
| Lao | 200 | 200 | 0 | 0 | 0 |
| Latin | 200 | 199 | 0 | 1 | 0 |
| Malayalam | 200 | 200 | 0 | 0 | 0 |
| Myanmar | 200 | 182 | 0 | 14 | 4 |
| Nastaliq | 200 | 187 | 0 | 4 | 9 |
| Persian | 200 | 200 | 0 | 0 | 0 |
| Sinhala | 200 | 196 | 0 | 0 | 4 |
| Tamil | 200 | 195 | 0 | 1 | 4 |
| Telugu | 200 | 200 | 0 | 0 | 0 |
| Thai | 200 | 192 | 0 | 8 | 0 |
<!-- /numbers -->

Each file holds one word or name, which is the hardest case. In Hebrew, one word drawn backwards often looks like another word drawn right, so the answer is “can't check” unless a final letter such as ם shows the direction. With `--expect` this goes away.

### What the first run found

The new words were drawn after the checker worked on everything else. These are the first results next to the present ones:

<!-- numbers:first -->
|  | Files | Right | False alarm | Missed | Can't check |
| --- | ---: | ---: | ---: | ---: | ---: |
| New words, first run | 4,200 | 3,926 | 0 | 47 | 227 |
| New words, now | 4,200 | 3,929 | 0 | 44 | 227 |
| With `--expect`, first run | 4,200 | 4,146 | 10 | 44 | 0 |
| With `--expect`, now | 4,200 | 4,157 | 0 | 43 | 0 |
<!-- /numbers -->

The ten false alarms with `--expect` were all in Nastaliq, where a tall word was taken for two lines. That is fixed, so the new words are no longer unseen.

### What it misses

The pictures of all missed files were looked at. Among the 44 with new words:

- 34 have a vowel mark or a letter that is off by less than 8% of the letter size. ScriptProof ignores this on purpose.
- 7 have wider spaces, or a long name that wrapped or was cut off at the edge. The letters are right.
- 1 has a hyphen on the other side of a space.
- 2 are real mistakes in Urdu. fpdf2 cuts a word at a vowel mark and shapes both halves by themselves, and ReportLab leaves letters below the line after a mark. With `--expect`, both are found.

Among the 52 in other fonts:

- 26 have a mark that is off by a little.
- 16 have wider spaces, or text that wrapped or was cut off.
- 5 are Urdu words from ReportLab with letters at the wrong height, and 2 are Sinhala words that fpdf2 takes apart at a joiner. With `--expect`, all but one are found.
- 2 are Hebrew words with vowel marks, in which WeasyPrint leaves a gap between two letters. `--expect` doesn't find those.
- 1 is a Tamil word in which ReportLab picks an old-fashioned joined form.

## Does reading the text back find broken files?

No. These are the files from fpdf2 and ReportLab in scripts that need shaping, compared after Unicode normalisation and with spaces evened out.

<!-- numbers:text -->
|  | Files | Text reads back right with pdfminer.six | Text reads back right with PDFium |
| --- | ---: | ---: | ---: |
| Drawn wrong | 92 | 76 | 64 |
| Drawn right | 106 | 22 | 38 |
<!-- /numbers -->

So a test that compares extracted text passes most broken files and fails most correct ones.

## Speed

In one process, <!-- numbers:speed -->a PDF with 500 pages and 1.2 million letters takes 1 to 11 seconds, depending on the library that made it<!-- /numbers -->. Nine of ten pages are in English and one is in Hindi.

<!-- numbers:speeds -->
| 500 pages from | Seconds |
| --- | ---: |
| fpdf2 | 1.7 |
| fpdf2 with shaping | 10.6 |
| ReportLab | 1.0 |
| Chrome | 8.5 |
<!-- /numbers -->

The time goes into commands, not letters. Chrome writes every letter as a command of its own, and fpdf2 with shaping places many letters one by one.

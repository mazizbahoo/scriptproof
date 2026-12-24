# Contributing

## Report a wrong verdict

Send the PDF, the output of `scriptproof check FILE --json`, and the name of the font. If the file is private, a few lines of code that make the same mistake are enough. The worst bug this project can have is a correct file called broken.

## Check a language you read

You don't need to write code. [docs/native-readers.md](docs/native-readers.md) lists what to look at.

## Work on the code

```bash
uv venv && uv pip install -e ".[dev]"     # or: python -m venv .venv, and pip
source .venv/bin/activate
ruff check . && mypy src
pytest -n auto
```

The first test run downloads the test fonts (from github.com/google/fonts) and draws about 800 PDFs. Chrome, LibreOffice, Cairo and Pango are used if they are there. The JavaScript tests need Node:

```bash
cd tests/corpus/javascript && npm ci
```

| Where | What |
| --- | --- |
| `src/scriptproof/pdf.py` | reads which glyphs are drawn where |
| `src/scriptproof/shaping.py` | asks HarfBuzz how the text should look |
| `src/scriptproof/compare.py` | decides whether two drawings are the same |
| `src/scriptproof/check.py` | goes through a file and makes the findings |
| `src/scriptproof/guard.py` | watches matplotlib and Pillow for `run` |
| `src/scriptproof/fixes.py` | every message and every fix |

Rules:

- An error needs proof. If you are not sure, make it a warning, or say that it can't be checked.
- Start with a test that fails.
- Labels never come from ScriptProof's own answers. `python -m tests.corpus.verify_labels` compares them with pixels from another renderer.
- No AGPL or GPL dependencies, and nothing that uses the network during a check.

After a change to how files are judged, run `python -m bench.run` and `python tools/numbers.py`. The benchmark fails if a correct file is called broken. `python -m tools.site.build` draws the website and its pictures again.

## Add a script

1. **Font.** Add a free font (OFL) to `FONTS` in `src/scriptproof/fonts.py`, with a sample word that contains the letters a font must have. Add the same font to `tests/corpus/fonts.py` and run `python -m tests.corpus.fonts`, which downloads it and writes its checksum to `fonts.lock.json`.
2. **Script.** If letters join as in Arabic, or vowel signs move as in Hindi, add the script to the right set in `src/scriptproof/scripts.py`. This only affects the wording and the checks that work without a font.
3. **Words.** Add five or more words to `tests/corpus/strings.py`. Include a joined letter, a vowel sign that moves, and a mark above another mark, if the script has them. Say how each word looks without shaping: `broken`, `marks` or `ok`.
4. **Labels.** Run `python -m tests.corpus.build` and `python -m tests.corpus.verify_labels`. If pixels and label disagree, look at the picture before you change the label.
5. **Gallery.** Add one word with a known meaning to `WORDS` in `src/scriptproof/gallery.py`. Take it from Unicode CLDR if you don't read the language.
6. **Numbers.** Run `python -m bench.run`. It picks 20 more words for the new language from Unicode CLDR, and must show no false alarms.
7. Add a row to `docs/native-readers.md`, and leave it at “needs review” until someone who reads the script has looked.

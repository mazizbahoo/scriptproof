"""The `scriptproof` command."""

from __future__ import annotations

import argparse
import glob
import io
import json
import os
import sys
import unicodedata
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any, TextIO

from . import __version__, fixes
from .check import Checker, Options
from .model import Finding, Report, Verdict
from .pdf import UnreadablePdf

EXIT_OK, EXIT_BROKEN, EXIT_ERROR, EXIT_UNCHECKED = 0, 1, 2, 3
ISSUES = "https://github.com/mazizbahoo/scriptproof/issues"
SHOWN = 3  # example lines for each problem
PICTURES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".svg"}


# Printing


class _Printer:
    """Writes text to a console, with code points for letters the console can't show."""

    def __init__(self, stream: TextIO) -> None:
        self.stream = stream
        self.color = stream.isatty() and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"

    def can_show(self, text: str) -> bool:
        try:
            text.encode(self.stream.encoding or "utf-8")
        except (UnicodeEncodeError, LookupError):
            return False
        return True

    def quote(self, text: str, limit: int = 60) -> str:
        """Text from a file: shortened, and as code points when needed."""
        text = "".join(c for c in text if unicodedata.category(c) != "Cc")
        if not self.can_show(text):
            points = [f"U+{ord(c):04X}" for c in text]
            return " ".join(points[:12]) + (" ..." if len(points) > 12 else "")
        return text if len(text) <= limit else text[:limit].rstrip() + "..."

    def paint(self, text: str, code: str) -> str:
        return f"\x1b[{code}m{text}\x1b[0m" if self.color else text

    def __call__(self, line: str = "") -> None:
        if not self.can_show(line):
            line = line.encode(self.stream.encoding or "ascii", "backslashreplace").decode(self.stream.encoding or "ascii")
        print(line, file=self.stream)


_VERDICTS = {Verdict.OK: ("ok", "32"), Verdict.BROKEN: ("BROKEN", "1;31"), Verdict.UNCHECKED: ("can't check", "33")}


def show(report: Report, out: _Printer) -> None:
    word, color = _VERDICTS[report.verdict]
    if report.verdict is Verdict.OK and (warnings := _warnings([report])):
        word, color = f"{word}, but with {warnings}", _VERDICTS[Verdict.UNCHECKED][1]
    made_by = f"   made by {report.producer}" if report.producer else ""
    out(f"{out.paint(word, color)}  {report.path}{made_by}")
    alike: dict[tuple[str, str, str, str], list[Finding]] = {}
    for f in report.findings:
        alike.setdefault((f.code, f.level, f.message, f.fix), []).append(f)
    for (code, level, message, fix), found in alike.items():
        out()
        count = f", {len(found)} lines" if len(found) > 1 else ""
        out(f"  {out.paint(code, _VERDICTS[Verdict.BROKEN if level == 'error' else Verdict.UNCHECKED][1])} {level}{count}")
        for f in found[:SHOWN]:
            place = f"page {f.page}" if f.page else str(f.evidence.get("where") or "")
            if f.text or place:
                out("    " + ": ".join(x for x in (place, out.quote(f.text)) if x))
        if len(found) > SHOWN:
            out(f"    and {len(found) - SHOWN} more")
        for line in message.splitlines():
            out(f"    {line}")
        for i, part in enumerate(fix.split("\n\n")):  # an empty line ends a code sample
            first, *rest = part.splitlines() or [""]
            out(f"    {'' if i else 'Fix: '}{first}")
            for line in rest:
                out(f"      {line}")


def _warnings(reports: Sequence[Report]) -> str:
    count = sum(f.level == "warning" for r in reports for f in r.findings)
    return f"{count} warning{'s' * (count != 1)}" if count else ""


def _count(reports: Sequence[Report]) -> str:
    parts = []
    for v in Verdict:
        if mine := [r for r in reports if r.verdict is v]:
            warnings = _warnings(mine) if v is Verdict.OK else ""
            parts.append(f"{len(mine)} {_VERDICTS[v][0].lower()}" + (f", with {warnings}" if warnings else ""))
    return f"{len(reports)} file{'s' * (len(reports) != 1)}: " + ", ".join(parts)


def to_json(reports: Sequence[Report], stream: TextIO) -> str:
    data = {"scriptproof": __version__, "files": [
        {**{k: v for k, v in asdict(r).items() if k != "findings"}, "verdict": r.verdict.value,
         "findings": [asdict(f) for f in r.findings]} for r in reports]}
    ascii_only = (stream.encoding or "").lower().replace("-", "") != "utf8"
    return json.dumps(data, ensure_ascii=ascii_only, indent=2, default=str)


# Commands


def _refuse(path: str, message: str, fix: str, **evidence: Any) -> Report:
    return Report(path, None, Verdict.UNCHECKED, [Finding("SP007", "info", None, "", "", message, fix, evidence)])


def _own_fault(e: Exception) -> list[str]:
    return [f"something went wrong here, not in your file: {type(e).__name__}: {e}",
            f"Please report it with the file if you can: {ISSUES}"]


def _look_at(path: Path, checker: Checker) -> Report:
    kind = path.suffix.lower()
    if path.is_file() and kind in PICTURES:
        return _refuse(
            str(path), "A finished picture doesn't say which text and font it was made with.",
            "Check it while it is drawn: scriptproof run your_script.py", reason="picture")
    if path.is_file() and kind in (".doc", ".docx", ".pptx", ".xlsx", ".odt", ".html", ".htm"):
        return _refuse(
            str(path), "This kind of file has no drawn text yet; the program that opens it draws it.",
            "Save it as PDF and check the PDF.", reason="not drawn")
    try:
        return checker.check(path)
    except UnreadablePdf as e:
        fix = {
            "missing": "Check the path.", "encrypted": "Save a copy without a password and check that.",
        }.get(e.reason, "Open it in a PDF viewer. If that fails too, make the file again.")
        message = "This file is damaged. " + str(e)[0].upper() + str(e)[1:] if e.reason == "damaged" else str(e)
        return _refuse(str(path), message[0].upper() + message[1:].rstrip(".") + ".", fix, reason=e.reason)
    except Exception as e:  # the other files still get their answer
        if "SCRIPTPROOF_DEBUG" in os.environ:
            raise
        what, please = _own_fault(e)
        _Printer(sys.stderr)(f"scriptproof: {path}: {what}. {please}")
        return _refuse(str(path), what[0].upper() + what[1:] + ".", please, reason="internal error")


def _status(reports: Sequence[Report], strict: bool) -> int:
    levels = {f.level for r in reports for f in r.findings}
    reasons = {f.evidence.get("reason") for r in reports for f in r.findings}
    if any(r.verdict is Verdict.BROKEN for r in reports) or (strict and "warning" in levels):
        return EXIT_BROKEN
    if reasons & {"missing", "damaged", "internal error"}:
        return EXIT_ERROR
    return EXIT_UNCHECKED if any(r.verdict is Verdict.UNCHECKED for r in reports) else EXIT_OK


def _expected(given: str | None) -> str | None:
    if given is None or not given.startswith("@"):
        return given
    try:
        return Path(given[1:]).read_text("utf-8-sig")
    except (OSError, UnicodeDecodeError) as e:
        raise _Usage(f"--expect {given}: {e}") from e


class _Usage(Exception):
    pass


def _options(a: argparse.Namespace) -> Options:
    for path in (*a.font, *a.font_dir):
        if not path.exists():
            raise _Usage(f"{path}: no such file or folder")
    return Options(fonts=a.font, font_dirs=a.font_dir)


def check(a: argparse.Namespace) -> int:
    options = _options(a)
    options.expect = _expected(a.expect)
    checker = Checker(options)
    out = _Printer(sys.stdout)
    files: list[str] = []
    for given in a.files:
        spread = sorted(glob.glob(given)) if any(c in given for c in "*?") and not Path(given).exists() else []
        files += spread or [given]
    reports = []
    for i, file in enumerate(files):
        report = _look_at(Path(file), checker)
        reports.append(report)
        if not a.json:
            if i:
                out()
            show(report, out)
    if a.json:
        print(to_json(reports, sys.stdout))
    else:
        out()
        out(_count(reports))
        out(fixes.NATIVE_READER)
    return _status(reports, a.strict)


def run(a: argparse.Namespace) -> int:
    from .guard import execute

    if not Path(a.script).is_file():
        raise _Usage(f"{a.script}: no such script")
    report, code = execute([a.script, *a.args])
    out = _Printer(sys.stderr)
    if not report.checked_runs and not report.findings:
        out("scriptproof: this script drew no text with matplotlib or Pillow. "
            "If it made a PDF, check that: scriptproof check FILE.pdf")
    else:
        show(report, out)
        count = report.checked_runs + report.unchecked_runs
        out(f"  {count} text{'s' * (count != 1)} looked at. {fixes.NATIVE_READER}")
    return code or _status([report], a.strict)


def doctor(a: argparse.Namespace) -> int:
    from . import doctor as examiner

    options = _options(a)
    offer = _offer(a.script) if a.script else None
    from .reference import FontShelf

    result = examiner.examine(FontShelf(options.fonts, options.font_dirs), offer)
    if a.json:
        print(json.dumps(result, indent=2))
    else:
        out = _Printer(sys.stdout)
        for line in examiner.report(result).splitlines():
            out(line)
    return EXIT_OK


def _offer(name: str) -> Any:
    from . import fonts

    if (offer := fonts.find(name)) is None:
        raise _Usage(f"{name!r} is not a script ScriptProof knows. It knows {fonts.names()}.")
    return offer


def list_fonts(a: argparse.Namespace) -> int:
    from . import fonts

    out = _Printer(sys.stdout)
    for offer in fonts.FONTS:
        used = f"  ({', '.join(offer.used_for)})" if offer.used_for else ""
        out(f"{offer.name:<11} {offer.font}{used}")
    out()
    out("scriptproof fonts install SCRIPT downloads one from github.com/google/fonts. Nothing else uses the network.")
    return EXIT_OK


def install_font(a: argparse.Namespace) -> int:
    from . import fonts

    for offer in [_offer(name) for name in a.script]:
        try:
            path = fonts.install(offer)
        except OSError as e:
            raise _Usage(f"the font {offer.font} could not be downloaded: {e}") from e
        _Printer(sys.stdout)(f"{offer.font} is at {path}")
    return EXIT_OK


def demo(a: argparse.Namespace) -> int:
    from pdfminer.high_level import extract_text

    from .demo import LINES, make

    out = _Printer(sys.stdout)
    broken, fixed = make(a.out)
    out("Two PDFs with the same Hindi words. Only the way they are drawn differs.")
    out()
    checker = Checker(Options(use_installed=False))
    verdicts = []
    for path in (broken, fixed):
        report = checker.check(path)
        verdicts.append(report.verdict)
        show(report, out)
        out()
    if LINES[0] in extract_text(broken):
        out(f"A test that reads the text back finds {out.quote(LINES[0])} in {broken.name} and passes.")
    out(f"Open both files and compare: {a.out}")
    return EXIT_OK if verdicts == [Verdict.BROKEN, Verdict.OK] else EXIT_ERROR


def gallery(a: argparse.Namespace) -> int:
    from .gallery import WORDS, Missing, build
    from .reference import FontShelf

    options = _options(a)
    offer = _offer(a.script) if a.script else None
    if offer and offer.name not in {w.script for w in WORDS}:
        raise _Usage(f"the gallery has no word in {offer.name}")
    try:
        data = build(a.out, FontShelf(options.fonts, options.font_dirs), offer)
    except Missing as e:
        raise _Usage(str(e)) from e
    drawn = [d["verdict"] for s in data["scripts"] for d in s["drawn"]]
    _Printer(sys.stdout)(f"{len(drawn)} pictures, {drawn.count('broken')} of them broken. Open {a.out / 'index.html'}")
    return EXIT_OK


def hook(a: argparse.Namespace) -> int:
    from .hook import broken_files, read

    try:
        reports = broken_files(read(sys.stdin.buffer.read()))
    except Exception:
        if "SCRIPTPROOF_DEBUG" in os.environ:
            raise
        return EXIT_OK
    if not reports:
        return EXIT_OK
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8")
    out = _Printer(sys.stderr)
    out("ScriptProof looked at the PDF you just made. Some of its text is drawn wrongly, even if it reads "
        "correctly when extracted. Fix the program that made it and run it again.")
    for report in reports:
        out()
        show(report, out)
    return 2  # tells Claude Code to pass stderr to the agent


# Arguments


def _parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(
        prog="scriptproof", description="Find PDFs and charts whose text was drawn wrongly.",
        epilog="First time? Try: scriptproof demo")
    top.add_argument("--version", action="version", version=f"scriptproof {__version__}")
    commands = top.add_subparsers(dest="command", metavar="COMMAND")

    font = argparse.ArgumentParser(add_help=False)
    font.add_argument("--font", type=Path, action="append", default=[], metavar="FILE", help="a font the file was made with")
    font.add_argument("--font-dir", type=Path, action="append", default=[], metavar="FOLDER", help="a folder of fonts")

    p = commands.add_parser(
        "check", parents=[font], help="check PDF files",
        epilog="Exit codes: 0 ok, 1 broken, 2 wrong usage or unreadable file, 3 something could not be checked.")
    p.add_argument("files", nargs="+", metavar="FILE")
    p.add_argument("--expect", metavar="TEXT", help="text that must be drawn correctly, or @file with the text")
    p.add_argument("--json", action="store_true", help="print the result as JSON")
    p.add_argument("--strict", action="store_true", help="count warnings as broken")
    p.set_defaults(do=check)

    p = commands.add_parser(
        "run", help="run a Python script and check the text matplotlib and Pillow draw",
        epilog="The script's output stays as it is, and findings go to stderr. Exit codes: the script's own if it isn't 0. "
               "Otherwise 0 ok, 1 broken, 3 something could not be checked.")
    p.add_argument("--strict", action="store_true", help="count warnings as broken")
    p.add_argument("script", metavar="SCRIPT.py")
    p.add_argument("args", nargs=argparse.REMAINDER, metavar="...", help="arguments for the script")
    p.set_defaults(do=run)

    p = commands.add_parser("doctor", parents=[font], help="show what the installed libraries and fonts can do")
    p.add_argument("--script", metavar="NAME", help="only this script or language, such as Devanagari or Hindi")
    p.add_argument("--json", action="store_true", help="print the result as JSON")
    p.set_defaults(do=doctor)

    p = commands.add_parser("demo", help="make a broken and a fixed PDF and check both")
    p.add_argument("--out", type=Path, default=Path("scriptproof-demo"), metavar="FOLDER")
    p.set_defaults(do=demo)

    p = commands.add_parser(
        "gallery", parents=[font], help="draw a word in every script with each library, broken next to fixed",
        epilog='Needs the libraries it compares: pip install "scriptproof[gallery]"')
    p.add_argument("--out", type=Path, default=Path("scriptproof-gallery"), metavar="FOLDER")
    p.add_argument("--script", metavar="NAME", help="only this script or language")
    p.set_defaults(do=gallery)

    p = commands.add_parser(
        "hook", help="check new PDFs after a coding agent runs a command",
        epilog="Reads a Claude Code PostToolUse payload on stdin. Exits with 2 and prints the findings to stderr "
               "when a PDF written by the command is broken, and with 0 otherwise.")
    p.set_defaults(do=hook)

    p = commands.add_parser("fonts", help="fonts for each script")
    actions = p.add_subparsers(dest="action", metavar="ACTION", required=True)
    actions.add_parser("list", help="show a free font for each script").set_defaults(do=list_fonts)
    q = actions.add_parser("install", help="download the fonts for one or more scripts")
    q.add_argument("script", metavar="SCRIPT", nargs="+")
    q.set_defaults(do=install_font)
    return top


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    a = parser.parse_args(argv)
    if a.command is None:
        parser.print_help(sys.stderr)
        return EXIT_ERROR
    say = _Printer(sys.stderr)
    try:
        code: int = a.do(a)
        return code
    except _Usage as e:
        say(f"scriptproof: {e}")
    except BrokenPipeError:  # the reader, such as `head`, has seen enough
        sys.stdout = open(os.devnull, "w")  # noqa: SIM115
        return EXIT_OK
    except KeyboardInterrupt:
        return 130
    except Exception as e:
        what, please = _own_fault(e)
        say(f"scriptproof: {what}")
        say(please)
        if "SCRIPTPROOF_DEBUG" in os.environ:
            raise
    return EXIT_ERROR

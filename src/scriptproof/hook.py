"""Check the PDFs a coding agent has just made.

Claude Code runs `scriptproof hook` after a tool call and describes the call as JSON on stdin. Exit
code 2 sends what is on stderr back to the agent. Anything unexpected ends quietly with 0, because a
checker must not get in the way of the work.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

MOST_FILES = 20
MOST_SECONDS = 40.0
MOST_ENTRIES = 50_000  # files and folders looked at in the project
SLACK = 15.0  # seconds; Python may start slowly on a busy computer, and file times are not exact
UNKNOWN_DURATION = 60.0
SKIPPED = {"node_modules", "site-packages", "venv", "env", "__pycache__"}
FONT_KINDS = {".ttf", ".otf", ".ttc", ".otc"}
OWN_SAMPLES = re.compile(r"\bscriptproof\s+(demo|gallery)\b")
_NAMED = re.compile(r'"([^"\n]+?\.pdf)"|\'([^\'\n]+?\.pdf)\'|([^\s"\'=()<>|;&,]+?\.pdf)\b', re.IGNORECASE)


def read(data: bytes) -> dict[str, Any]:
    try:
        payload = json.loads(data.decode("utf-8"))
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _texts(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _texts(v)
    elif isinstance(value, list):
        for v in value:
            yield from _texts(v)


def _walk(folder: Path) -> Iterator[Path]:
    seen = 0
    for here, folders, files in os.walk(folder):
        folders[:] = sorted(f for f in folders if not f.startswith(".") and f not in SKIPPED)
        seen += len(folders) + len(files)
        yield from (Path(here, f) for f in files)
        if seen > MOST_ENTRIES:
            return


def fresh_files(payload: dict[str, Any], now: float) -> tuple[list[Path], list[Path]]:
    """The PDFs written during the tool call, newest first, and the fonts in the project."""
    cwd = payload.get("cwd")
    folder = Path(cwd) if isinstance(cwd, str) and os.path.isdir(cwd) else None
    asked = payload.get("tool_input")
    if any(OWN_SAMPLES.search(t) for t in _texts(asked)):
        return [], []
    duration = payload.get("duration_ms")
    since = now - SLACK - (duration / 1000 if isinstance(duration, (int, float)) else UNKNOWN_DURATION)
    named = [
        next(filter(None, m.groups())) for t in _texts([asked, payload.get("tool_response")]) for m in _NAMED.finditer(t)]
    candidates = [(folder / n if folder else Path(n)) for n in named]
    fonts: list[Path] = []
    for path in _walk(folder) if folder else ():
        if path.suffix.lower() == ".pdf":
            candidates.append(path)
        elif path.suffix.lower() in FONT_KINDS:
            fonts.append(path)
    found: dict[Path, float] = {}
    for path in candidates:
        try:
            changed = path.stat().st_mtime
            if changed >= since and path.is_file():
                found.setdefault(path.resolve(), changed)
        except (OSError, ValueError):
            continue
    return sorted(found, key=lambda p: -found[p])[:MOST_FILES], fonts


def broken_files(payload: dict[str, Any]) -> list[Any]:
    """Reports for the new files whose text is broken."""
    started = time.monotonic()
    files, fonts = fresh_files(payload, time.time())
    if not files:
        return []
    from .check import Checker, Options
    from .model import Verdict
    from .pdf import UnreadablePdf

    checker = Checker(Options(fonts=fonts))
    reports = []
    for path in files:
        if time.monotonic() - started > MOST_SECONDS:
            break
        try:
            report = checker.check(path)
        except UnreadablePdf:
            continue
        if report.verdict is Verdict.BROKEN:
            reports.append(report)
    return reports

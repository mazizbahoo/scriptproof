"""`scriptproof hook`: what a coding agent hears after it runs a command."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from scriptproof.cli import main
from tests.corpus.fonts import STATIC

BROKEN = "fpdf2-default_Devanagari_name.pdf"
GOOD = "fpdf2-shaped_Devanagari_name.pdf"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SCRIPTPROOF_FONTS", str(tmp_path / "own-fonts"))
    folder = tmp_path / "project"
    (folder / "assets").mkdir(parents=True)
    shutil.copy(STATIC / "NotoSansDevanagari-Regular.ttf", folder / "assets")
    return folder


def after(cwd: Path, command: str = "python make.py", stdout: str = "", **more: Any) -> dict[str, Any]:
    return {
        "session_id": "s", "transcript_path": "/t.jsonl", "cwd": str(cwd), "permission_mode": "default",
        "hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_use_id": "u", "duration_ms": 900,
        "tool_input": {"command": command, "description": "Make the invoice"},
        "tool_response": {"stdout": stdout, "stderr": "", "interrupted": False, "isImage": False}, **more}


def hook(payload: object, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(data), "utf-8"))
    code = main(["hook"])
    out = capsys.readouterr()
    return code, out.out, out.err


def age(path: Path, seconds: float) -> None:
    then = time.time() - seconds
    os.utime(path, (then, then))


def test_a_broken_file_goes_back_to_the_agent(
    corpus: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    shutil.copy(corpus / BROKEN, project / "invoice.pdf")
    code, out, err = hook(after(project), monkeypatch, capsys)
    assert (code, out) == (2, "")
    for part in ("invoice.pdf", "SP001", "हिन्दी", "pdf.set_text_shaping(True)", "run it again"):
        assert part in err, part


def test_a_good_file_is_silent(
    corpus: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    shutil.copy(corpus / GOOD, project / "invoice.pdf")
    assert hook(after(project), monkeypatch, capsys) == (0, "", "")


def test_only_the_broken_file_is_named(
    corpus: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    shutil.copy(corpus / GOOD, project / "good.pdf")
    shutil.copy(corpus / BROKEN, project / "bad.pdf")
    code, _, err = hook(after(project), monkeypatch, capsys)
    assert code == 2 and "bad.pdf" in err and "good.pdf" not in err


def test_files_the_command_did_not_write_are_left_alone(
    corpus: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    shutil.copy(corpus / BROKEN, project / "old.pdf")
    age(project / "old.pdf", 3600)
    assert hook(after(project, "cat old.pdf"), monkeypatch, capsys) == (0, "", "")


def test_a_file_outside_the_project_is_found_by_its_name(
    corpus: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "my reports"
    out.mkdir()
    shutil.copy(corpus / BROKEN, out / "June.PDF")
    assert hook(after(project), monkeypatch, capsys)[0] == 0
    assert hook(after(project, f'python make.py --out "{out}/June.PDF"'), monkeypatch, capsys)[0] == 2
    shutil.copy(corpus / BROKEN, tmp_path / "x.pdf")
    assert hook(after(project, stdout=f"Saved to {tmp_path}/x.pdf.\n"), monkeypatch, capsys)[0] == 2


def test_the_demo_is_allowed_to_be_broken(
    corpus: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    shutil.copy(corpus / BROKEN, project / "broken.pdf")
    assert hook(after(project, "uvx scriptproof demo"), monkeypatch, capsys) == (0, "", "")


def test_packages_are_not_searched(
    corpus: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for folder in ("node_modules/x", ".venv/lib", ".git"):
        (project / folder).mkdir(parents=True)
        shutil.copy(corpus / BROKEN, project / folder / "sample.pdf")
    assert hook(after(project, "npm install"), monkeypatch, capsys) == (0, "", "")


@pytest.mark.parametrize("payload", [b"", b"not json", b"[]", b"{}", b'{"cwd": 5}', b'{"cwd": "/no/such/folder"}',
                                     b'{"tool_input": null, "tool_response": "text a.pdf"}', b"\xff\xfe"])
def test_a_strange_payload_never_disturbs_the_agent(
    payload: bytes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert hook(payload, monkeypatch, capsys) == (0, "", "")


def test_a_damaged_pdf_is_not_a_finding(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "half.pdf").write_bytes(b"%PDF-1.7\n1 0 obj")
    assert hook(after(project), monkeypatch, capsys) == (0, "", "")


def test_the_installed_command_writes_utf8(corpus: Path, project: Path) -> None:
    """Agents read UTF-8, whatever the console of the computer uses."""
    shutil.copy(corpus / BROKEN, project / "invoice.pdf")
    done = subprocess.run(
        [sys.executable, "-m", "scriptproof", "hook"], input=json.dumps(after(project)).encode(), capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"})
    assert done.returncode == 2 and "हिन्दी" in done.stderr.decode("utf-8")


def test_a_slow_start_of_the_hook_does_not_hide_a_new_file(
    corpus: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Python can take seconds to start on a busy computer, and the file gets older meanwhile."""
    age(Path(shutil.copy(corpus / BROKEN, project / "invoice.pdf")), 7)
    assert hook(after(project, duration_ms=900), monkeypatch, capsys)[0] == 2

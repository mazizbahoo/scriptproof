"""What a check returns."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal

Level = Literal["error", "warning", "info"]


class Verdict(Enum):
    OK = "ok"
    BROKEN = "broken"
    UNCHECKED = "unchecked"


@dataclass(frozen=True)
class Finding:
    code: str
    level: Level
    page: int | None
    text: str
    script: str
    message: str
    fix: str
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class Report:
    path: str
    producer: str | None = None
    verdict: Verdict = Verdict.UNCHECKED
    findings: list[Finding] = field(default_factory=list)
    checked_runs: int = 0
    unchecked_runs: int = 0

    def settle(self) -> Report:
        """Work out the verdict. Anything that couldn't be checked keeps the file from being "ok"."""
        if any(f.level == "error" for f in self.findings):
            self.verdict = Verdict.BROKEN
        elif self.unchecked_runs or not self.checked_runs:
            self.verdict = Verdict.UNCHECKED
        else:
            self.verdict = Verdict.OK
        return self

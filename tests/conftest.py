from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.corpus.build import ensure


@pytest.fixture(scope="session")
def corpus() -> Path:
    return ensure()


@pytest.fixture(scope="session")
def labels(corpus: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = json.loads((corpus / "labels.json").read_text("utf-8"))
    return rows

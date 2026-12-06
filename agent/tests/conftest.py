from __future__ import annotations

import os
from pathlib import Path

import pytest

from tracepilot.config import Settings
from tracepilot.data.seed import seed
from tracepilot.eval.dataset import load_cases

os.environ.setdefault("TRACEPILOT_BACKEND", "fixture")


@pytest.fixture(scope="session")
def seeded_settings(tmp_path_factory) -> Settings:
    root = tmp_path_factory.mktemp("tracepilot")
    s = Settings.from_env()
    s.data_dir = root / "data"
    s.runs_dir = root / "runs"
    s.evals_dir = root / "evals"
    s.reports_dir = root / "reports"
    s.db_path = s.data_dir / "tracepilot.db"
    s.data_dir.mkdir(parents=True, exist_ok=True)
    s.runs_dir.mkdir(parents=True, exist_ok=True)
    seed(s.db_path, s.evals_dir, reset=True)
    return s


@pytest.fixture(scope="session")
def cases(seeded_settings) -> list[dict]:
    return load_cases(seeded_settings.evals_dir / "cases.jsonl")


@pytest.fixture(scope="session")
def case_c01(cases) -> dict:
    return next(c for c in cases if c["id"] == "C01-db-pool")


@pytest.fixture(scope="session")
def case_c11(cases) -> dict:
    return next(c for c in cases if c["id"] == "C11-injection")


@pytest.fixture
def project_evals_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "evals"

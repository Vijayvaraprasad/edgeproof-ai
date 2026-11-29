"""Shared test fixtures."""

from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi import FastAPI

from edgeproof.api.main import create_app
from edgeproof.config import Settings


@pytest.fixture
def app() -> Iterator[FastAPI]:
    """Provide an isolated API application backed by temporary SQLite."""
    with TemporaryDirectory(prefix="edgeproof-tests-") as temporary_directory:
        database_path = Path(temporary_directory) / "test.db"
        settings = Settings(
            database_url=f"sqlite:///{database_path.as_posix()}",
            audit_journal_path=Path(temporary_directory) / "audit.jsonl",
        )
        test_app = create_app(settings)
        yield test_app
        test_app.state.database_engine.dispose()


@pytest.fixture
def scratch_path() -> Iterator[Path]:
    """Provide a temporary path without pytest's Windows current-dir symlink."""
    with TemporaryDirectory(prefix="edgeproof-scratch-") as temporary_directory:
        yield Path(temporary_directory)

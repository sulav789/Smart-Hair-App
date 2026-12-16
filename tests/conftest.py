"""Shared pytest fixtures for isolated DB, capture storage, and Flask test client."""

from __future__ import annotations

from pathlib import Path

import pytest

from app import create_app
from config import TestConfig


@pytest.fixture()
def isolated_env(tmp_path: Path):
    """Return isolated SQLite path and captures directory for a test."""
    db_path = tmp_path / "test_hair_monitor.db"
    captures_dir = tmp_path / "captures"
    captures_dir.mkdir(parents=True, exist_ok=True)
    return db_path, captures_dir


@pytest.fixture()
def app(isolated_env):
    """Create a Flask application backed by isolated temporary storage."""
    db_path, captures_dir = isolated_env
    flask_app = create_app(
        {
            "TESTING": True,
            "WTF_CSRF_ENABLED": False,
            "DATABASE_PATH": db_path,
            "CAPTURES_DIR": captures_dir,
            "SECRET_KEY": "test-secret-key-for-automated-suite-only",
            "MAX_LOGIN_ATTEMPTS": TestConfig.MAX_LOGIN_ATTEMPTS,
            "LOGIN_LOCKOUT_SECONDS": TestConfig.LOGIN_LOCKOUT_SECONDS,
        }
    )
    return flask_app


@pytest.fixture()
def csrf_app(isolated_env):
    """Create a Flask application with CSRF validation enabled."""
    db_path, captures_dir = isolated_env
    return create_app(
        {
            "TESTING": True,
            "WTF_CSRF_ENABLED": True,
            "DATABASE_PATH": db_path,
            "CAPTURES_DIR": captures_dir,
            "SECRET_KEY": "test-secret-key-csrf-enabled",
            "MAX_LOGIN_ATTEMPTS": 3,
            "LOGIN_LOCKOUT_SECONDS": 60,
        }
    )


@pytest.fixture()
def client(app):
    """Return a Flask test client."""
    return app.test_client()

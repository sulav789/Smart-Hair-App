"""Application configuration for the Smart Student Hair-Length Monitoring System."""

from __future__ import annotations

import os
import secrets
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
STORAGE_DIR = BASE_DIR / "storage"
CAPTURES_DIR = STORAGE_DIR / "captures"
DATABASE_DIR = BASE_DIR / "database"
SCHEMA_PATH = DATABASE_DIR / "schema.sql"
DEFAULT_DB_PATH = STORAGE_DIR / "hair_monitor.db"
SECRET_KEY_PATH = STORAGE_DIR / ".secret_key"


def _load_or_create_secret_key(secret_file: Path = SECRET_KEY_PATH) -> str:
    """Return secret key from env or a persisted local random key file."""
    env_key = os.environ.get("FLASK_SECRET_KEY")
    if env_key:
        return env_key

    secret_file.parent.mkdir(parents=True, exist_ok=True)
    if secret_file.exists():
        stored = secret_file.read_text(encoding="utf-8").strip()
        if len(stored) >= 32:
            return stored

    generated = secrets.token_hex(32)
    secret_file.write_text(generated, encoding="utf-8")
    return generated


class Config:
    """Default local configuration (designed for easy env-var override later)."""

    APP_NAME = "Smart Student Hair-Length Monitoring System"
    INSTITUTION_LABEL = "Campus Entrance Monitor"

    SECRET_KEY = _load_or_create_secret_key()
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 8  # 8 hours

    DATABASE_PATH = Path(os.environ.get("HAIR_MONITOR_DB", str(DEFAULT_DB_PATH)))
    SCHEMA_PATH = SCHEMA_PATH
    STORAGE_DIR = STORAGE_DIR
    CAPTURES_DIR = CAPTURES_DIR

    # Login protection
    MAX_LOGIN_ATTEMPTS = 5
    LOGIN_LOCKOUT_SECONDS = 300  # 5 minutes

    # Default CV & camera settings
    DEFAULT_HAIR_THRESHOLD = 1.45
    DEFAULT_COOLDOWN_SECONDS = 12
    DEFAULT_CAMERA_INDEX = 0
    DEFAULT_MIN_FACE_SIZE = 80
    DEFAULT_DETECTION_SENSITIVITY = 1.15
    DEFAULT_UNCERTAIN_RETRY_COUNT = 2
    DEFAULT_DEBUG_MODE = False
    DEFAULT_LIGHTING_COMPENSATION = True

    # Camera capture tuning
    FRAME_WIDTH = 640
    FRAME_HEIGHT = 480
    TARGET_FPS = 15
    STABLE_FRAMES_REQUIRED = 3
    MIN_SHARPNESS_SCORE = 35.0
    MIN_BRIGHTNESS = 40.0
    MAX_BRIGHTNESS = 230.0


class TestConfig(Config):
    """Configuration overrides for automated unit and integration tests."""

    TESTING = True
    WTF_CSRF_ENABLED = True
    MAX_LOGIN_ATTEMPTS = 5
    LOGIN_LOCKOUT_SECONDS = 60

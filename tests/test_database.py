"""Unit tests for SQLite initialization, settings, admin storage, and persistence."""

from __future__ import annotations

import pytest
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config
from database.db import (
    DatabaseError,
    count_recent_failed_attempts,
    create_admin,
    get_admin_by_username,
    get_settings,
    has_admin,
    init_db,
    record_login_attempt,
    update_settings,
)


def test_init_db_creates_schema_and_default_settings(isolated_env):
    db_path, _ = isolated_env
    init_db(db_path=db_path, schema_path=Config.SCHEMA_PATH)

    assert has_admin(db_path=db_path) is False
    settings = get_settings(db_path=db_path)
    assert settings["id"] == 1
    assert settings["hair_threshold"] == pytest.approx(Config.DEFAULT_HAIR_THRESHOLD)
    assert settings["cooldown_seconds"] == Config.DEFAULT_COOLDOWN_SECONDS
    assert settings["camera_index"] == Config.DEFAULT_CAMERA_INDEX


def test_admin_creation_and_password_hashing(isolated_env):
    db_path, _ = isolated_env
    init_db(db_path=db_path, schema_path=Config.SCHEMA_PATH)

    pw_hash = generate_password_hash("StrongPass123!", method="pbkdf2:sha256")
    admin_id = create_admin("entrance_admin", pw_hash, db_path=db_path)
    assert admin_id > 0
    assert has_admin(db_path=db_path) is True

    fetched = get_admin_by_username("entrance_admin", db_path=db_path)
    assert fetched is not None
    assert fetched["password_hash"] != "StrongPass123!"
    assert check_password_hash(fetched["password_hash"], "StrongPass123!")

    with pytest.raises(DatabaseError):
        create_admin("entrance_admin", pw_hash, db_path=db_path)


def test_settings_update_persists_across_reinit(isolated_env):
    db_path, _ = isolated_env
    init_db(db_path=db_path, schema_path=Config.SCHEMA_PATH)

    updated = update_settings(
        hair_threshold=1.65,
        cooldown_seconds=15,
        camera_index=1,
        min_face_size=95,
        detection_sensitivity=1.20,
        uncertain_retry_count=3,
        debug_mode=True,
        lighting_compensation=False,
        db_path=db_path,
    )
    assert updated["hair_threshold"] == pytest.approx(1.65)
    assert updated["cooldown_seconds"] == 15
    assert updated["camera_index"] == 1
    assert updated["debug_mode"] == 1

    # Calling init_db again must preserve existing settings and data
    init_db(db_path=db_path, schema_path=Config.SCHEMA_PATH)
    reloaded = get_settings(db_path=db_path)
    assert reloaded["hair_threshold"] == pytest.approx(1.65)
    assert reloaded["cooldown_seconds"] == 15


def test_login_attempt_tracking(isolated_env):
    db_path, _ = isolated_env
    init_db(db_path=db_path, schema_path=Config.SCHEMA_PATH)

    record_login_attempt("admin", "127.0.0.1", success=False, db_path=db_path)
    record_login_attempt("admin", "127.0.0.1", success=False, db_path=db_path)
    record_login_attempt("admin", "127.0.0.1", success=True, db_path=db_path)

    assert count_recent_failed_attempts("127.0.0.1", 300, db_path=db_path) == 2

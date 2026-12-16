"""SQLite database connection, initialization, and core repository helpers."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

from flask import current_app

from config import Config


class DatabaseError(RuntimeError):
    """Raised when a database operation fails."""


def local_now() -> datetime:
    """Return the current local system datetime."""
    return datetime.now()


def resolve_db_path(db_path: str | Path | None = None) -> Path:
    """Resolve the active SQLite database path."""
    if db_path is not None:
        return Path(db_path)
    try:
        configured = current_app.config.get("DATABASE_PATH")
        if configured:
            return Path(configured)
    except RuntimeError:
        pass
    return Config.DATABASE_PATH


@contextmanager
def get_connection(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """Yield a configured SQLite connection and handle commit/rollback safely."""
    resolved = resolve_db_path(db_path)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(resolved), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        yield conn
        conn.commit()
    except sqlite3.Error as exc:
        if conn is not None:
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
        raise DatabaseError(f"Database operation failed: {exc}") from exc
    finally:
        if conn is not None:
            conn.close()


def init_db(db_path: str | Path | None = None, schema_path: str | Path | None = None) -> None:
    """Create tables from schema.sql and ensure default settings exist."""
    schema_file = Path(schema_path) if schema_path else Config.SCHEMA_PATH
    if not schema_file.exists():
        raise DatabaseError(f"Schema file not found: {schema_file}")

    sql_script = schema_file.read_text(encoding="utf-8")
    now_str = local_now().strftime("%Y-%m-%d %H:%M:%S")

    with get_connection(db_path) as conn:
        conn.executescript(sql_script)
        existing = conn.execute("SELECT id FROM settings WHERE id = 1").fetchone()
        if existing is None:
            conn.execute(
                """
                INSERT INTO settings (
                    id, hair_threshold, cooldown_seconds, camera_index,
                    min_face_size, detection_sensitivity, uncertain_retry_count,
                    debug_mode, lighting_compensation, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    1,
                    Config.DEFAULT_HAIR_THRESHOLD,
                    Config.DEFAULT_COOLDOWN_SECONDS,
                    Config.DEFAULT_CAMERA_INDEX,
                    Config.DEFAULT_MIN_FACE_SIZE,
                    Config.DEFAULT_DETECTION_SENSITIVITY,
                    Config.DEFAULT_UNCERTAIN_RETRY_COUNT,
                    int(Config.DEFAULT_DEBUG_MODE),
                    int(Config.DEFAULT_LIGHTING_COMPENSATION),
                    now_str,
                    now_str,
                ),
            )


def get_settings(db_path: str | Path | None = None) -> dict[str, Any]:
    """Fetch the active application settings row."""
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()
        if row is None:
            raise DatabaseError("Settings record is missing. Re-run init_db().")
        return dict(row)


def update_settings(
    *,
    hair_threshold: float,
    cooldown_seconds: int,
    camera_index: int,
    min_face_size: int,
    detection_sensitivity: float,
    uncertain_retry_count: int,
    debug_mode: bool,
    lighting_compensation: bool,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Update the singleton settings row and return the updated dictionary."""
    updated_at = local_now().strftime("%Y-%m-%d %H:%M:%S")
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE settings
            SET hair_threshold = ?,
                cooldown_seconds = ?,
                camera_index = ?,
                min_face_size = ?,
                detection_sensitivity = ?,
                uncertain_retry_count = ?,
                debug_mode = ?,
                lighting_compensation = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (
                float(hair_threshold),
                int(cooldown_seconds),
                int(camera_index),
                int(min_face_size),
                float(detection_sensitivity),
                int(uncertain_retry_count),
                int(bool(debug_mode)),
                int(bool(lighting_compensation)),
                updated_at,
            ),
        )
        row = conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()
        return dict(row)


def has_admin(db_path: str | Path | None = None) -> bool:
    """Return True if at least one administrator account exists."""
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM admin").fetchone()
        return bool(row and row["cnt"] > 0)


def create_admin(username: str, password_hash: str, db_path: str | Path | None = None) -> int:
    """Insert a new administrator account and return its row ID."""
    created_at = local_now().strftime("%Y-%m-%d %H:%M:%S")
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO admin (username, password_hash, created_at) VALUES (?, ?, ?)",
            (username, password_hash, created_at),
        )
        return int(cursor.lastrowid)


def get_admin_by_username(username: str, db_path: str | Path | None = None) -> dict[str, Any] | None:
    """Fetch an administrator record by username."""
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM admin WHERE username = ?", (username,)).fetchone()
        return dict(row) if row else None


def get_admin_by_id(admin_id: int, db_path: str | Path | None = None) -> dict[str, Any] | None:
    """Fetch an administrator record by ID."""
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM admin WHERE id = ?", (admin_id,)).fetchone()
        return dict(row) if row else None


def record_login_attempt(
    username: str,
    ip_address: str,
    success: bool,
    db_path: str | Path | None = None,
) -> None:
    """Persist a login attempt for rate-limiting and auditing."""
    attempted_at = local_now().isoformat(timespec="seconds")
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO login_attempts (username, ip_address, attempted_at, success)
            VALUES (?, ?, ?, ?)
            """,
            (username, ip_address, attempted_at, int(bool(success))),
        )


def count_recent_failed_attempts(
    ip_address: str,
    window_seconds: int,
    db_path: str | Path | None = None,
) -> int:
    """Count failed login attempts from ip_address within the lockout window."""
    cutoff = (local_now() - timedelta(seconds=window_seconds)).isoformat(timespec="seconds")
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM login_attempts
            WHERE ip_address = ? AND success = 0 AND attempted_at >= ?
            """,
            (ip_address, cutoff),
        ).fetchone()
        return int(row["cnt"]) if row else 0


def clear_failed_attempts(ip_address: str, db_path: str | Path | None = None) -> None:
    """Clear recent failed attempts for ip_address upon successful login."""
    with get_connection(db_path) as conn:
        conn.execute(
            "DELETE FROM login_attempts WHERE ip_address = ? AND success = 0",
            (ip_address,),
        )

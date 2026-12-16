"""Entry persistence, structured photograph storage, querying, and deletion."""

from __future__ import annotations

import math
import secrets
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from flask import current_app

from config import Config
from database.db import DatabaseError, get_connection, local_now
from detection.measurement import (
    RESULT_ABOVE_LIMIT,
    RESULT_LABELS,
    RESULT_UNCERTAIN,
    RESULT_WITHIN_LIMIT,
    HairMeasurementResult,
)


def resolve_captures_dir(captures_dir: str | Path | None = None) -> Path:
    """Resolve the root directory for stored capture photographs."""
    if captures_dir is not None:
        return Path(captures_dir)
    try:
        configured = current_app.config.get("CAPTURES_DIR")
        if configured:
            return Path(configured)
    except RuntimeError:
        pass
    return Config.CAPTURES_DIR


def resolve_safe_image_path(relative_path: str | None, captures_dir: str | Path | None = None) -> Path | None:
    """Resolve a stored relative capture path safely inside CAPTURES_DIR."""
    if not relative_path:
        return None
    root = resolve_captures_dir(captures_dir).resolve()
    candidate = (root / relative_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate


def generate_entry_code() -> str:
    """Generate a unique anonymous entry identifier using local time + random hex."""
    stamp = local_now().strftime("%Y%m%d-%H%M%S")
    suffix = secrets.token_hex(2).upper()
    return f"ENT-{stamp}-{suffix}"


def _format_entry(row: dict[str, Any], captures_dir: str | Path | None = None) -> dict[str, Any]:
    """Attach display helpers and file-existence status to an entry record."""
    item = dict(row)
    item["result_label"] = RESULT_LABELS.get(item["result"], item["result"])
    resolved = resolve_safe_image_path(item.get("image_path"), captures_dir=captures_dir)
    item["image_exists"] = bool(resolved and resolved.is_file())
    return item


def save_entry(
    *,
    frame: np.ndarray | None,
    measurement: HairMeasurementResult,
    camera_id: str,
    notes: str | None = None,
    db_path: str | Path | None = None,
    captures_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Save a captured photograph (if present) and insert an entry record in SQLite."""
    now = local_now()
    entry_code = generate_entry_code()
    entry_date = now.strftime("%Y-%m-%d")
    entry_time = now.strftime("%H:%M:%S")
    timestamp = now.isoformat(timespec="seconds")
    created_at = now.strftime("%Y-%m-%d %H:%M:%S")

    rel_image_path: str | None = None
    saved_full_path: Path | None = None

    if frame is not None and frame.size > 0:
        year_dir = now.strftime("%Y")
        month_dir = now.strftime("%m")
        filename = f"{entry_code}.jpg"
        root = resolve_captures_dir(captures_dir)
        target_dir = root / year_dir / month_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        saved_full_path = target_dir / filename
        ok, encoded = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        if not ok:
            raise RuntimeError("Failed to encode captured photograph as JPEG.")
        saved_full_path.write_bytes(encoded.tobytes())
        rel_image_path = f"{year_dir}/{month_dir}/{filename}"

    try:
        with get_connection(db_path) as conn:
            cursor = conn.execute(
                """
                INSERT INTO entries (
                    entry_code, entry_date, entry_time, timestamp,
                    result, image_path, camera_id, hair_ratio,
                    confidence, detection_status, notes, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry_code,
                    entry_date,
                    entry_time,
                    timestamp,
                    measurement.result,
                    rel_image_path,
                    camera_id,
                    measurement.hair_ratio,
                    float(measurement.confidence),
                    measurement.detection_status,
                    notes or measurement.message,
                    created_at,
                ),
            )
            entry_id = int(cursor.lastrowid)
            row = conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
            return _format_entry(dict(row), captures_dir=captures_dir)
    except DatabaseError:
        if saved_full_path and saved_full_path.exists():
            saved_full_path.unlink(missing_ok=True)
        raise


def get_today_stats(db_path: str | Path | None = None) -> dict[str, int]:
    """Return today's detection counts grouped by result."""
    today = local_now().strftime("%Y-%m-%d")
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN result = ? THEN 1 ELSE 0 END) AS within_limit,
                SUM(CASE WHEN result = ? THEN 1 ELSE 0 END) AS above_limit,
                SUM(CASE WHEN result = ? THEN 1 ELSE 0 END) AS uncertain
            FROM entries
            WHERE entry_date = ?
            """,
            (RESULT_WITHIN_LIMIT, RESULT_ABOVE_LIMIT, RESULT_UNCERTAIN, today),
        ).fetchone()

    return {
        "date": today,
        "total": int(row["total"] or 0),
        "within_limit": int(row["within_limit"] or 0),
        "above_limit": int(row["above_limit"] or 0),
        "uncertain": int(row["uncertain"] or 0),
    }


def get_recent_entries(
    limit: int = 8,
    db_path: str | Path | None = None,
    captures_dir: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return the most recent entries ordered newest to oldest."""
    safe_limit = max(1, min(50, int(limit)))
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM entries ORDER BY timestamp DESC, id DESC LIMIT ?",
            (safe_limit,),
        ).fetchall()
    return [_format_entry(dict(r), captures_dir=captures_dir) for r in rows]


def list_entries(
    *,
    search: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    result_filter: str | None = None,
    page: int = 1,
    per_page: int = 12,
    db_path: str | Path | None = None,
    captures_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Query paginated entries with search and date/result filtering."""
    clauses: list[str] = []
    params: list[Any] = []

    if search and search.strip():
        clauses.append("entry_code LIKE ?")
        params.append(f"%{search.strip()}%")
    if date_from and date_from.strip():
        clauses.append("entry_date >= ?")
        params.append(date_from.strip())
    if date_to and date_to.strip():
        clauses.append("entry_date <= ?")
        params.append(date_to.strip())
    if result_filter and result_filter in (RESULT_WITHIN_LIMIT, RESULT_ABOVE_LIMIT, RESULT_UNCERTAIN):
        clauses.append("result = ?")
        params.append(result_filter)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    safe_per_page = max(1, min(100, int(per_page)))
    safe_page = max(1, int(page))

    with get_connection(db_path) as conn:
        count_row = conn.execute(f"SELECT COUNT(*) AS cnt FROM entries {where_sql}", params).fetchone()
        total = int(count_row["cnt"] if count_row else 0)
        total_pages = max(1, math.ceil(total / safe_per_page))
        safe_page = min(safe_page, total_pages)
        offset = (safe_page - 1) * safe_per_page

        rows = conn.execute(
            f"SELECT * FROM entries {where_sql} ORDER BY timestamp DESC, id DESC LIMIT ? OFFSET ?",
            [*params, safe_per_page, offset],
        ).fetchall()

    return {
        "items": [_format_entry(dict(r), captures_dir=captures_dir) for r in rows],
        "total": total,
        "page": safe_page,
        "per_page": safe_per_page,
        "total_pages": total_pages,
    }


def get_entry_by_id(
    entry_id: int,
    db_path: str | Path | None = None,
    captures_dir: str | Path | None = None,
) -> dict[str, Any] | None:
    """Fetch a single entry by numeric ID."""
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM entries WHERE id = ?", (int(entry_id),)).fetchone()
    return _format_entry(dict(row), captures_dir=captures_dir) if row else None


def delete_entry(
    entry_id: int,
    db_path: str | Path | None = None,
    captures_dir: str | Path | None = None,
) -> bool:
    """Delete an entry record and remove its captured photograph file if present."""
    return delete_entries_bulk([entry_id], db_path=db_path, captures_dir=captures_dir) > 0


def delete_entries_bulk(
    entry_ids: list[int],
    db_path: str | Path | None = None,
    captures_dir: str | Path | None = None,
) -> int:
    """Delete multiple entry records and remove their captured photographs."""
    unique_ids = sorted({int(eid) for eid in entry_ids})
    if not unique_ids:
        return 0

    placeholders = ",".join("?" for _ in unique_ids)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT id, image_path FROM entries WHERE id IN ({placeholders})",
            unique_ids,
        ).fetchall()
        if not rows:
            return 0
        image_rels = [r["image_path"] for r in rows]
        conn.execute(f"DELETE FROM entries WHERE id IN ({placeholders})", unique_ids)

    for image_rel in image_rels:
        full_path = resolve_safe_image_path(image_rel, captures_dir=captures_dir)
        if full_path and full_path.is_file():
            full_path.unlink(missing_ok=True)
    return len(rows)


def _query_report_data(
    where_sql: str,
    params: list[Any],
    db_path: str | Path | None = None,
    captures_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Run summary, daily breakdown, and matching entry queries for a WHERE clause."""
    with get_connection(db_path) as conn:
        totals_row = conn.execute(
            f"""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN result = ? THEN 1 ELSE 0 END) AS within_limit,
                SUM(CASE WHEN result = ? THEN 1 ELSE 0 END) AS above_limit,
                SUM(CASE WHEN result = ? THEN 1 ELSE 0 END) AS uncertain
            FROM entries
            {where_sql}
            """,
            [RESULT_WITHIN_LIMIT, RESULT_ABOVE_LIMIT, RESULT_UNCERTAIN, *params],
        ).fetchone()

        daily_rows = conn.execute(
            f"""
            SELECT
                entry_date,
                COUNT(*) AS total,
                SUM(CASE WHEN result = ? THEN 1 ELSE 0 END) AS within_limit,
                SUM(CASE WHEN result = ? THEN 1 ELSE 0 END) AS above_limit,
                SUM(CASE WHEN result = ? THEN 1 ELSE 0 END) AS uncertain,
                ROUND(AVG(hair_ratio), 3) AS avg_hair_ratio
            FROM entries
            {where_sql}
            GROUP BY entry_date
            ORDER BY entry_date DESC
            """,
            [RESULT_WITHIN_LIMIT, RESULT_ABOVE_LIMIT, RESULT_UNCERTAIN, *params],
        ).fetchall()

        entry_rows = conn.execute(
            f"SELECT * FROM entries {where_sql} ORDER BY timestamp DESC, id DESC",
            params,
        ).fetchall()

    totals = {
        "total": int(totals_row["total"] or 0),
        "within_limit": int(totals_row["within_limit"] or 0),
        "above_limit": int(totals_row["above_limit"] or 0),
        "uncertain": int(totals_row["uncertain"] or 0),
    }
    daily = [dict(r) for r in daily_rows]
    entries = [_format_entry(dict(r), captures_dir=captures_dir) for r in entry_rows]
    return {"totals": totals, "daily": daily, "entries": entries}


def get_report_data(
    *,
    date_from: str | None = None,
    date_to: str | None = None,
    db_path: str | Path | None = None,
    captures_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Compute overall and daily statistics plus matching entries for reports."""
    clauses: list[str] = []
    params: list[Any] = []

    if date_from and date_from.strip():
        clauses.append("entry_date >= ?")
        params.append(date_from.strip())
    if date_to and date_to.strip():
        clauses.append("entry_date <= ?")
        params.append(date_to.strip())

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return _query_report_data(where_sql, params, db_path=db_path, captures_dir=captures_dir)


def get_report_data_for_ids(
    entry_ids: list[int],
    *,
    db_path: str | Path | None = None,
    captures_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Build report summary and rows for an explicit list of selected entry IDs."""
    unique_ids = sorted({int(eid) for eid in entry_ids})
    if not unique_ids:
        return {
            "totals": {"total": 0, "within_limit": 0, "above_limit": 0, "uncertain": 0},
            "daily": [],
            "entries": [],
        }
    placeholders = ",".join("?" for _ in unique_ids)
    return _query_report_data(
        f"WHERE id IN ({placeholders})",
        list(unique_ids),
        db_path=db_path,
        captures_dir=captures_dir,
    )

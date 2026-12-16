"""Security, session, and CSRF helpers shared across route blueprints."""

from __future__ import annotations

import hmac
import secrets
from functools import wraps
from typing import Callable

from flask import abort, current_app, jsonify, redirect, request, session, url_for

from database.db import get_admin_by_id, has_admin


def get_csrf_token() -> str:
    """Return or generate the per-session CSRF token."""
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def validate_csrf() -> None:
    """Validate CSRF token for state-changing requests (form or AJAX header)."""
    if not current_app.config.get("WTF_CSRF_ENABLED", True):
        return
    expected = session.get("_csrf_token")
    submitted = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if not expected or not submitted or not hmac.compare_digest(str(expected), str(submitted)):
        if request.path.startswith("/api/"):
            abort(403, description="Invalid or missing CSRF token.")
        abort(403, description="Security validation failed (invalid CSRF token). Please refresh and try again.")


def login_required(view: Callable) -> Callable:
    """Ensure an authenticated administrator is logged in."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not has_admin():
            if request.path.startswith("/api/"):
                return jsonify({"error": "Initial administrator setup is required."}), 401
            return redirect(url_for("auth.setup"))

        admin_id = session.get("admin_id")
        if not admin_id or get_admin_by_id(int(admin_id)) is None:
            session.clear()
            if request.path.startswith("/api/") or request.path.startswith("/video_feed"):
                return jsonify({"error": "Authentication required."}), 401
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)

    return wrapped

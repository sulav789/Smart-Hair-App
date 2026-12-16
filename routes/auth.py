"""Administrator authentication, first-run setup, and logout routes."""

from __future__ import annotations

import re

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from database.db import (
    DatabaseError,
    clear_failed_attempts,
    count_recent_failed_attempts,
    create_admin,
    get_admin_by_username,
    has_admin,
    record_login_attempt,
)
from routes import login_required, validate_csrf

auth_bp = Blueprint("auth", __name__)

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


def _client_ip() -> str:
    return request.remote_addr or "127.0.0.1"


@auth_bp.route("/setup", methods=["GET", "POST"])
def setup():
    """First-run administrator creation procedure (disabled once an admin exists)."""
    if has_admin():
        return redirect(url_for("auth.login"))

    if request.method == "POST":
        validate_csrf()
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        errors: list[str] = []
        if not _USERNAME_RE.match(username):
            errors.append("Username must be 3-32 characters (letters, numbers, _, ., -).")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters long.")
        if password != confirm_password:
            errors.append("Passwords do not match.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template("setup.html", username=username), 400

        try:
            password_hash = generate_password_hash(password, method="pbkdf2:sha256")
            create_admin(username=username, password_hash=password_hash)
        except DatabaseError as exc:
            flash(f"Could not create administrator account: {exc}", "danger")
            return render_template("setup.html", username=username), 500

        flash("Administrator account created. Please sign in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("setup.html", username="")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Administrator sign-in with rate-limiting and secure session handling."""
    if not has_admin():
        return redirect(url_for("auth.setup"))

    if session.get("admin_id"):
        return redirect(url_for("dashboard.index"))

    ip_addr = _client_ip()
    max_attempts = int(current_app.config.get("MAX_LOGIN_ATTEMPTS", 5))
    lockout_seconds = int(current_app.config.get("LOGIN_LOCKOUT_SECONDS", 300))

    if request.method == "POST":
        validate_csrf()
        recent_failures = count_recent_failed_attempts(ip_addr, lockout_seconds)
        if recent_failures >= max_attempts:
            minutes = max(1, lockout_seconds // 60)
            flash(
                f"Too many failed login attempts. Please wait up to {minutes} minute(s) before trying again.",
                "danger",
            )
            return render_template("login.html", username=""), 429

        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not username or not password:
            flash("Please enter both username and password.", "warning")
            return render_template("login.html", username=username), 400

        admin = get_admin_by_username(username)
        if admin and check_password_hash(admin["password_hash"], password):
            record_login_attempt(username, ip_addr, success=True)
            clear_failed_attempts(ip_addr)
            session.clear()
            session.permanent = True
            session["admin_id"] = admin["id"]
            session["admin_username"] = admin["username"]

            next_url = request.args.get("next") or ""
            if next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            return redirect(url_for("dashboard.index"))

        record_login_attempt(username, ip_addr, success=False)
        remaining = max(0, max_attempts - (recent_failures + 1))
        if remaining == 0:
            flash("Invalid credentials. Login temporarily locked due to repeated failures.", "danger")
            return render_template("login.html", username=username), 429

        flash(f"Invalid username or password. {remaining} attempt(s) remaining.", "danger")
        return render_template("login.html", username=username), 401

    return render_template("login.html", username="")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    """Terminate the active administrator session."""
    validate_csrf()
    session.clear()
    flash("You have been signed out.", "info")
    return redirect(url_for("auth.login"))

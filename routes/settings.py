"""Administrator settings management routes with strict validation."""

from __future__ import annotations

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for

from database.db import DatabaseError, get_settings, update_settings
from routes import login_required, validate_csrf

settings_bp = Blueprint("settings", __name__)


@settings_bp.route("/settings", methods=["GET", "POST"])
@login_required
def index():
    """View and update detection, cooldown, camera, and CV parameters."""
    if request.method == "POST":
        validate_csrf()
        errors: list[str] = []

        try:
            hair_threshold = float(request.form.get("hair_threshold", 1.45))
            if not (1.05 <= hair_threshold <= 3.00):
                errors.append("Hair threshold ratio must be between 1.05 and 3.00.")
        except ValueError:
            hair_threshold = 1.45
            errors.append("Hair threshold must be a valid decimal number.")

        try:
            cooldown_seconds = int(request.form.get("cooldown_seconds", 12))
            if not (3 <= cooldown_seconds <= 120):
                errors.append("Cooldown duration must be between 3 and 120 seconds.")
        except ValueError:
            cooldown_seconds = 12
            errors.append("Cooldown duration must be a whole number of seconds.")

        try:
            camera_index = int(request.form.get("camera_index", 0))
            if not (0 <= camera_index <= 10):
                errors.append("Camera device index must be between 0 and 10.")
        except ValueError:
            camera_index = 0
            errors.append("Camera device index must be an integer.")

        try:
            min_face_size = int(request.form.get("min_face_size", 80))
            if not (40 <= min_face_size <= 240):
                errors.append("Minimum face size must be between 40 and 240 pixels.")
        except ValueError:
            min_face_size = 80
            errors.append("Minimum face size must be an integer.")

        try:
            detection_sensitivity = float(request.form.get("detection_sensitivity", 1.15))
            if not (1.05 <= detection_sensitivity <= 1.40):
                errors.append("Haar scale factor must be between 1.05 and 1.40.")
        except ValueError:
            detection_sensitivity = 1.15
            errors.append("Haar scale factor must be a valid decimal number.")

        try:
            uncertain_retry_count = int(request.form.get("uncertain_retry_count", 2))
            if not (0 <= uncertain_retry_count <= 5):
                errors.append("Uncertain retry count must be between 0 and 5.")
        except ValueError:
            uncertain_retry_count = 2
            errors.append("Uncertain retry count must be an integer.")

        debug_mode = request.form.get("debug_mode") == "on"
        lighting_compensation = request.form.get("lighting_compensation") == "on"

        if errors:
            for err in errors:
                flash(err, "danger")
            current = get_settings()
            return render_template("settings.html", settings=current), 400

        try:
            updated = update_settings(
                hair_threshold=round(hair_threshold, 2),
                cooldown_seconds=cooldown_seconds,
                camera_index=camera_index,
                min_face_size=min_face_size,
                detection_sensitivity=round(detection_sensitivity, 2),
                uncertain_retry_count=uncertain_retry_count,
                debug_mode=debug_mode,
                lighting_compensation=lighting_compensation,
            )
            cam = current_app.extensions.get("camera_manager")
            if cam is not None:
                cam.set_debug_mode(debug_mode)
            flash("System settings saved successfully.", "success")
            return redirect(url_for("settings.index"))
        except DatabaseError as exc:
            flash(f"Failed to save settings: {exc}", "danger")
            current = get_settings()
            return render_template("settings.html", settings=current), 500

    settings = get_settings()
    return render_template("settings.html", settings=settings)

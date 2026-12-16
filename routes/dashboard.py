"""Dashboard, live monitoring, webcam control API, and MJPEG stream routes."""

from __future__ import annotations

import time
from typing import Iterator

from flask import Blueprint, Response, current_app, jsonify, render_template, request

from database.db import DatabaseError, get_settings
from routes import login_required, validate_csrf
from services.entry_service import get_recent_entries, get_today_stats

dashboard_bp = Blueprint("dashboard", __name__)


def _camera_manager():
    return current_app.extensions["camera_manager"]


@dashboard_bp.route("/")
@login_required
def index():
    """Main administrator overview dashboard."""
    try:
        stats = get_today_stats()
        recent = get_recent_entries(limit=8)
        settings = get_settings()
    except DatabaseError as exc:
        stats = {"date": "", "total": 0, "within_limit": 0, "above_limit": 0, "uncertain": 0}
        recent = []
        settings = {"camera_index": 0, "hair_threshold": 1.45, "cooldown_seconds": 12, "debug_mode": 0}
        return render_template(
            "dashboard.html",
            stats=stats,
            recent_entries=recent,
            settings=settings,
            camera_status=_camera_manager().get_status(),
            db_error=str(exc),
        )

    return render_template(
        "dashboard.html",
        stats=stats,
        recent_entries=recent,
        settings=settings,
        camera_status=_camera_manager().get_status(),
        db_error=None,
    )


@dashboard_bp.route("/monitoring")
@login_required
def monitoring():
    """Dedicated live camera monitoring and calibration view."""
    settings = get_settings()
    stats = get_today_stats()
    recent = get_recent_entries(limit=6)
    return render_template(
        "monitoring.html",
        settings=settings,
        stats=stats,
        recent_entries=recent,
        camera_status=_camera_manager().get_status(),
    )


@dashboard_bp.route("/video_feed")
@login_required
def video_feed():
    """MJPEG live stream served from the background CameraManager."""
    cam = _camera_manager()

    def generate() -> Iterator[bytes]:
        while True:
            frame_bytes = cam.get_latest_jpeg()
            if frame_bytes:
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + frame_bytes + b"\r\n"
                )
            status = cam.get_status()
            time.sleep(0.07 if status["running"] else 0.45)

    return Response(generate(), mimetype="multipart/x-mixed-replace; boundary=frame")


@dashboard_bp.route("/api/camera/start", methods=["POST"])
@login_required
def api_camera_start():
    """Start the background webcam monitor."""
    validate_csrf()
    payload = request.get_json(silent=True) or {}
    camera_index = payload.get("camera_index")
    if camera_index is not None:
        try:
            camera_index = int(camera_index)
            if camera_index < 0 or camera_index > 10:
                return jsonify({"ok": False, "message": "Camera index must be between 0 and 10."}), 400
        except (TypeError, ValueError):
            return jsonify({"ok": False, "message": "Invalid camera index."}), 400

    ok, message = _camera_manager().start(camera_index=camera_index)
    status_code = 200 if ok else 503
    return jsonify({"ok": ok, "message": message, "camera": _camera_manager().get_status()}), status_code


@dashboard_bp.route("/api/camera/stop", methods=["POST"])
@login_required
def api_camera_stop():
    """Stop the background webcam monitor."""
    validate_csrf()
    ok, message = _camera_manager().stop()
    return jsonify({"ok": ok, "message": message, "camera": _camera_manager().get_status()})


@dashboard_bp.route("/api/camera/check", methods=["POST"])
@login_required
def api_camera_check():
    """Manually capture and analyze the current frame when Check is clicked."""
    validate_csrf()
    ok, message, entry = _camera_manager().trigger_check()
    status_code = 200 if ok else 400
    stats = get_today_stats() if ok else None
    recent = get_recent_entries(limit=8) if ok else None
    return (
        jsonify(
            {
                "ok": ok,
                "message": message,
                "entry": entry,
                "camera": _camera_manager().get_status(),
                "stats": stats,
                "recent_entries": recent,
            }
        ),
        status_code,
    )


@dashboard_bp.route("/api/camera/debug", methods=["POST"])
@login_required
def api_camera_debug():
    """Toggle live debug overlay rendering."""
    validate_csrf()
    payload = request.get_json(silent=True) or {}
    enabled = bool(payload.get("enabled", False))
    _camera_manager().set_debug_mode(enabled)
    return jsonify({"ok": True, "debug_mode": enabled, "camera": _camera_manager().get_status()})


@dashboard_bp.route("/api/camera/devices", methods=["GET"])
@login_required
def api_camera_devices():
    """Probe available webcam device indices."""
    devices = _camera_manager().get_available_cameras()
    return jsonify({"ok": True, "devices": devices})


@dashboard_bp.route("/api/dashboard/status", methods=["GET"])
@login_required
def api_dashboard_status():
    """Return live camera status, today's counts, and latest entries for auto-refresh."""
    try:
        stats = get_today_stats()
        recent = get_recent_entries(limit=8)
    except DatabaseError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500

    return jsonify(
        {
            "ok": True,
            "camera": _camera_manager().get_status(),
            "stats": stats,
            "recent_entries": recent,
        }
    )

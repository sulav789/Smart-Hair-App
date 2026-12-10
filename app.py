"""Flask application entry point and factory for Smart Student Hair-Length Monitoring System."""

from __future__ import annotations

import atexit
from typing import Any

from flask import Flask, render_template, session

from camera.camera_manager import CameraManager
from config import Config
from database.db import init_db
from routes import get_csrf_token
from routes.auth import auth_bp
from routes.dashboard import dashboard_bp
from routes.entries import entries_bp
from routes.reports import reports_bp
from routes.settings import settings_bp


def create_app(test_config: dict[str, Any] | type | None = None) -> Flask:
    """Create and configure the Flask application instance."""
    app = Flask(__name__)
    app.config.from_object(Config)

    if test_config is not None:
        if isinstance(test_config, dict):
            app.config.update(test_config)
        else:
            app.config.from_object(test_config)

    # Ensure local storage directories and SQLite schema exist on launch
    app.config["CAPTURES_DIR"].mkdir(parents=True, exist_ok=True)
    init_db(db_path=app.config["DATABASE_PATH"], schema_path=app.config["SCHEMA_PATH"])

    # Attach background camera manager
    camera_manager = CameraManager(
        db_path=app.config["DATABASE_PATH"],
        captures_dir=app.config["CAPTURES_DIR"],
    )
    app.extensions["camera_manager"] = camera_manager
    atexit.register(camera_manager.stop)

    # Register route blueprints
    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(entries_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(settings_bp)

    @app.context_processor
    def inject_globals() -> dict[str, Any]:
        return {
            "app_name": app.config.get("APP_NAME", "Smart Student Hair-Length Monitoring System"),
            "institution_label": app.config.get("INSTITUTION_LABEL", "Campus Entrance Monitor"),
            "csrf_token": get_csrf_token,
            "current_admin": session.get("admin_username"),
        }

    @app.errorhandler(403)
    def forbidden(err):
        return render_template("error.html", code=403, title="Access Denied", message=err.description), 403

    @app.errorhandler(404)
    def not_found(err):
        return render_template("error.html", code=404, title="Not Found", message=err.description), 404

    @app.errorhandler(500)
    def server_error(err):
        return render_template(
            "error.html",
            code=500,
            title="Server Error",
            message="An unexpected error occurred while processing the request.",
        ), 500

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(host="127.0.0.1", port=5000, debug=False, threaded=True)

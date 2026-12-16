"""Entry history, detail inspection, protected photograph serving, and deletion routes."""

from __future__ import annotations

from io import BytesIO

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, send_file, url_for

from database.db import DatabaseError, local_now
from routes import login_required, validate_csrf
from services.entry_service import (
    delete_entries_bulk,
    delete_entry,
    get_entry_by_id,
    get_report_data_for_ids,
    list_entries,
    resolve_safe_image_path,
)
from services.report_service import build_excel_report, build_pdf_report

entries_bp = Blueprint("entries", __name__)


@entries_bp.route("/history")
@login_required
def history():
    """Paginated and searchable entry history page."""
    search = (request.args.get("q") or "").strip()
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()
    result_filter = (request.args.get("result") or "").strip()
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1

    try:
        listing = list_entries(
            search=search or None,
            date_from=date_from or None,
            date_to=date_to or None,
            result_filter=result_filter or None,
            page=page,
            per_page=12,
        )
        db_error = None
    except DatabaseError as exc:
        listing = {"items": [], "total": 0, "page": 1, "per_page": 12, "total_pages": 1}
        db_error = str(exc)

    return render_template(
        "history.html",
        listing=listing,
        filters={
            "q": search,
            "date_from": date_from,
            "date_to": date_to,
            "result": result_filter,
        },
        db_error=db_error,
    )


@entries_bp.route("/entries/<int:entry_id>")
@login_required
def detail(entry_id: int):
    """Display full metadata and captured photograph for a single entry."""
    entry = get_entry_by_id(entry_id)
    if entry is None:
        abort(404, description="Entry record not found.")
    return render_template("entry_detail.html", entry=entry)


@entries_bp.route("/entries/<int:entry_id>/delete", methods=["POST"])
@login_required
def remove(entry_id: int):
    """Delete an entry record and its associated photograph after confirmation."""
    validate_csrf()
    try:
        deleted = delete_entry(entry_id)
    except DatabaseError as exc:
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify({"ok": False, "error": str(exc)}), 500
        flash(f"Failed to delete record: {exc}", "danger")
        return redirect(url_for("entries.history"))

    if not deleted:
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify({"ok": False, "error": "Record not found."}), 404
        flash("Entry record not found.", "warning")
        return redirect(url_for("entries.history"))

    if request.headers.get("X-Requested-With") == "fetch":
        return jsonify({"ok": True})

    flash("Entry record and associated photograph deleted.", "success")
    return redirect(url_for("entries.history"))


def _parse_selected_ids() -> list[int]:
    """Parse integer entry IDs from form checkbox values safely."""
    ids: list[int] = []
    for raw in request.form.getlist("entry_ids"):
        try:
            val = int(raw)
            if val > 0:
                ids.append(val)
        except ValueError:
            continue
    return ids


@entries_bp.route("/entries/bulk-delete", methods=["POST"])
@login_required
def bulk_delete():
    """Delete multiple selected entry records and their photographs after confirmation."""
    validate_csrf()
    entry_ids = _parse_selected_ids()
    if not entry_ids:
        flash("No records were selected for deletion.", "warning")
        return redirect(url_for("entries.history"))

    try:
        deleted_count = delete_entries_bulk(entry_ids)
    except DatabaseError as exc:
        flash(f"Failed to delete selected records: {exc}", "danger")
        return redirect(url_for("entries.history"))

    flash(f"Deleted {deleted_count} entry record(s) and associated photographs.", "success")
    return redirect(url_for("entries.history"))


@entries_bp.route("/entries/bulk-export", methods=["POST"])
@login_required
def bulk_export():
    """Export selected entry records to Excel (.xlsx) or PDF."""
    validate_csrf()
    entry_ids = _parse_selected_ids()
    export_format = (request.form.get("export_format") or "excel").lower()
    if not entry_ids:
        flash("Select at least one record to export.", "warning")
        return redirect(url_for("entries.history"))

    try:
        report_data = get_report_data_for_ids(entry_ids)
        stamp = local_now().strftime("%Y%m%d_%H%M%S")
        if export_format == "pdf":
            pdf_stream = build_pdf_report(report_data)
            return send_file(
                pdf_stream,
                as_attachment=True,
                download_name=f"selected_entries_{stamp}.pdf",
                mimetype="application/pdf",
            )
        xlsx_stream = build_excel_report(report_data)
        return send_file(
            xlsx_stream,
            as_attachment=True,
            download_name=f"selected_entries_{stamp}.xlsx",
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    except Exception as exc:
        flash(f"Failed to export selected records: {exc}", "danger")
        return redirect(url_for("entries.history"))


@entries_bp.route("/captures/<int:entry_id>")
@login_required
def serve_capture(entry_id: int):
    """Serve a captured photograph only to authenticated administrators."""
    entry = get_entry_by_id(entry_id)
    if entry is None:
        abort(404, description="Entry not found.")

    safe_path = resolve_safe_image_path(entry.get("image_path"))
    if safe_path is None or not safe_path.is_file():
        abort(404, description="Captured photograph file is missing.")

    return send_file(BytesIO(safe_path.read_bytes()), mimetype="image/jpeg")

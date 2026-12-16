"""Reporting dashboard and real-data Excel / PDF export routes."""

from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request, send_file, url_for

from database.db import DatabaseError, local_now
from routes import login_required
from services.entry_service import get_report_data
from services.report_service import build_excel_report, build_pdf_report

reports_bp = Blueprint("reports", __name__)


@reports_bp.route("/reports")
@login_required
def index():
    """Display summary and daily breakdown statistics with date-range filters."""
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()

    try:
        report_data = get_report_data(date_from=date_from or None, date_to=date_to or None)
        db_error = None
    except DatabaseError as exc:
        report_data = {
            "totals": {"total": 0, "within_limit": 0, "above_limit": 0, "uncertain": 0},
            "daily": [],
            "entries": [],
        }
        db_error = str(exc)

    return render_template(
        "reports.html",
        report_data=report_data,
        filters={"date_from": date_from, "date_to": date_to},
        db_error=db_error,
    )


@reports_bp.route("/reports/export/excel")
@login_required
def export_excel():
    """Export filtered database report as an Excel (.xlsx) workbook."""
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()

    try:
        report_data = get_report_data(date_from=date_from or None, date_to=date_to or None)
        workbook_stream = build_excel_report(report_data, date_from=date_from or None, date_to=date_to or None)
    except Exception as exc:
        flash(f"Failed to generate Excel report: {exc}", "danger")
        return redirect(url_for("reports.index", date_from=date_from, date_to=date_to))

    stamp = local_now().strftime("%Y%m%d_%H%M%S")
    return send_file(
        workbook_stream,
        as_attachment=True,
        download_name=f"hair_monitor_report_{stamp}.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@reports_bp.route("/reports/export/pdf")
@login_required
def export_pdf():
    """Export filtered database report as a PDF document."""
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()

    try:
        report_data = get_report_data(date_from=date_from or None, date_to=date_to or None)
        pdf_stream = build_pdf_report(report_data, date_from=date_from or None, date_to=date_to or None)
    except Exception as exc:
        flash(f"Failed to generate PDF report: {exc}", "danger")
        return redirect(url_for("reports.index", date_from=date_from, date_to=date_to))

    stamp = local_now().strftime("%Y%m%d_%H%M%S")
    return send_file(
        pdf_stream,
        as_attachment=True,
        download_name=f"hair_monitor_report_{stamp}.pdf",
        mimetype="application/pdf",
    )

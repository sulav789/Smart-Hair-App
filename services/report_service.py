"""Excel (.xlsx) and PDF report generation backed by real SQLite entry records."""

from __future__ import annotations

from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from database.db import local_now


def _range_label(date_from: str | None, date_to: str | None) -> str:
    if date_from and date_to:
        return f"{date_from} to {date_to}"
    if date_from:
        return f"From {date_from}"
    if date_to:
        return f"Up to {date_to}"
    return "All Recorded Dates"


def build_excel_report(
    report_data: dict[str, Any],
    date_from: str | None = None,
    date_to: str | None = None,
) -> BytesIO:
    """Generate a multi-sheet Excel workbook from real database summary and entries."""
    wb = Workbook()
    ws_summary = wb.active
    ws_summary.title = "Summary"

    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    sub_fill = PatternFill(start_color="EFF6FF", end_color="EFF6FF", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=11)
    title_font = Font(color="0F172A", bold=True, size=14)
    bold_font = Font(bold=True, color="0F172A")

    ws_summary["A1"] = "Smart Student Hair-Length Monitoring System — Report"
    ws_summary["A1"].font = title_font
    ws_summary["A2"] = f"Date Range: {_range_label(date_from, date_to)}"
    ws_summary["A3"] = f"Generated: {local_now().strftime('%Y-%m-%d %H:%M:%S')}"
    ws_summary["A4"] = "Privacy Notice: Anonymous entry records only (no student identities stored)."

    totals = report_data["totals"]
    ws_summary["A6"] = "Overall Summary"
    ws_summary["A6"].font = bold_font

    summary_headers = ["Total Detections", "Within Limit", "Above Limit", "Uncertain"]
    for col_idx, text in enumerate(summary_headers, start=1):
        cell = ws_summary.cell(row=7, column=col_idx, value=text)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    summary_vals = [totals["total"], totals["within_limit"], totals["above_limit"], totals["uncertain"]]
    for col_idx, val in enumerate(summary_vals, start=1):
        cell = ws_summary.cell(row=8, column=col_idx, value=val)
        cell.fill = sub_fill
        cell.font = bold_font
        cell.alignment = Alignment(horizontal="center")

    ws_summary["A10"] = "Daily Statistics"
    ws_summary["A10"].font = bold_font
    daily_headers = ["Date", "Total", "Within Limit", "Above Limit", "Uncertain", "Avg Hair Ratio"]
    for col_idx, text in enumerate(daily_headers, start=1):
        cell = ws_summary.cell(row=11, column=col_idx, value=text)
        cell.fill = header_fill
        cell.font = header_font

    for r_offset, day in enumerate(report_data["daily"], start=12):
        ws_summary.cell(row=r_offset, column=1, value=day["entry_date"])
        ws_summary.cell(row=r_offset, column=2, value=day["total"])
        ws_summary.cell(row=r_offset, column=3, value=day["within_limit"])
        ws_summary.cell(row=r_offset, column=4, value=day["above_limit"])
        ws_summary.cell(row=r_offset, column=5, value=day["uncertain"])
        ws_summary.cell(row=r_offset, column=6, value=day["avg_hair_ratio"] if day["avg_hair_ratio"] is not None else "N/A")

    for col in ws_summary.columns:
        max_len = max(len(str(c.value or "")) for c in col)
        ws_summary.column_dimensions[get_column_letter(col[0].column)].width = max(14, min(42, max_len + 4))

    # Sheet 2: Detailed entry records
    ws_entries = wb.create_sheet(title="Entry Records")
    entry_headers = [
        "Entry ID",
        "Date",
        "Time",
        "Result",
        "Hair Ratio",
        "Confidence",
        "Detection Status",
        "Camera ID",
        "Image Path",
    ]
    for col_idx, text in enumerate(entry_headers, start=1):
        cell = ws_entries.cell(row=1, column=col_idx, value=text)
        cell.fill = header_fill
        cell.font = header_font

    for r_idx, entry in enumerate(report_data["entries"], start=2):
        ws_entries.cell(row=r_idx, column=1, value=entry["entry_code"])
        ws_entries.cell(row=r_idx, column=2, value=entry["entry_date"])
        ws_entries.cell(row=r_idx, column=3, value=entry["entry_time"])
        ws_entries.cell(row=r_idx, column=4, value=entry["result_label"])
        ws_entries.cell(row=r_idx, column=5, value=entry["hair_ratio"] if entry["hair_ratio"] is not None else "N/A")
        ws_entries.cell(row=r_idx, column=6, value=round(float(entry["confidence"]), 3))
        ws_entries.cell(row=r_idx, column=7, value=entry["detection_status"])
        ws_entries.cell(row=r_idx, column=8, value=entry["camera_id"])
        ws_entries.cell(row=r_idx, column=9, value=entry.get("image_path") or "None")

    for col in ws_entries.columns:
        max_len = max(len(str(c.value or "")) for c in col)
        ws_entries.column_dimensions[get_column_letter(col[0].column)].width = max(12, min(40, max_len + 4))

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output


def build_pdf_report(
    report_data: dict[str, Any],
    date_from: str | None = None,
    date_to: str | None = None,
) -> BytesIO:
    """Generate a formatted PDF report from real database summary and entry rows."""
    output = BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=landscape(A4),
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title="Smart Student Hair-Length Monitoring Report",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Heading1"],
        fontSize=15,
        textColor=colors.HexColor("#0F172A"),
        spaceAfter=4,
    )
    meta_style = ParagraphStyle(
        "ReportMeta",
        parent=styles["Normal"],
        fontSize=9,
        textColor=colors.HexColor("#475569"),
        spaceAfter=3,
    )
    section_style = ParagraphStyle(
        "SectionHeader",
        parent=styles["Heading2"],
        fontSize=11,
        textColor=colors.HexColor("#1E3A8A"),
        spaceBefore=8,
        spaceAfter=4,
    )

    elements: list[Any] = [
        Paragraph("Smart Student Hair-Length Monitoring System — Inspection Report", title_style),
        Paragraph(
            f"Date Range: {_range_label(date_from, date_to)} &nbsp;|&nbsp; "
            f"Generated: {local_now().strftime('%Y-%m-%d %H:%M:%S')} &nbsp;|&nbsp; "
            "Anonymous Entry Log",
            meta_style,
        ),
        Spacer(1, 6),
    ]

    totals = report_data["totals"]
    elements.append(Paragraph("Overall Summary", section_style))
    summary_table = Table(
        [
            ["Total Detections", "Within Limit", "Above Limit", "Uncertain"],
            [
                str(totals["total"]),
                str(totals["within_limit"]),
                str(totals["above_limit"]),
                str(totals["uncertain"]),
            ],
        ],
        colWidths=[55 * mm, 55 * mm, 55 * mm, 55 * mm],
    )
    summary_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#F1F5F9")),
                ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elements.append(summary_table)
    elements.append(Spacer(1, 8))

    elements.append(Paragraph("Daily Entry Statistics", section_style))
    daily_rows = [["Date", "Total", "Within Limit", "Above Limit", "Uncertain", "Avg Hair Ratio"]]
    if report_data["daily"]:
        for day in report_data["daily"]:
            avg_ratio = f"{day['avg_hair_ratio']:.3f}" if day["avg_hair_ratio"] is not None else "N/A"
            daily_rows.append(
                [
                    day["entry_date"],
                    str(day["total"]),
                    str(day["within_limit"]),
                    str(day["above_limit"]),
                    str(day["uncertain"]),
                    avg_ratio,
                ]
            )
    else:
        daily_rows.append(["No records in selected range", "0", "0", "0", "0", "N/A"])

    daily_table = Table(daily_rows, colWidths=[38 * mm, 30 * mm, 36 * mm, 36 * mm, 36 * mm, 38 * mm])
    daily_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("ALIGN", (1, 0), (-1, -1), "CENTER"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    elements.append(daily_table)
    elements.append(Spacer(1, 8))

    elements.append(Paragraph("Entry Log", section_style))
    entry_rows = [["Entry ID", "Date", "Time", "Result", "Ratio", "Conf.", "Status", "Camera"]]
    if report_data["entries"]:
        for entry in report_data["entries"]:
            ratio_txt = f"{entry['hair_ratio']:.3f}" if entry["hair_ratio"] is not None else "N/A"
            entry_rows.append(
                [
                    entry["entry_code"],
                    entry["entry_date"],
                    entry["entry_time"],
                    entry["result_label"],
                    ratio_txt,
                    f"{float(entry['confidence']):.2f}",
                    entry["detection_status"],
                    entry["camera_id"],
                ]
            )
    else:
        entry_rows.append(["No matching entries", "-", "-", "-", "-", "-", "-", "-"])

    entry_table = Table(
        entry_rows,
        colWidths=[48 * mm, 26 * mm, 22 * mm, 28 * mm, 18 * mm, 18 * mm, 44 * mm, 22 * mm],
        repeatRows=1,
    )
    entry_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
            ]
        )
    )
    elements.append(entry_table)

    doc.build(elements)
    output.seek(0)
    return output

"""Integration tests for auth, entry storage, history search, exports, settings, and deletion."""

from __future__ import annotations

from io import BytesIO

import numpy as np
from openpyxl import load_workbook

from detection.measurement import (
    RESULT_ABOVE_LIMIT,
    RESULT_UNCERTAIN,
    RESULT_WITHIN_LIMIT,
    HairMeasurementResult,
)
from services.entry_service import get_entry_by_id, resolve_safe_image_path, save_entry


def _setup_and_login(client):
    resp = client.post(
        "/setup",
        data={
            "username": "admin_user",
            "password": "Password123!",
            "confirm_password": "Password123!",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    login_resp = client.post(
        "/login",
        data={"username": "admin_user", "password": "Password123!"},
        follow_redirects=True,
    )
    assert login_resp.status_code == 200
    assert b"Entrance Monitoring Dashboard" in login_resp.data


def _sample_measurement(result: str, ratio: float | None = 1.25) -> HairMeasurementResult:
    return HairMeasurementResult(
        result=result,
        result_label="Within Limit" if result == RESULT_WITHIN_LIMIT else ("Above Limit" if result == RESULT_ABOVE_LIMIT else "Uncertain"),
        hair_ratio=ratio,
        threshold=1.45,
        confidence=0.88 if result != RESULT_UNCERTAIN else 0.30,
        detection_status=result,
        message="Automated test entry",
        face_bbox=(100, 80, 120, 140),
        hair_bbox=(85, 45, 150, 175) if ratio is not None else None,
    )


def test_auth_protection_setup_lockout_and_logout(csrf_app):
    c = csrf_app.test_client()

    # Unauthenticated access redirects to /setup when no admin exists
    r = c.get("/")
    assert r.status_code == 302
    assert "/setup" in r.headers["Location"]

    # Fetch /setup to initialize CSRF token
    setup_page = c.get("/setup")
    assert setup_page.status_code == 200
    with c.session_transaction() as sess:
        token = sess["_csrf_token"]

    # Missing CSRF rejected
    bad = c.post("/setup", data={"username": "admin", "password": "Password123!", "confirm_password": "Password123!"})
    assert bad.status_code == 403

    # Create admin with CSRF token
    ok = c.post(
        "/setup",
        data={
            "csrf_token": token,
            "username": "admin",
            "password": "Password123!",
            "confirm_password": "Password123!",
        },
        follow_redirects=True,
    )
    assert ok.status_code == 200

    # Setup is disabled once admin exists
    assert c.get("/setup").status_code == 302

    # Trigger lockout after 3 bad attempts
    login_page = c.get("/login")
    assert login_page.status_code == 200
    with c.session_transaction() as sess:
        token = sess["_csrf_token"]

    for idx in range(3):
        fail_resp = c.post(
            "/login",
            data={"csrf_token": token, "username": "admin", "password": "WrongPassword"},
        )
        assert fail_resp.status_code in (401, 429)

    locked = c.post("/login", data={"csrf_token": token, "username": "admin", "password": "Password123!"})
    assert locked.status_code == 429


def test_entry_lifecycle_history_reports_exports_and_deletion(app, client, isolated_env):
    db_path, captures_dir = isolated_env
    _setup_and_login(client)

    sample_frame = np.full((240, 320, 3), (180, 190, 200), dtype=np.uint8)
    e1 = save_entry(
        frame=sample_frame,
        measurement=_sample_measurement(RESULT_WITHIN_LIMIT, 1.22),
        camera_id="CAM-0",
        db_path=db_path,
        captures_dir=captures_dir,
    )
    e2 = save_entry(
        frame=sample_frame,
        measurement=_sample_measurement(RESULT_ABOVE_LIMIT, 1.78),
        camera_id="CAM-0",
        db_path=db_path,
        captures_dir=captures_dir,
    )

    # Image stored under YYYY/MM/<entry_code>.jpg
    saved_path = resolve_safe_image_path(e1["image_path"], captures_dir=captures_dir)
    assert saved_path is not None and saved_path.is_file()

    # Protected capture endpoint serves JPEG when authenticated
    img_resp = client.get(f"/captures/{e1['id']}")
    assert img_resp.status_code == 200
    assert img_resp.mimetype == "image/jpeg"

    # Dashboard status API reflects real counts
    status_resp = client.get("/api/dashboard/status")
    status_json = status_resp.get_json()
    assert status_json["ok"] is True
    assert status_json["stats"]["total"] == 2
    assert status_json["stats"]["within_limit"] == 1
    assert status_json["stats"]["above_limit"] == 1

    # History search and result filtering
    hist_search = client.get(f"/history?q={e2['entry_code']}")
    assert e2["entry_code"].encode() in hist_search.data
    assert e1["entry_code"].encode() not in hist_search.data

    hist_filter = client.get("/history?result=WITHIN_LIMIT")
    assert e1["entry_code"].encode() in hist_filter.data
    assert e2["entry_code"].encode() not in hist_filter.data

    # Excel export contains real database records
    xlsx_resp = client.get("/reports/export/excel")
    assert xlsx_resp.status_code == 200
    wb = load_workbook(BytesIO(xlsx_resp.data))
    assert "Summary" in wb.sheetnames
    assert "Entry Records" in wb.sheetnames
    ws = wb["Entry Records"]
    codes_in_sheet = [ws.cell(row=r, column=1).value for r in range(2, ws.max_row + 1)]
    assert e1["entry_code"] in codes_in_sheet
    assert e2["entry_code"] in codes_in_sheet

    # PDF export generates valid PDF bytes
    pdf_resp = client.get("/reports/export/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.mimetype == "application/pdf"
    assert pdf_resp.data.startswith(b"%PDF-")

    # Delete entry removes DB record and image file
    del_resp = client.post(f"/entries/{e1['id']}/delete", follow_redirects=True)
    assert del_resp.status_code == 200
    assert get_entry_by_id(e1["id"], db_path=db_path, captures_dir=captures_dir) is None
    assert not saved_path.exists()

    # Settings update via POST
    settings_resp = client.post(
        "/settings",
        data={
            "hair_threshold": "1.60",
            "cooldown_seconds": "10",
            "camera_index": "0",
            "min_face_size": "85",
            "detection_sensitivity": "1.15",
            "uncertain_retry_count": "2",
            "lighting_compensation": "on",
        },
        follow_redirects=True,
    )
    assert settings_resp.status_code == 200
    assert b"1.60" in settings_resp.data

    # Logout terminates session
    logout_resp = client.post("/logout", follow_redirects=False)
    assert logout_resp.status_code == 302
    assert client.get("/captures/" + str(e2["id"])).status_code == 302


def test_monitoring_missing_image_path_traversal_and_error_handling(app, client, isolated_env, monkeypatch):
    db_path, captures_dir = isolated_env
    _setup_and_login(client)

    # Path traversal must be rejected
    assert resolve_safe_image_path("../../config.py", captures_dir=captures_dir) is None

    # Create entry and then delete image file on disk to verify graceful missing-image handling
    import numpy as np
    sample_frame = np.full((240, 320, 3), (170, 180, 190), dtype=np.uint8)
    entry = save_entry(
        frame=sample_frame,
        measurement=_sample_measurement(RESULT_UNCERTAIN, None),
        camera_id="CAM-0",
        db_path=db_path,
        captures_dir=captures_dir,
    )
    img_path = resolve_safe_image_path(entry["image_path"], captures_dir=captures_dir)
    assert img_path is not None and img_path.exists()
    img_path.unlink()

    detail_resp = client.get(f"/entries/{entry['id']}")
    assert detail_resp.status_code == 200
    assert entry["entry_code"].encode() in detail_resp.data
    assert b"missing-capture.svg" in detail_resp.data
    assert client.get(f"/captures/{entry['id']}").status_code == 404

    # Monitoring and Reports pages render cleanly
    assert client.get("/monitoring").status_code == 200
    assert client.get(f"/reports?date_from={entry['entry_date']}&date_to={entry['entry_date']}").status_code == 200

    # Invalid settings rejected cleanly with 400
    bad_settings = client.post(
        "/settings",
        data={
            "hair_threshold": "9.99",
            "cooldown_seconds": "1",
            "camera_index": "0",
            "min_face_size": "80",
            "detection_sensitivity": "1.15",
            "uncertain_retry_count": "2",
        },
    )
    assert bad_settings.status_code == 400

    # Camera start unavailable returns 503 with useful error message
    monkeypatch.setattr(
        "camera.camera_manager._open_capture_device",
        lambda idx: (None, f"Unable to open camera index {idx}."),
    )
    cam_resp = client.post("/api/camera/start", json={"camera_index": 3})
    assert cam_resp.status_code == 503
    cam_json = cam_resp.get_json()
    assert cam_json["ok"] is False
    assert "Unable to open camera index 3" in cam_json["message"]

    # Manual Check endpoint returns 400 while camera is stopped
    stopped_check = client.post("/api/camera/check")
    assert stopped_check.status_code == 400
    assert stopped_check.get_json()["ok"] is False

    # Manual Check captures and saves an entry when camera has a live frame
    cam_mgr = app.extensions["camera_manager"]
    cam_mgr._running = True
    cam_mgr._latest_raw_frame = np.full((240, 320, 3), (180, 190, 200), dtype=np.uint8)
    ok_check = client.post("/api/camera/check")
    cam_mgr._running = False
    assert ok_check.status_code == 200
    ok_json = ok_check.get_json()
    assert ok_json["ok"] is True
    assert ok_json["entry"] is not None
    assert ok_json["stats"]["total"] == 2

    # History page renders Select All checkbox and Dark Mode toggle
    hist_page = client.get("/history")
    assert hist_page.status_code == 200
    assert b"select-all-entries" in hist_page.data
    assert b"theme-toggle-btn" in hist_page.data

    # Bulk export selected entries to Excel and PDF
    second_entry = ok_json["entry"]
    selected_ids = [str(entry["id"]), str(second_entry["id"])]
    bulk_xlsx = client.post(
        "/entries/bulk-export",
        data={"entry_ids": selected_ids, "export_format": "excel"},
    )
    assert bulk_xlsx.status_code == 200
    wb_sel = load_workbook(BytesIO(bulk_xlsx.data))
    ws_sel = wb_sel["Entry Records"]
    assert ws_sel.max_row == 3

    bulk_pdf = client.post(
        "/entries/bulk-export",
        data={"entry_ids": selected_ids, "export_format": "pdf"},
    )
    assert bulk_pdf.status_code == 200
    assert bulk_pdf.data.startswith(b"%PDF-")

    # Bulk delete removes all selected records and their image files
    second_img_path = resolve_safe_image_path(second_entry["image_path"], captures_dir=captures_dir)
    assert second_img_path is not None and second_img_path.exists()
    bulk_del = client.post(
        "/entries/bulk-delete",
        data={"entry_ids": selected_ids},
        follow_redirects=True,
    )
    assert bulk_del.status_code == 200
    assert get_entry_by_id(entry["id"], db_path=db_path, captures_dir=captures_dir) is None
    assert get_entry_by_id(second_entry["id"], db_path=db_path, captures_dir=captures_dir) is None
    assert not second_img_path.exists()

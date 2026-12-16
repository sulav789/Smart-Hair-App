"""Unit tests for traditional CV face/hair detection, uncertain handling, and cooldown workflow."""

from __future__ import annotations

import cv2
import numpy as np

from camera.frame_processor import FrameProcessor
from config import Config
from database.db import get_settings, init_db
from detection.face_detector import FaceDetectionResult
from detection.hair_detector import HairDetector
from detection.measurement import (
    RESULT_ABOVE_LIMIT,
    RESULT_UNCERTAIN,
    RESULT_WITHIN_LIMIT,
    HairMeasurementAnalyzer,
)
from services.entry_service import list_entries


def _make_synthetic_portrait(
    *,
    hair_style: str = "short",  # "short" | "long" | "low_contrast"
    bg_bgr: tuple[int, int, int] = (232, 236, 240),
    hair_bgr: tuple[int, int, int] = (28, 26, 30),
    skin_bgr: tuple[int, int, int] = (145, 175, 215),
) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """Build a synthetic 480x640 portrait test image with known face bounding box."""
    frame = np.full((480, 640, 3), bg_bgr, dtype=np.uint8)
    face_box = (250, 140, 140, 160)
    fx, fy, fw, fh = face_box

    # Shirt / torso well below neck
    cv2.rectangle(frame, (200, 365), (440, 480), (190, 120, 70), -1)
    # Neck
    cv2.rectangle(frame, (295, 295), (345, 370), skin_bgr, -1)

    if hair_style == "low_contrast":
        hair_bgr = (bg_bgr[0] - 4, bg_bgr[1] - 4, bg_bgr[2] - 4)

    # Hair crown & temples
    if hair_style in ("short", "low_contrast"):
        cv2.ellipse(frame, (fx + fw // 2, fy + 25), (86, 68), 0, 180, 360, hair_bgr, -1)
        cv2.rectangle(frame, (fx - 14, fy + 15), (fx + 14, fy + 100), hair_bgr, -1)
        cv2.rectangle(frame, (fx + fw - 14, fy + 15), (fx + fw + 14, fy + 100), hair_bgr, -1)
    elif hair_style == "long":
        cv2.ellipse(frame, (fx + fw // 2, fy + 25), (92, 72), 0, 180, 360, hair_bgr, -1)
        # Side hair extending well below chin (down to y = fy + 1.85*fh = 436)
        cv2.rectangle(frame, (fx - 26, fy + 12), (fx + 20, 435), hair_bgr, -1)
        cv2.rectangle(frame, (fx + fw - 20, fy + 12), (fx + fw + 26, 435), hair_bgr, -1)

    # Face oval & facial contrast features
    cv2.ellipse(frame, (fx + fw // 2, fy + fh // 2), (fw // 2 - 4, fh // 2 - 2), 0, 0, 360, skin_bgr, -1)
    cv2.circle(frame, (fx + 42, fy + 58), 8, (50, 45, 45), -1)
    cv2.circle(frame, (fx + fw - 42, fy + 58), 8, (50, 45, 45), -1)
    cv2.line(frame, (fx + fw // 2, fy + 64), (fx + fw // 2, fy + 102), (115, 140, 175), 3)
    cv2.ellipse(frame, (fx + fw // 2, fy + 124), (20, 6), 0, 0, 180, (90, 95, 155), 3)

    return frame, face_box


def test_uncertain_on_invalid_dark_and_empty_frames():
    analyzer = HairMeasurementAnalyzer(hair_threshold=1.45)

    m_none, _, _ = analyzer.analyze(None)
    assert m_none.result == RESULT_UNCERTAIN
    assert m_none.detection_status == "INVALID_FRAME"

    dark_frame = np.full((480, 640, 3), 12, dtype=np.uint8)
    m_dark, _, _ = analyzer.analyze(dark_frame)
    assert m_dark.result == RESULT_UNCERTAIN
    assert m_dark.detection_status == "LOW_LIGHTING"

    blank_frame = np.full((480, 640, 3), 210, dtype=np.uint8)
    m_blank, _, _ = analyzer.analyze(blank_frame)
    assert m_blank.result == RESULT_UNCERTAIN
    assert m_blank.detection_status == "FACE_NOT_DETECTED"


def test_hair_detector_distinguishes_short_long_and_low_contrast():
    detector = HairDetector(min_confidence=0.40, lighting_compensation=False)

    short_img, face_box = _make_synthetic_portrait(hair_style="short")
    short_res = detector.detect(short_img, face_box)
    assert short_res.detected is True
    assert short_res.hair_bbox is not None
    short_ratio = short_res.hair_bbox[3] / float(face_box[3])

    long_img, _ = _make_synthetic_portrait(hair_style="long")
    long_res = detector.detect(long_img, face_box)
    assert long_res.detected is True
    assert long_res.hair_bbox is not None
    long_ratio = long_res.hair_bbox[3] / float(face_box[3])

    assert long_ratio > short_ratio + 0.45
    assert short_ratio <= 1.45
    assert long_ratio > 1.45

    low_contrast_img, _ = _make_synthetic_portrait(hair_style="low_contrast")
    low_res = detector.detect(low_contrast_img, face_box)
    assert low_res.detected is False


def test_analyzer_threshold_comparison_and_debug_overlay(monkeypatch):
    short_img, face_box = _make_synthetic_portrait(hair_style="short")
    long_img, _ = _make_synthetic_portrait(hair_style="long")

    def fake_detect(_self, frame):
        return FaceDetectionResult(
            detected=True,
            bbox=face_box,
            eyes=[],
            confidence=0.90,
            brightness=170.0,
            sharpness=120.0,
            status_code="OK",
            message="Face detected cleanly.",
        )

    monkeypatch.setattr("detection.face_detector.FaceDetector.detect", fake_detect)

    analyzer = HairMeasurementAnalyzer(hair_threshold=1.45, lighting_compensation=False)
    m_short, face_s, hair_s = analyzer.analyze(short_img)
    m_long, face_l, hair_l = analyzer.analyze(long_img)

    assert m_short.result == RESULT_WITHIN_LIMIT
    assert m_long.result == RESULT_ABOVE_LIMIT
    assert m_short.hair_ratio is not None and m_long.hair_ratio is not None
    assert m_long.hair_ratio > m_short.hair_ratio

    debug_img = analyzer.render_debug_overlay(long_img, m_long, hair_l, face_l)
    assert debug_img.shape == long_img.shape


def test_frame_processor_cooldown_and_uncertain_retries(isolated_env, monkeypatch):
    db_path, captures_dir = isolated_env
    init_db(db_path=db_path, schema_path=Config.SCHEMA_PATH)
    settings = get_settings(db_path=db_path)
    settings["cooldown_seconds"] = 12
    settings["uncertain_retry_count"] = 2

    now_time = [100.0]
    processor = FrameProcessor(
        db_path=db_path,
        captures_dir=captures_dir,
        clock=lambda: now_time[0],
    )

    short_img, face_box = _make_synthetic_portrait(hair_style="short")
    low_contrast_img, _ = _make_synthetic_portrait(hair_style="low_contrast")

    def fake_detect(_self, frame):
        return FaceDetectionResult(
            detected=True,
            bbox=face_box,
            eyes=[],
            confidence=0.90,
            brightness=170.0,
            sharpness=120.0,
            status_code="OK",
            message="OK",
        )

    monkeypatch.setattr("detection.face_detector.FaceDetector.detect", fake_detect)

    # Frame 1 stabilizes; Frame 2 captures & saves exactly ONE WITHIN_LIMIT record in auto_capture mode
    ev1 = processor.process_frame(short_img, settings, camera_id="CAM-0", auto_capture=True)
    assert ev1.saved_entry is None

    ev2 = processor.process_frame(short_img, settings, camera_id="CAM-0", auto_capture=True)
    assert ev2.saved_entry is not None
    assert ev2.saved_entry["result"] == RESULT_WITHIN_LIMIT

    # Subsequent frames inside cooldown must NOT create duplicate entries
    now_time[0] = 105.0
    ev3 = processor.process_frame(short_img, settings, camera_id="CAM-0", auto_capture=True)
    ev4 = processor.process_frame(short_img, settings, camera_id="CAM-0", auto_capture=True)
    assert ev3.saved_entry is None
    assert ev4.saved_entry is None
    assert ev4.cooldown_remaining > 0

    # Advance past cooldown and feed uncertain frames -> retries twice before saving UNCERTAIN
    now_time[0] = 113.0
    u1 = processor.process_frame(low_contrast_img, settings, camera_id="CAM-0", auto_capture=True)  # stabilize
    u2 = processor.process_frame(low_contrast_img, settings, camera_id="CAM-0", auto_capture=True)  # retry 1/2
    u3 = processor.process_frame(low_contrast_img, settings, camera_id="CAM-0", auto_capture=True)  # retry 2/2
    assert u1.saved_entry is None
    assert u2.saved_entry is None
    assert u3.saved_entry is None

    u4 = processor.process_frame(low_contrast_img, settings, camera_id="CAM-0", auto_capture=True)  # commit UNCERTAIN
    assert u4.saved_entry is not None
    assert u4.saved_entry["result"] == RESULT_UNCERTAIN

    listing = list_entries(db_path=db_path, captures_dir=captures_dir)
    assert listing["total"] == 2


def test_manual_check_mode_never_auto_captures_and_captures_on_click(isolated_env, monkeypatch):
    db_path, captures_dir = isolated_env
    init_db(db_path=db_path, schema_path=Config.SCHEMA_PATH)
    settings = get_settings(db_path=db_path)
    settings["uncertain_retry_count"] = 2

    processor = FrameProcessor(db_path=db_path, captures_dir=captures_dir)
    short_img, face_box = _make_synthetic_portrait(hair_style="short")
    low_contrast_img, _ = _make_synthetic_portrait(hair_style="low_contrast")

    def fake_detect(_self, frame):
        return FaceDetectionResult(
            detected=True,
            bbox=face_box,
            eyes=[],
            confidence=0.90,
            brightness=170.0,
            sharpness=120.0,
            status_code="OK",
            message="OK",
        )

    monkeypatch.setattr("detection.face_detector.FaceDetector.detect", fake_detect)

    # Passive live stream frames (default auto_capture=False) must NOT save anything
    for _ in range(5):
        ev = processor.process_frame(short_img, settings, camera_id="CAM-0")
        assert ev.person_present is True
        assert ev.saved_entry is None

    assert list_entries(db_path=db_path, captures_dir=captures_dir)["total"] == 0

    # Clicking Check retries uncertain frame and succeeds when next frame is clear
    frames = iter([low_contrast_img, short_img])
    saved, measurement, msg = processor.run_manual_check(
        lambda: next(frames, short_img),
        settings=settings,
        camera_id="CAM-0",
        retry_sleep_fn=lambda _s: None,
    )
    assert saved is not None
    assert saved["result"] == RESULT_WITHIN_LIMIT
    assert measurement is not None
    assert "Checked & saved" in msg
    assert list_entries(db_path=db_path, captures_dir=captures_dir)["total"] == 1

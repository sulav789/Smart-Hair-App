"""Normalized hair-extent measurement, threshold comparison, and debug visualization."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from detection.face_detector import FaceDetectionResult, FaceDetector
from detection.hair_detector import HairDetectionResult, HairDetector


RESULT_WITHIN_LIMIT = "WITHIN_LIMIT"
RESULT_ABOVE_LIMIT = "ABOVE_LIMIT"
RESULT_UNCERTAIN = "UNCERTAIN"

RESULT_LABELS = {
    RESULT_WITHIN_LIMIT: "Within Limit",
    RESULT_ABOVE_LIMIT: "Above Limit",
    RESULT_UNCERTAIN: "Uncertain",
}


@dataclass(slots=True)
class HairMeasurementResult:
    """Complete analysis outcome for a single camera frame."""

    result: str  # WITHIN_LIMIT | ABOVE_LIMIT | UNCERTAIN
    result_label: str
    hair_ratio: float | None
    threshold: float
    confidence: float
    detection_status: str
    message: str
    face_bbox: tuple[int, int, int, int] | None
    hair_bbox: tuple[int, int, int, int] | None
    crown_extension_ratio: float | None = None
    below_chin_ratio: float | None = None
    lateral_width_ratio: float | None = None


class HairMeasurementAnalyzer:
    """Runs FaceDetector -> HairDetector -> ratio calculation and threshold evaluation."""

    def __init__(
        self,
        hair_threshold: float = 1.45,
        min_face_size: int = 80,
        detection_sensitivity: float = 1.15,
        lighting_compensation: bool = True,
        min_combined_confidence: float = 0.45,
    ) -> None:
        self.hair_threshold = float(hair_threshold)
        self.min_combined_confidence = float(min_combined_confidence)
        self.face_detector = FaceDetector(
            min_face_size=min_face_size,
            scale_factor=detection_sensitivity,
            lighting_compensation=lighting_compensation,
        )
        self.hair_detector = HairDetector(
            min_confidence=0.40,
            lighting_compensation=lighting_compensation,
        )

    def analyze(self, frame: np.ndarray | None) -> tuple[HairMeasurementResult, FaceDetectionResult, HairDetectionResult | None]:
        """Analyze one BGR frame and classify visible hair extent."""
        face_res = self.face_detector.detect(frame)

        if not face_res.detected or face_res.bbox is None or face_res.status_code != "OK":
            measurement = HairMeasurementResult(
                result=RESULT_UNCERTAIN,
                result_label=RESULT_LABELS[RESULT_UNCERTAIN],
                hair_ratio=None,
                threshold=self.hair_threshold,
                confidence=face_res.confidence,
                detection_status=face_res.status_code,
                message=face_res.message,
                face_bbox=face_res.bbox,
                hair_bbox=None,
            )
            return measurement, face_res, None

        hair_res = self.hair_detector.detect(frame, face_res.bbox)
        fx, fy, fw, fh = face_res.bbox

        if not hair_res.detected or hair_res.hair_bbox is None:
            combined_conf = round(0.5 * face_res.confidence + 0.5 * hair_res.confidence, 3)
            measurement = HairMeasurementResult(
                result=RESULT_UNCERTAIN,
                result_label=RESULT_LABELS[RESULT_UNCERTAIN],
                hair_ratio=None,
                threshold=self.hair_threshold,
                confidence=combined_conf,
                detection_status=hair_res.status_code,
                message=hair_res.message,
                face_bbox=face_res.bbox,
                hair_bbox=hair_res.hair_bbox,
            )
            return measurement, face_res, hair_res

        hx, hy, hw, hh = hair_res.hair_bbox

        # Normalized vertical hair span relative to detected face height.
        # Note: This is a relative 2D image ratio, NOT a physical length in inches/cm.
        hair_ratio = round(hh / float(max(1, fh)), 3)
        crown_extension_ratio = round(max(0, fy - hy) / float(max(1, fh)), 3)
        below_chin_ratio = round(max(0, (hy + hh) - (fy + fh)) / float(max(1, fh)), 3)
        lateral_width_ratio = round(hw / float(max(1, fw)), 3)

        combined_conf = round(0.45 * face_res.confidence + 0.55 * hair_res.confidence, 3)

        if combined_conf < self.min_combined_confidence:
            result_code = RESULT_UNCERTAIN
            status_code = "LOW_OVERALL_CONFIDENCE"
            msg = "Detection confidence too low to classify reliably."
        elif hair_ratio > self.hair_threshold:
            result_code = RESULT_ABOVE_LIMIT
            status_code = "ABOVE_LIMIT"
            msg = f"Estimated hair ratio ({hair_ratio:.2f}) exceeds threshold ({self.hair_threshold:.2f})."
        else:
            result_code = RESULT_WITHIN_LIMIT
            status_code = "WITHIN_LIMIT"
            msg = f"Estimated hair ratio ({hair_ratio:.2f}) is within threshold ({self.hair_threshold:.2f})."

        measurement = HairMeasurementResult(
            result=result_code,
            result_label=RESULT_LABELS[result_code],
            hair_ratio=hair_ratio,
            threshold=self.hair_threshold,
            confidence=combined_conf,
            detection_status=status_code,
            message=msg,
            face_bbox=face_res.bbox,
            hair_bbox=hair_res.hair_bbox,
            crown_extension_ratio=crown_extension_ratio,
            below_chin_ratio=below_chin_ratio,
            lateral_width_ratio=lateral_width_ratio,
        )
        return measurement, face_res, hair_res

    @staticmethod
    def render_debug_overlay(
        frame: np.ndarray,
        measurement: HairMeasurementResult,
        hair_res: HairDetectionResult | None,
        face_res: FaceDetectionResult | None = None,
    ) -> np.ndarray:
        """Return a copy of frame annotated with face box, hair mask, boundaries, and metrics."""
        annotated = frame.copy()

        color_map = {
            RESULT_WITHIN_LIMIT: (40, 167, 69),   # Green (BGR)
            RESULT_ABOVE_LIMIT: (53, 67, 220),    # Red (BGR)
            RESULT_UNCERTAIN: (7, 179, 245),      # Amber (BGR)
        }
        accent = color_map.get(measurement.result, (200, 140, 40))

        # Overlay segmented hair mask in ROI if available
        if hair_res is not None and hair_res.hair_mask_roi is not None:
            rx, ry, rw, rh = hair_res.roi_bbox
            cv2.rectangle(annotated, (rx, ry), (rx + rw, ry + rh), (160, 160, 160), 1)
            mask = hair_res.hair_mask_roi > 0
            if mask.shape == (rh, rw):
                roi_view = annotated[ry : ry + rh, rx : rx + rw]
                overlay = roi_view.copy()
                overlay[mask] = accent
                cv2.addWeighted(overlay, 0.30, roi_view, 0.70, 0, roi_view)

            if hair_res.contour_points is not None:
                cv2.drawContours(annotated, [hair_res.contour_points], -1, accent, 2)

        # Draw hair bounding box and threshold reference line
        if measurement.hair_bbox is not None:
            hx, hy, hw, hh = measurement.hair_bbox
            cv2.rectangle(annotated, (hx, hy), (hx + hw, hy + hh), accent, 2)
            if measurement.face_bbox is not None:
                _, _, _, fh = measurement.face_bbox
                limit_y = int(hy + measurement.threshold * fh)
                if 0 <= limit_y < annotated.shape[0]:
                    cv2.line(annotated, (hx, limit_y), (hx + hw, limit_y), (0, 165, 255), 1, cv2.LINE_AA)
                    cv2.putText(
                        annotated,
                        f"Limit ({measurement.threshold:.2f}x)",
                        (hx, max(14, limit_y - 4)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.42,
                        (0, 165, 255),
                        1,
                        cv2.LINE_AA,
                    )

        # Draw face box and eyes
        if measurement.face_bbox is not None:
            fx, fy, fw, fh = measurement.face_bbox
            cv2.rectangle(annotated, (fx, fy), (fx + fw, fy + fh), (235, 130, 30), 2)
            cv2.putText(
                annotated,
                "Face",
                (fx, max(16, fy - 6)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (235, 130, 30),
                1,
                cv2.LINE_AA,
            )

        if face_res is not None:
            for ex, ey, ew, eh in face_res.eyes:
                cv2.rectangle(annotated, (ex, ey), (ex + ew, ey + eh), (255, 200, 90), 1)

        # Status header pill
        ratio_text = f"{measurement.hair_ratio:.2f}" if measurement.hair_ratio is not None else "N/A"
        banner_text = (
            f"{measurement.result_label.upper()} | Ratio: {ratio_text} "
            f"(Max {measurement.threshold:.2f}) | Conf: {measurement.confidence:.2f}"
        )
        cv2.rectangle(annotated, (0, 0), (annotated.shape[1], 30), (24, 32, 46), -1)
        cv2.putText(
            annotated,
            banner_text,
            (10, 20),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.52,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )
        return annotated

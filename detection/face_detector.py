"""Haar Cascade face detection and frame lighting/quality assessment."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


@dataclass(slots=True)
class FaceDetectionResult:
    """Structured output from face detection and quality evaluation."""

    detected: bool
    bbox: tuple[int, int, int, int] | None  # (x, y, w, h)
    eyes: list[tuple[int, int, int, int]]
    confidence: float
    brightness: float
    sharpness: float
    status_code: str
    message: str


class FaceDetector:
    """Detects a primary frontal face using OpenCV Haar Cascades."""

    def __init__(
        self,
        min_face_size: int = 80,
        scale_factor: float = 1.15,
        min_neighbors: int = 5,
        min_brightness: float = 40.0,
        max_brightness: float = 230.0,
        min_sharpness: float = 25.0,
        lighting_compensation: bool = True,
    ) -> None:
        self.min_face_size = max(40, int(min_face_size))
        self.scale_factor = max(1.05, min(1.5, float(scale_factor)))
        self.min_neighbors = max(3, int(min_neighbors))
        self.min_brightness = float(min_brightness)
        self.max_brightness = float(max_brightness)
        self.min_sharpness = float(min_sharpness)
        self.lighting_compensation = bool(lighting_compensation)

        cascade_dir = Path(cv2.data.haarcascades)
        face_xml = cascade_dir / "haarcascade_frontalface_default.xml"
        eye_xml = cascade_dir / "haarcascade_eye.xml"

        self._face_cascade = cv2.CascadeClassifier(str(face_xml))
        if self._face_cascade.empty():
            raise RuntimeError(f"Failed to load Haar cascade: {face_xml}")

        self._eye_cascade = cv2.CascadeClassifier(str(eye_xml))

    @staticmethod
    def preprocess_gray(frame: np.ndarray, lighting_compensation: bool) -> np.ndarray:
        """Convert BGR frame to grayscale and optionally normalize lighting with CLAHE."""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if lighting_compensation:
            clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
            gray = clahe.apply(gray)
        return gray

    def detect(self, frame: np.ndarray | None) -> FaceDetectionResult:
        """Analyze a BGR frame, validate image quality, and detect the primary face."""
        if frame is None or frame.size == 0:
            return FaceDetectionResult(
                detected=False,
                bbox=None,
                eyes=[],
                confidence=0.0,
                brightness=0.0,
                sharpness=0.0,
                status_code="INVALID_FRAME",
                message="Empty or invalid camera frame.",
            )

        raw_gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        brightness = float(np.mean(raw_gray))
        sharpness = float(cv2.Laplacian(raw_gray, cv2.CV_64F).var())

        if brightness < self.min_brightness:
            return FaceDetectionResult(
                detected=False,
                bbox=None,
                eyes=[],
                confidence=0.0,
                brightness=brightness,
                sharpness=sharpness,
                status_code="LOW_LIGHTING",
                message="Lighting is too dark for reliable face detection.",
            )

        if brightness > self.max_brightness:
            return FaceDetectionResult(
                detected=False,
                bbox=None,
                eyes=[],
                confidence=0.0,
                brightness=brightness,
                sharpness=sharpness,
                status_code="OVEREXPOSED",
                message="Frame is overexposed; reduce backlight or glare.",
            )

        processed_gray = self.preprocess_gray(frame, self.lighting_compensation)
        faces = self._face_cascade.detectMultiScale(
            processed_gray,
            scaleFactor=self.scale_factor,
            minNeighbors=self.min_neighbors,
            minSize=(self.min_face_size, self.min_face_size),
            flags=cv2.CASCADE_SCALE_IMAGE,
        )

        if len(faces) == 0:
            return FaceDetectionResult(
                detected=False,
                bbox=None,
                eyes=[],
                confidence=0.0,
                brightness=brightness,
                sharpness=sharpness,
                status_code="FACE_NOT_DETECTED",
                message="No frontal face detected in frame.",
            )

        # Pick the largest face (closest person to the entrance camera)
        h_img, w_img = frame.shape[:2]
        best_face = max(faces, key=lambda rect: int(rect[2]) * int(rect[3]))
        fx, fy, fw, fh = (int(best_face[0]), int(best_face[1]), int(best_face[2]), int(best_face[3]))

        # Check headroom and edge clearance so the crown and lower hair are visible
        if fy < int(0.08 * fh) or (fy + fh) > int(h_img - 0.10 * fh):
            return FaceDetectionResult(
                detected=True,
                bbox=(fx, fy, fw, fh),
                eyes=[],
                confidence=0.25,
                brightness=brightness,
                sharpness=sharpness,
                status_code="INSUFFICIENT_HEADROOM",
                message="Face is too close to the top or bottom edge to estimate hair boundaries.",
            )

        if fx < int(0.05 * fw) or (fx + fw) > int(w_img - 0.05 * fw):
            return FaceDetectionResult(
                detected=True,
                bbox=(fx, fy, fw, fh),
                eyes=[],
                confidence=0.25,
                brightness=brightness,
                sharpness=sharpness,
                status_code="FACE_NEAR_EDGE",
                message="Face is too close to the horizontal frame edge.",
            )

        if sharpness < self.min_sharpness:
            return FaceDetectionResult(
                detected=True,
                bbox=(fx, fy, fw, fh),
                eyes=[],
                confidence=0.30,
                brightness=brightness,
                sharpness=sharpness,
                status_code="BLURRY_FRAME",
                message="Frame is too blurry for reliable hair boundary estimation.",
            )

        # Optional eye confirmation inside upper face ROI to boost confidence
        detected_eyes: list[tuple[int, int, int, int]] = []
        if not self._eye_cascade.empty():
            upper_face = processed_gray[fy : fy + int(0.60 * fh), fx : fx + fw]
            eyes = self._eye_cascade.detectMultiScale(
                upper_face,
                scaleFactor=1.1,
                minNeighbors=4,
                minSize=(max(12, fw // 10), max(12, fh // 10)),
            )
            for ex, ey, ew, eh in eyes[:2]:
                detected_eyes.append((fx + int(ex), fy + int(ey), int(ew), int(eh)))

        # Compute face quality confidence [0.4, 1.0]
        face_center_x = fx + fw / 2.0
        center_offset = abs(face_center_x - w_img / 2.0) / max(1.0, w_img / 2.0)
        centrality_score = max(0.0, 1.0 - center_offset)
        size_score = min(1.0, fw / max(1.0, self.min_face_size * 1.8))
        sharpness_score = min(1.0, sharpness / 140.0)
        eye_bonus = 0.15 if len(detected_eyes) >= 1 else 0.0

        confidence = min(
            1.0,
            0.35 + 0.25 * centrality_score + 0.20 * size_score + 0.15 * sharpness_score + eye_bonus,
        )

        return FaceDetectionResult(
            detected=True,
            bbox=(fx, fy, fw, fh),
            eyes=detected_eyes,
            confidence=round(confidence, 3),
            brightness=round(brightness, 2),
            sharpness=round(sharpness, 2),
            status_code="OK",
            message="Face detected cleanly.",
        )

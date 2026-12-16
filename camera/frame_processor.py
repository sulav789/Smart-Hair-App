"""Frame processing state machine: live preview detection, manual check capture, retries, and cooldown."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np

from detection.measurement import (
    RESULT_UNCERTAIN,
    HairMeasurementAnalyzer,
    HairMeasurementResult,
)
from services.entry_service import save_entry

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class FrameProcessEvent:
    """Result of processing a single frame in the monitoring loop."""

    status_text: str
    person_present: bool
    cooldown_remaining: float
    saved_entry: dict[str, Any] | None
    measurement: HairMeasurementResult | None
    annotated_frame: np.ndarray


class FrameProcessor:
    """Handles live preview analysis and explicit manual Check captures (or optional auto mode)."""

    def __init__(
        self,
        *,
        db_path: str | Path | None = None,
        captures_dir: str | Path | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.db_path = db_path
        self.captures_dir = captures_dir
        self._clock = clock or time.monotonic

        self._cooldown_until: float = 0.0
        self._uncertain_attempts: int = 0
        self._pending_uncertain_frame: np.ndarray | None = None
        self._pending_uncertain_measurement: HairMeasurementResult | None = None
        self._consecutive_face_frames: int = 0
        self._last_entry: dict[str, Any] | None = None

    def reset(self) -> None:
        """Reset transient detection state when camera starts or stops."""
        self._cooldown_until = 0.0
        self._uncertain_attempts = 0
        self._pending_uncertain_frame = None
        self._pending_uncertain_measurement = None
        self._consecutive_face_frames = 0

    def cooldown_remaining(self) -> float:
        """Return remaining cooldown seconds (>= 0.0)."""
        return max(0.0, self._cooldown_until - self._clock())

    def _build_analyzer(self, settings: dict[str, Any]) -> HairMeasurementAnalyzer:
        return HairMeasurementAnalyzer(
            hair_threshold=float(settings.get("hair_threshold", 1.45)),
            min_face_size=int(settings.get("min_face_size", 80)),
            detection_sensitivity=float(settings.get("detection_sensitivity", 1.15)),
            lighting_compensation=bool(settings.get("lighting_compensation", 1)),
        )

    def _commit_entry(
        self,
        frame: np.ndarray,
        measurement: HairMeasurementResult,
        camera_id: str,
        cooldown_seconds: int,
    ) -> dict[str, Any]:
        entry = save_entry(
            frame=frame,
            measurement=measurement,
            camera_id=camera_id,
            db_path=self.db_path,
            captures_dir=self.captures_dir,
        )
        self._last_entry = entry
        self._cooldown_until = self._clock() + max(1, int(cooldown_seconds))
        self._uncertain_attempts = 0
        self._pending_uncertain_frame = None
        self._pending_uncertain_measurement = None
        self._consecutive_face_frames = 0
        return entry

    def run_manual_check(
        self,
        get_frame_fn: Callable[[], np.ndarray | None],
        settings: dict[str, Any],
        camera_id: str = "CAM-0",
        retry_sleep_fn: Callable[[float], None] | None = None,
    ) -> tuple[dict[str, Any] | None, HairMeasurementResult | None, str]:
        """Capture and analyze current frame on user 'Check' click, retrying uncertain frames."""
        analyzer = self._build_analyzer(settings)
        max_uncertain_retries = max(0, int(settings.get("uncertain_retry_count", 2)))
        cooldown_seconds = int(settings.get("cooldown_seconds", 12))
        sleep_fn = retry_sleep_fn or time.sleep

        last_frame: np.ndarray | None = None
        last_measurement: HairMeasurementResult | None = None

        for attempt in range(max_uncertain_retries + 1):
            frame = get_frame_fn()
            if frame is None or frame.size == 0:
                if last_frame is not None and last_measurement is not None:
                    break
                return None, None, "No camera frame available to check."

            last_frame = frame.copy()
            measurement, _, _ = analyzer.analyze(last_frame)
            last_measurement = measurement

            if measurement.result != RESULT_UNCERTAIN:
                saved = self._commit_entry(last_frame, measurement, camera_id, cooldown_seconds)
                return saved, measurement, f"Checked & saved: {saved['result_label']} ({saved['entry_code']})."

            if attempt < max_uncertain_retries:
                sleep_fn(0.12)

        assert last_frame is not None and last_measurement is not None
        saved = self._commit_entry(last_frame, last_measurement, camera_id, cooldown_seconds)
        return (
            saved,
            last_measurement,
            f"Checked & saved as Uncertain ({saved['entry_code']}): {last_measurement.message}",
        )

    def process_frame(
        self,
        frame: np.ndarray,
        settings: dict[str, Any],
        camera_id: str = "CAM-0",
        debug_override: bool | None = None,
        auto_capture: bool = False,
    ) -> FrameProcessEvent:
        """Analyze one camera frame for live preview; saves entries only if auto_capture=True."""
        analyzer = self._build_analyzer(settings)
        debug_mode = bool(settings.get("debug_mode", 0)) if debug_override is None else bool(debug_override)
        cooldown_seconds = int(settings.get("cooldown_seconds", 12))
        max_uncertain_retries = max(0, int(settings.get("uncertain_retry_count", 2)))

        try:
            measurement, face_res, hair_res = analyzer.analyze(frame)
        except Exception as exc:
            logger.exception("Frame analysis error: %s", exc)
            return FrameProcessEvent(
                status_text="Frame processing error recovered; monitoring continues.",
                person_present=False,
                cooldown_remaining=round(self.cooldown_remaining(), 1),
                saved_entry=None,
                measurement=None,
                annotated_frame=frame.copy(),
            )

        annotated = (
            analyzer.render_debug_overlay(frame, measurement, hair_res, face_res)
            if debug_mode
            else frame.copy()
        )

        remaining = self.cooldown_remaining()
        person_present = bool(face_res.detected)

        # Manual Check mode: preview & detect presence without auto-saving records
        if not auto_capture:
            if person_present:
                status = f"Person detected ({measurement.result_label}) — Click Check to capture"
            else:
                status = f"Camera active — {face_res.message} Click Check anytime to capture."
            return FrameProcessEvent(
                status_text=status,
                person_present=person_present,
                cooldown_remaining=0.0,
                saved_entry=None,
                measurement=measurement,
                annotated_frame=annotated,
            )

        # Optional auto_capture mode state machine
        if not person_present and self._pending_uncertain_frame is not None and self._pending_uncertain_measurement is not None:
            saved = self._commit_entry(
                self._pending_uncertain_frame,
                self._pending_uncertain_measurement,
                camera_id,
                cooldown_seconds,
            )
            return FrameProcessEvent(
                status_text=f"Saved Uncertain entry ({saved['entry_code']}). Cooldown active.",
                person_present=False,
                cooldown_remaining=round(self.cooldown_remaining(), 1),
                saved_entry=saved,
                measurement=measurement,
                annotated_frame=annotated,
            )

        if not person_present:
            self._consecutive_face_frames = 0
            if remaining > 0:
                status = f"Monitoring paused (cooldown {remaining:.1f}s remaining)"
            else:
                status = f"Monitoring active — {face_res.message}"
            return FrameProcessEvent(
                status_text=status,
                person_present=False,
                cooldown_remaining=round(remaining, 1),
                saved_entry=None,
                measurement=measurement,
                annotated_frame=annotated,
            )

        if remaining > 0:
            self._uncertain_attempts = 0
            self._pending_uncertain_frame = None
            self._pending_uncertain_measurement = None
            return FrameProcessEvent(
                status_text=f"Person detected — Cooldown active ({remaining:.1f}s remaining)",
                person_present=True,
                cooldown_remaining=round(remaining, 1),
                saved_entry=None,
                measurement=measurement,
                annotated_frame=annotated,
            )

        self._consecutive_face_frames += 1

        if self._consecutive_face_frames < 2 and self._uncertain_attempts == 0:
            return FrameProcessEvent(
                status_text="Person detected — stabilizing frame for capture...",
                person_present=True,
                cooldown_remaining=0.0,
                saved_entry=None,
                measurement=measurement,
                annotated_frame=annotated,
            )

        if measurement.result != RESULT_UNCERTAIN:
            saved = self._commit_entry(frame, measurement, camera_id, cooldown_seconds)
            return FrameProcessEvent(
                status_text=f"Captured {saved['result_label']} ({saved['entry_code']}). Cooldown started.",
                person_present=True,
                cooldown_remaining=round(self.cooldown_remaining(), 1),
                saved_entry=saved,
                measurement=measurement,
                annotated_frame=annotated,
            )

        if self._uncertain_attempts < max_uncertain_retries:
            self._uncertain_attempts += 1
            self._pending_uncertain_frame = frame.copy()
            self._pending_uncertain_measurement = measurement
            return FrameProcessEvent(
                status_text=(
                    f"Uncertain detection ({measurement.detection_status}); "
                    f"retrying capture ({self._uncertain_attempts}/{max_uncertain_retries})..."
                ),
                person_present=True,
                cooldown_remaining=0.0,
                saved_entry=None,
                measurement=measurement,
                annotated_frame=annotated,
            )

        saved = self._commit_entry(frame, measurement, camera_id, cooldown_seconds)
        return FrameProcessEvent(
            status_text=f"Saved Uncertain entry ({saved['entry_code']}) after retries. Cooldown started.",
            person_present=True,
            cooldown_remaining=round(self.cooldown_remaining(), 1),
            saved_entry=saved,
            measurement=measurement,
            annotated_frame=annotated,
        )

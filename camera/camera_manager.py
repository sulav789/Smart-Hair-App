"""Background OpenCV webcam manager with safe start/stop and Windows device fallback."""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from camera.frame_processor import FrameProcessor
from config import Config
from database.db import get_settings

logger = logging.getLogger(__name__)


def _open_capture_device(camera_index: int) -> tuple[cv2.VideoCapture | None, str | None]:
    """Try opening the webcam on Windows (DirectShow first, then default backend)."""
    backends = [cv2.CAP_DSHOW, cv2.CAP_ANY] if os.name == "nt" else [cv2.CAP_ANY]
    last_error = f"Unable to open camera index {camera_index}."

    for backend in backends:
        cap = cv2.VideoCapture(int(camera_index), backend)
        if not cap.isOpened():
            cap.release()
            continue

        cap.set(cv2.CAP_PROP_FRAME_WIDTH, Config.FRAME_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, Config.FRAME_HEIGHT)
        cap.set(cv2.CAP_PROP_FPS, Config.TARGET_FPS)

        # Verify at least one frame can actually be grabbed (catches permission/in-use errors)
        ok, frame = cap.read()
        if ok and frame is not None and frame.size > 0:
            return cap, None

        cap.release()
        last_error = (
            f"Camera {camera_index} opened but returned no frames. "
            "It may already be in use by another app or blocked by Windows privacy settings."
        )

    return None, last_error


def probe_available_cameras(max_index: int = 4, active_index: int | None = None) -> list[dict[str, Any]]:
    """Probe camera indices 0..max_index without disrupting an actively running index."""
    devices: list[dict[str, Any]] = []
    for idx in range(max_index + 1):
        if active_index is not None and idx == active_index:
            devices.append({"index": idx, "label": f"Camera {idx} (Currently Active)", "available": True})
            continue
        cap, _ = _open_capture_device(idx)
        if cap is not None:
            cap.release()
            devices.append({"index": idx, "label": f"Camera {idx}", "available": True})
    return devices


class CameraManager:
    """Thread-safe background webcam capture and monitoring coordinator."""

    def __init__(self, db_path: str | Path | None = None, captures_dir: str | Path | None = None) -> None:
        self.db_path = db_path
        self.captures_dir = captures_dir
        self._lock = threading.Lock()
        self._check_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._processor = FrameProcessor(db_path=db_path, captures_dir=captures_dir)

        self._running = False
        self._status = "stopped"  # stopped | starting | running | error
        self._error_message: str | None = None
        self._camera_index: int = Config.DEFAULT_CAMERA_INDEX
        self._debug_mode_override: bool | None = None

        self._latest_raw_frame: np.ndarray | None = None
        self._latest_jpeg: bytes | None = None
        self._detection_status_text: str = "Camera stopped"
        self._cooldown_remaining: float = 0.0
        self._person_present: bool = False
        self._latest_entry: dict[str, Any] | None = None
        self._last_measurement: dict[str, Any] | None = None

    @staticmethod
    def _build_placeholder_jpeg(message: str) -> bytes:
        """Render a clean status frame when the webcam is stopped or unavailable."""
        canvas = np.full((360, 640, 3), (241, 245, 249), dtype=np.uint8)
        cv2.rectangle(canvas, (18, 18), (622, 342), (203, 213, 225), 2)
        cv2.putText(
            canvas,
            "Smart Hair-Length Monitor",
            (40, 150),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.85,
            (30, 41, 59),
            2,
            cv2.LINE_AA,
        )
        cv2.putText(
            canvas,
            message[:58],
            (40, 195),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (71, 85, 105),
            1,
            cv2.LINE_AA,
        )
        ok, encoded = cv2.imencode(".jpg", canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        return encoded.tobytes() if ok else b""

    def start(self, camera_index: int | None = None) -> tuple[bool, str]:
        """Start the background webcam capture thread."""
        with self._lock:
            if self._running and self._thread and self._thread.is_alive():
                return True, f"Camera {self._camera_index} is already running."

            settings = get_settings(self.db_path)
            selected_index = int(camera_index if camera_index is not None else settings["camera_index"])
            self._camera_index = selected_index
            self._status = "starting"
            self._error_message = None
            self._detection_status_text = f"Initializing camera {selected_index}..."
            self._stop_event.clear()
            self._processor.reset()

        cap, err = _open_capture_device(selected_index)
        if cap is None:
            with self._lock:
                self._running = False
                self._status = "error"
                self._error_message = err or f"Camera {selected_index} is unavailable."
                self._detection_status_text = self._error_message
                self._latest_jpeg = self._build_placeholder_jpeg("Webcam unavailable")
            return False, self._error_message

        with self._lock:
            self._running = True
            self._status = "running"
            self._error_message = None
            self._detection_status_text = "Camera active — monitoring entrance"
            self._thread = threading.Thread(
                target=self._capture_loop,
                args=(cap, selected_index),
                name=f"WebcamMonitor-{selected_index}",
                daemon=True,
            )
            self._thread.start()

        return True, f"Camera {selected_index} started successfully."

    def stop(self) -> tuple[bool, str]:
        """Stop the background webcam capture thread and release the device."""
        self._stop_event.set()
        thread_to_join: threading.Thread | None = None
        with self._lock:
            thread_to_join = self._thread

        if thread_to_join and thread_to_join.is_alive():
            thread_to_join.join(timeout=3.5)

        with self._lock:
            self._running = False
            self._thread = None
            self._status = "stopped"
            self._person_present = False
            self._cooldown_remaining = 0.0
            self._latest_raw_frame = None
            self._detection_status_text = "Camera stopped"
            self._latest_jpeg = self._build_placeholder_jpeg("Camera is stopped. Click Start Camera to begin.")
            self._processor.reset()

        return True, "Camera stopped."

    def _get_latest_raw_frame(self) -> np.ndarray | None:
        with self._lock:
            return None if self._latest_raw_frame is None else self._latest_raw_frame.copy()

    def trigger_check(self) -> tuple[bool, str, dict[str, Any] | None]:
        """Manually capture and analyze the current person in frame when Check is clicked."""
        with self._lock:
            if not self._running:
                return False, "Camera is not running. Start the camera before clicking Check.", None
            camera_id = f"CAM-{self._camera_index}"

        if not self._check_lock.acquire(blocking=False):
            return False, "A check is already in progress. Please wait a moment.", None

        try:
            settings = get_settings(self.db_path)
            saved, measurement, msg = self._processor.run_manual_check(
                self._get_latest_raw_frame,
                settings=settings,
                camera_id=camera_id,
            )
            if saved is None:
                return False, msg, None

            with self._lock:
                self._latest_entry = saved
                self._detection_status_text = msg
                if measurement is not None:
                    self._last_measurement = {
                        "result": measurement.result,
                        "result_label": measurement.result_label,
                        "hair_ratio": measurement.hair_ratio,
                        "threshold": measurement.threshold,
                        "confidence": measurement.confidence,
                        "status": measurement.detection_status,
                    }
            return True, msg, saved
        except Exception as exc:
            logger.exception("Manual check failed: %s", exc)
            return False, f"Failed to check current frame: {exc}", None
        finally:
            self._check_lock.release()

    def set_debug_mode(self, enabled: bool | None) -> None:
        """Override debug overlay rendering live without restarting the camera."""
        with self._lock:
            self._debug_mode_override = enabled

    def get_available_cameras(self) -> list[dict[str, Any]]:
        """List detected camera indices safely."""
        with self._lock:
            active_idx = self._camera_index if self._running else None
        return probe_available_cameras(max_index=4, active_index=active_idx)

    def get_status(self) -> dict[str, Any]:
        """Return thread-safe snapshot of camera and detection state for frontend polling."""
        with self._lock:
            return {
                "running": self._running,
                "status": self._status,
                "error_message": self._error_message,
                "camera_index": self._camera_index,
                "camera_id": f"CAM-{self._camera_index}",
                "detection_status": self._detection_status_text,
                "cooldown_remaining": self._cooldown_remaining,
                "person_present": self._person_present,
                "latest_entry": self._latest_entry,
                "last_measurement": self._last_measurement,
                "debug_mode_override": self._debug_mode_override,
            }

    def get_latest_jpeg(self) -> bytes:
        """Return the latest encoded JPEG frame (or a placeholder when stopped)."""
        with self._lock:
            if self._latest_jpeg is not None:
                return self._latest_jpeg
        return self._build_placeholder_jpeg("Camera is stopped. Click Start Camera to begin.")

    def _capture_loop(self, cap: cv2.VideoCapture, camera_index: int) -> None:
        """Continuous background loop reading and analyzing webcam frames."""
        camera_id = f"CAM-{camera_index}"
        consecutive_failures = 0
        last_settings_refresh = 0.0
        settings = get_settings(self.db_path)

        try:
            while not self._stop_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None or frame.size == 0:
                    consecutive_failures += 1
                    if consecutive_failures >= 15:
                        with self._lock:
                            self._running = False
                            self._status = "error"
                            self._error_message = (
                                f"Lost connection to Camera {camera_index}. "
                                "Check USB cable or Windows camera permissions."
                            )
                            self._detection_status_text = self._error_message
                            self._latest_jpeg = self._build_placeholder_jpeg("Camera connection lost")
                        break
                    time.sleep(0.08)
                    continue

                consecutive_failures = 0

                # Refresh settings every ~1.5 seconds without hammering SQLite every frame
                now_mono = time.monotonic()
                if now_mono - last_settings_refresh >= 1.5:
                    try:
                        settings = get_settings(self.db_path)
                        last_settings_refresh = now_mono
                    except Exception as exc:
                        logger.warning("Failed to refresh settings in camera loop: %s", exc)

                with self._lock:
                    self._latest_raw_frame = frame.copy()
                    debug_override = self._debug_mode_override

                event = self._processor.process_frame(
                    frame,
                    settings=settings,
                    camera_id=camera_id,
                    debug_override=debug_override,
                    auto_capture=False,
                )

                enc_ok, encoded = cv2.imencode(
                    ".jpg",
                    event.annotated_frame,
                    [int(cv2.IMWRITE_JPEG_QUALITY), 82],
                )

                with self._lock:
                    if enc_ok:
                        self._latest_jpeg = encoded.tobytes()
                    self._detection_status_text = event.status_text
                    self._cooldown_remaining = event.cooldown_remaining
                    self._person_present = event.person_present
                    if event.saved_entry is not None:
                        self._latest_entry = event.saved_entry
                    if event.measurement is not None:
                        self._last_measurement = {
                            "result": event.measurement.result,
                            "result_label": event.measurement.result_label,
                            "hair_ratio": event.measurement.hair_ratio,
                            "threshold": event.measurement.threshold,
                            "confidence": event.measurement.confidence,
                            "status": event.measurement.detection_status,
                        }

                # Throttle loop to ~15 FPS so CPU usage stays modest on a laptop
                time.sleep(0.06)
        except Exception as exc:
            logger.exception("Unexpected camera loop failure: %s", exc)
            with self._lock:
                self._running = False
                self._status = "error"
                self._error_message = f"Camera monitoring encountered an error: {exc}"
                self._detection_status_text = self._error_message
                self._latest_jpeg = self._build_placeholder_jpeg("Camera error occurred")
        finally:
            cap.release()

"""Traditional computer-vision visible hair region segmentation and boundary estimation.

Limitations & Assumptions:
- Uses relative 2D image regions around a detected frontal face.
- Adapts to different hair colors by sampling the crown/temple region above the forehead
  and contrasting it against sampled skin (YCrCb) and upper-corner background (LAB).
- Excludes skin, non-connected background regions, and torso regions disconnected across the neck.
- Returns low confidence / UNCERTAIN if hair-to-background contrast or boundary edge support
  is insufficient (e.g., dark hair against an unlit dark wall or heavy occlusion).
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(slots=True)
class HairDetectionResult:
    """Segmented visible hair region and boundary quality indicators."""

    detected: bool
    hair_bbox: tuple[int, int, int, int] | None  # (x, y, w, h) in full frame coords
    roi_bbox: tuple[int, int, int, int]  # (rx, ry, rw, rh) search window in full frame coords
    hair_mask_roi: np.ndarray | None  # uint8 binary mask (0 or 255) matching roi_bbox size
    contour_points: np.ndarray | None  # Primary hair contour in full frame coords
    confidence: float
    edge_support: float
    background_contrast: float
    status_code: str
    message: str


class HairDetector:
    """Estimates visible hair boundaries around a detected face using classical CV."""

    def __init__(
        self,
        min_confidence: float = 0.42,
        lighting_compensation: bool = True,
    ) -> None:
        self.min_confidence = float(min_confidence)
        self.lighting_compensation = bool(lighting_compensation)

    @staticmethod
    def _normalize_bgr(frame: np.ndarray, lighting_compensation: bool) -> np.ndarray:
        """Apply mild LAB L-channel CLAHE so shadows are softened without shifting hue."""
        if not lighting_compensation:
            return frame
        lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))
        l_norm = clahe.apply(l_ch)
        merged = cv2.merge((l_norm, a_ch, b_ch))
        return cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)

    @staticmethod
    def _build_skin_mask(roi_bgr: np.ndarray, face_local: tuple[int, int, int, int]) -> np.ndarray:
        """Build an adaptive YCrCb skin mask calibrated from the central face patch."""
        fx, fy, fw, fh = face_local
        roi_h, roi_w = roi_bgr.shape[:2]
        ycrcb = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2YCrCb)

        # Sample central cheek/nose/forehead region inside detected face
        sx1 = max(0, fx + int(0.25 * fw))
        sx2 = min(roi_w, fx + int(0.75 * fw))
        sy1 = max(0, fy + int(0.28 * fh))
        sy2 = min(roi_h, fy + int(0.75 * fh))

        skin_sample = ycrcb[sy1:sy2, sx1:sx2]
        if skin_sample.size > 0:
            mean_cr = float(np.mean(skin_sample[:, :, 1]))
            mean_cb = float(np.mean(skin_sample[:, :, 2]))
            std_cr = max(8.0, float(np.std(skin_sample[:, :, 1])))
            std_cb = max(8.0, float(np.std(skin_sample[:, :, 2])))

            cr_low = max(125, int(mean_cr - 2.6 * std_cr))
            cr_high = min(185, int(mean_cr + 2.6 * std_cr))
            cb_low = max(70, int(mean_cb - 2.6 * std_cb))
            cb_high = min(135, int(mean_cb + 2.6 * std_cb))
        else:
            cr_low, cr_high = 133, 173
            cb_low, cb_high = 77, 127

        adaptive_skin = cv2.inRange(
            ycrcb,
            np.array([25, cr_low, cb_low], dtype=np.uint8),
            np.array([245, cr_high, cb_high], dtype=np.uint8),
        )
        # Protect interior core face box (eyes/nose/mouth/cheeks) from being treated as hair
        core_x1 = max(0, fx + int(0.14 * fw))
        core_x2 = min(roi_w, fx + int(0.86 * fw))
        core_y1 = max(0, fy + int(0.18 * fh))
        core_y2 = min(roi_h, fy + int(0.95 * fh))
        adaptive_skin[core_y1:core_y2, core_x1:core_x2] = 255

        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        return cv2.morphologyEx(adaptive_skin, cv2.MORPH_CLOSE, kernel)

    @staticmethod
    def _sample_background_lab(
        roi_lab: np.ndarray,
        face_local: tuple[int, int, int, int],
    ) -> tuple[np.ndarray, float]:
        """Sample upper-left and upper-right outer strips as background reference."""
        fx, fy, fw, fh = face_local
        roi_h, roi_w = roi_lab.shape[:2]

        bg_patches: list[np.ndarray] = []
        top_limit = min(roi_h, max(10, fy + int(0.35 * fh)))
        left_end = max(0, fx - int(0.28 * fw))
        right_start = min(roi_w, fx + int(1.28 * fw))

        if left_end >= 6:
            bg_patches.append(roi_lab[0:top_limit, 0:left_end].reshape(-1, 3))
        if (roi_w - right_start) >= 6:
            bg_patches.append(roi_lab[0:top_limit, right_start:roi_w].reshape(-1, 3))
        if fy > int(0.45 * fh):
            bg_patches.append(roi_lab[0 : max(4, fy - int(0.45 * fh)), :].reshape(-1, 3))

        if not bg_patches:
            # Fallback to outer 6-pixel border
            border = np.concatenate(
                [
                    roi_lab[0:6, :, :].reshape(-1, 3),
                    roi_lab[:, 0:6, :].reshape(-1, 3),
                    roi_lab[:, -6:, :].reshape(-1, 3),
                ],
                axis=0,
            )
            bg_pixels = border.astype(np.float32)
        else:
            bg_pixels = np.vstack(bg_patches).astype(np.float32)

        bg_median = np.median(bg_pixels, axis=0)
        bg_spread = float(np.mean(np.std(bg_pixels, axis=0)))
        return bg_median, bg_spread

    def detect(self, frame: np.ndarray, face_bbox: tuple[int, int, int, int]) -> HairDetectionResult:
        """Segment visible hair around face_bbox and return boundary estimates."""
        h_img, w_img = frame.shape[:2]
        fx, fy, fw, fh = face_bbox

        # Define search ROI around the head and upper shoulders
        rx1 = max(0, int(fx - 0.60 * fw))
        rx2 = min(w_img, int(fx + 1.60 * fw))
        ry1 = max(0, int(fy - 0.72 * fh))
        ry2 = min(h_img, int(fy + 2.35 * fh))
        roi_bbox = (rx1, ry1, rx2 - rx1, ry2 - ry1)

        if roi_bbox[2] < 40 or roi_bbox[3] < 40:
            return HairDetectionResult(
                detected=False,
                hair_bbox=None,
                roi_bbox=roi_bbox,
                hair_mask_roi=None,
                contour_points=None,
                confidence=0.0,
                edge_support=0.0,
                background_contrast=0.0,
                status_code="ROI_TOO_SMALL",
                message="Search region around face is too small.",
            )

        norm_frame = self._normalize_bgr(frame, self.lighting_compensation)
        roi_bgr = norm_frame[ry1:ry2, rx1:rx2]
        roi_blurred = cv2.GaussianBlur(roi_bgr, (5, 5), 0)
        roi_lab = cv2.cvtColor(roi_blurred, cv2.COLOR_BGR2LAB).astype(np.float32)

        face_local = (fx - rx1, fy - ry1, fw, fh)
        lfx, lfy, lfw, lfh = face_local
        roi_h, roi_w = roi_bgr.shape[:2]

        # 1. Skin exclusion mask
        skin_mask = self._build_skin_mask(roi_blurred, face_local)

        # 2. Background LAB reference model
        bg_median, bg_spread = self._sample_background_lab(roi_lab, face_local)
        # Weight L slightly less than chroma? Actually hair contrast is often strong in L too
        bg_dist = np.linalg.norm(roi_lab - bg_median.reshape(1, 1, 3), axis=2)
        fg_thresh = max(20.0, min(40.0, 18.0 + 1.15 * bg_spread))
        foreground_mask = (bg_dist > fg_thresh).astype(np.uint8) * 255
        foreground_mask[skin_mask > 0] = 0

        # 3. Sample hair appearance in crown/temple anchor zone above/beside forehead
        anchor_mask = np.zeros((roi_h, roi_w), dtype=np.uint8)
        cx1 = max(0, lfx - int(0.15 * lfw))
        cx2 = min(roi_w, lfx + int(1.15 * lfw))
        cy1 = max(0, lfy - int(0.45 * lfh))
        cy2 = min(roi_h, lfy + int(0.25 * lfh))
        anchor_mask[cy1:cy2, cx1:cx2] = 255
        # Add temple flanking strips
        tx_left1 = max(0, lfx - int(0.28 * lfw))
        tx_left2 = max(0, lfx + int(0.10 * lfw))
        tx_right1 = min(roi_w, lfx + int(0.90 * lfw))
        tx_right2 = min(roi_w, lfx + int(1.28 * lfw))
        ty1 = max(0, lfy - int(0.10 * lfh))
        ty2 = min(roi_h, lfy + int(0.75 * lfh))
        anchor_mask[ty1:ty2, tx_left1:tx_left2] = 255
        anchor_mask[ty1:ty2, tx_right1:tx_right2] = 255

        seed_pixels_mask = (anchor_mask > 0) & (foreground_mask > 0) & (skin_mask == 0)
        seed_count = int(np.count_nonzero(seed_pixels_mask))

        # Edge map for boundary verification and texture discrimination
        gray_roi = cv2.cvtColor(roi_blurred, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray_roi, 45, 130)

        if seed_count < max(25, int(0.015 * lfw * lfh)):
            return HairDetectionResult(
                detected=False,
                hair_bbox=None,
                roi_bbox=roi_bbox,
                hair_mask_roi=None,
                contour_points=None,
                confidence=0.15,
                edge_support=0.0,
                background_contrast=0.0,
                status_code="HAIR_NOT_CLEAR",
                message="Insufficient contrast between head/crown region and background.",
            )

        seed_lab = roi_lab[seed_pixels_mask]
        hair_median = np.median(seed_lab, axis=0)
        hair_std = np.maximum(np.std(seed_lab, axis=0), np.array([14.0, 9.0, 9.0], dtype=np.float32))
        background_contrast = float(np.linalg.norm(hair_median - bg_median))

        if background_contrast < 18.0:
            return HairDetectionResult(
                detected=False,
                hair_bbox=None,
                roi_bbox=roi_bbox,
                hair_mask_roi=None,
                contour_points=None,
                confidence=0.20,
                edge_support=0.0,
                background_contrast=round(background_contrast, 2),
                status_code="LOW_HAIR_CONTRAST",
                message="Hair color is too close to the background for reliable boundary estimation.",
            )

        # 4. Compute hair similarity mask (normalized Mahalanobis-like LAB distance to hair seed)
        diff = (roi_lab - hair_median.reshape(1, 1, 3)) / (hair_std.reshape(1, 1, 3) * 2.4)
        hair_dist = np.linalg.norm(diff, axis=2)

        # Candidate hair pixels must look like the crown hair seed, differ from background, and not be skin
        candidate = ((hair_dist <= 1.35) & (foreground_mask > 0) & (skin_mask == 0)).astype(np.uint8) * 255

        # Suppress torso/clothing below chin across central chest unless connected down along sides
        chest_y = min(roi_h, lfy + int(1.22 * lfh))
        neck_x1 = max(0, lfx + int(0.18 * lfw))
        neck_x2 = min(roi_w, lfx + int(0.82 * lfw))
        # Center-chest clothing guard: in central neck/chest strip, require stricter match to crown hair
        if chest_y < roi_h and neck_x2 > neck_x1:
            strict_chest = (hair_dist[chest_y:roi_h, neck_x1:neck_x2] <= 0.85) & (
                foreground_mask[chest_y:roi_h, neck_x1:neck_x2] > 0
            )
            # Also require edge/texture or side continuity; mask out low-confidence center clothing
            candidate[chest_y:roi_h, neck_x1:neck_x2] = (strict_chest.astype(np.uint8)) * 255

        # Morphological cleanup
        open_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        close_k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        candidate = cv2.morphologyEx(candidate, cv2.MORPH_OPEN, open_k)
        candidate = cv2.morphologyEx(candidate, cv2.MORPH_CLOSE, close_k)

        # 5. Connected-component filtering: keep ONLY components overlapping the head anchor zone
        num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(candidate, connectivity=8)
        hair_mask = np.zeros_like(candidate)
        min_component_area = max(35, int(0.02 * lfw * lfh))

        for label_idx in range(1, num_labels):
            area = int(stats[label_idx, cv2.CC_STAT_AREA])
            if area < min_component_area:
                continue
            comp_mask = labels == label_idx
            # Must touch the head anchor zone (crown/temples)
            if np.any(comp_mask & (anchor_mask > 0)):
                hair_mask[comp_mask] = 255

        hair_area = int(np.count_nonzero(hair_mask))
        if hair_area < min_component_area:
            return HairDetectionResult(
                detected=False,
                hair_bbox=None,
                roi_bbox=roi_bbox,
                hair_mask_roi=hair_mask,
                contour_points=None,
                confidence=0.25,
                edge_support=0.0,
                background_contrast=round(background_contrast, 2),
                status_code="HAIR_BOUNDARY_NOT_DETECTED",
                message="Could not isolate a contiguous hair boundary around the head.",
            )

        # 6. Guard against background bleed (if mask floods outer edges of ROI excessively)
        border_touch = (
            int(np.count_nonzero(hair_mask[0:3, :]))
            + int(np.count_nonzero(hair_mask[:, 0:3]))
            + int(np.count_nonzero(hair_mask[:, -3:]))
        )
        max_border = int(0.45 * (roi_w + 2 * roi_h))
        if border_touch > max_border or (hair_area / float(roi_w * roi_h)) > 0.65:
            return HairDetectionResult(
                detected=False,
                hair_bbox=None,
                roi_bbox=roi_bbox,
                hair_mask_roi=hair_mask,
                contour_points=None,
                confidence=0.22,
                edge_support=0.0,
                background_contrast=round(background_contrast, 2),
                status_code="BACKGROUND_BLEED",
                message="Background or shadows bled into hair region; cannot isolate boundary reliably.",
            )

        # 7. Extract contours and validate edge support along the outer boundary
        contours, _ = cv2.findContours(hair_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return HairDetectionResult(
                detected=False,
                hair_bbox=None,
                roi_bbox=roi_bbox,
                hair_mask_roi=hair_mask,
                contour_points=None,
                confidence=0.20,
                edge_support=0.0,
                background_contrast=round(background_contrast, 2),
                status_code="NO_CONTOUR",
                message="No valid hair contour extracted.",
            )

        # Combine valid contours into an overall bounding box and primary contour
        all_pts = np.vstack(contours)
        hx, hy, hw, hh = cv2.boundingRect(all_pts)
        largest_contour = max(contours, key=cv2.contourArea)

        # Check gradient edge support along the segmented boundary
        boundary_ring = cv2.dilate(hair_mask, open_k) - cv2.erode(hair_mask, open_k)
        dilated_edges = cv2.dilate(edges, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)))
        boundary_pixels = int(np.count_nonzero(boundary_ring))
        supported_pixels = int(np.count_nonzero((boundary_ring > 0) & (dilated_edges > 0)))
        edge_support = supported_pixels / float(max(1, boundary_pixels))

        # Confidence combines contrast, edge support, and plausible area proportion
        contrast_score = min(1.0, background_contrast / 55.0)
        edge_score = min(1.0, edge_support / 0.35)
        area_ratio = hair_area / float(max(1, lfw * lfh))
        plausibility = 1.0 if 0.08 <= area_ratio <= 2.8 else 0.55

        confidence = min(1.0, (0.45 * contrast_score + 0.35 * edge_score + 0.20 * plausibility))

        if confidence < self.min_confidence:
            return HairDetectionResult(
                detected=False,
                hair_bbox=(rx1 + hx, ry1 + hy, hw, hh),
                roi_bbox=roi_bbox,
                hair_mask_roi=hair_mask,
                contour_points=largest_contour + np.array([[[rx1, ry1]]]),
                confidence=round(confidence, 3),
                edge_support=round(edge_support, 3),
                background_contrast=round(background_contrast, 2),
                status_code="LOW_BOUNDARY_CONFIDENCE",
                message="Hair boundary contrast or edge definition is too weak for a reliable decision.",
            )

        # Translate primary contour to full-frame coordinates
        full_contours = [c + np.array([[[rx1, ry1]]]) for c in contours]
        merged_contour = max(full_contours, key=cv2.contourArea)

        return HairDetectionResult(
            detected=True,
            hair_bbox=(rx1 + hx, ry1 + hy, hw, hh),
            roi_bbox=roi_bbox,
            hair_mask_roi=hair_mask,
            contour_points=merged_contour,
            confidence=round(confidence, 3),
            edge_support=round(edge_support, 3),
            background_contrast=round(background_contrast, 2),
            status_code="OK",
            message="Visible hair boundary estimated.",
        )

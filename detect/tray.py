from dataclasses import dataclass, field
from typing import Any, ClassVar

import cv2
import numpy as np

from utils.image_codec import resize_image_max_edge

from .base import register_detector
from .tray_recipe import TrayRecipe
from .tray_signals import band_span, stem_center, white_transition


# Numeric and geometry helpers
def _round_and_clamp_int(v: Any, lo: int, hi: int) -> int:
    x = round(float(v))
    return lo if x < lo else min(x, hi)


def _clamp_span_inclusive(lo: Any, hi: Any, vmin: int, vmax: int) -> tuple[int, int]:
    lo_i = _round_and_clamp_int(lo, vmin, vmax)
    hi_i = _round_and_clamp_int(hi, vmin, vmax)
    if hi_i <= lo_i:
        hi_i = min(vmax, lo_i + 1)
    return lo_i, hi_i


def _clamp_span_exclusive(
    lo: Any, hi: Any, vmin: int, vmax_excl: int
) -> tuple[int, int]:
    lo_i = _round_and_clamp_int(lo, vmin, max(vmin, vmax_excl - 1))
    hi_i = _round_and_clamp_int(hi, vmin, vmax_excl)
    if hi_i <= lo_i:
        hi_i = min(vmax_excl, lo_i + 1)
    return lo_i, hi_i


def _rect_from_inclusive(
    x0: int, y0: int, x1: int, y1: int
) -> tuple[int, int, int, int]:
    x0 = int(x0)
    y0 = int(y0)
    x1 = int(x1)
    y1 = int(y1)
    return (
        x0,
        y0,
        max(1, x1 - x0 + 1),
        max(1, y1 - y0 + 1),
    )


@dataclass(slots=True)
class _SlotRoi:
    row: int
    col: int
    x: int
    y: int
    w: int
    h: int

    @property
    def rect(self) -> tuple[int, int, int, int]:
        return (self.x, self.y, self.w, self.h)


@dataclass(slots=True)
class SlotReading(_SlotRoi):
    """Measurements in source pixels. None means the stage was not reached."""

    contrast: float | None = None
    height_delta_px: float | None = None
    band_width_px: int | None = None
    offset_px: float | None = None


@dataclass(slots=True)
class _SlotInspectionState:
    reading: SlotReading
    row: int
    col: int
    roi_rect: tuple[int, int, int, int]  # x,y,w,h
    x_stem_center: float  # full-image x (float)
    y_stem_bottom_anchor: int  # full-image y
    roi_hsv: np.ndarray  # ROI HSV image
    y_junction_line: int | None = None


@dataclass(frozen=True, slots=True)
class SlotFailure:
    code: str
    row: int
    col: int
    deviation_px: float | None = None


@dataclass(slots=True)
class TrayInspection:
    ok: bool
    message: str
    overlay: np.ndarray | None
    code: str
    failures: list[SlotFailure] = field(default_factory=list)
    readings: list[SlotReading] = field(default_factory=list)

    def station_data(self, width: int, height: int) -> dict:
        """Keep the operator payload small. Only failures need a focus region."""
        readings = {(slot.row, slot.col): slot for slot in self.readings}
        issues = []
        for failure in self.failures:
            slot = readings[failure.row, failure.col]
            issues.append(
                {
                    "row": slot.row,
                    "col": slot.col,
                    "code": failure.code,
                    "deviation_px": failure.deviation_px,
                    "band_width_px": slot.band_width_px,
                    "roi": [
                        slot.x / width,
                        slot.y / height,
                        slot.w / width,
                        slot.h / height,
                    ],
                }
            )
        return {"tray": {"slots": len(self.readings), "issues": issues}}


@dataclass
class _TrayResults:
    failures: list[SlotFailure] = field(default_factory=list)
    readings: list[SlotReading] = field(default_factory=list)

    def consider(
        self, code: str, row: int, col: int, deviation_px: float | None = None
    ) -> None:
        self.failures.append(SlotFailure(code, row, col, deviation_px))


@dataclass
class _OverlayRecorder:
    detector: Any
    enabled: bool
    ops: list[tuple[str, tuple]] = field(default_factory=list)

    def _push(self, kind: str, *args: Any) -> None:
        if self.enabled:
            self.ops.append((kind, args))

    def rect(
        self,
        rect: tuple[int, int, int, int],
        color: tuple[int, int, int],
        thickness: int | None = None,
    ) -> None:
        self._push("rect", rect, color, thickness)

    def center(self, cx: int, cy: int, color: tuple[int, int, int]) -> None:
        self._push("center", int(cx), int(cy), color)

    def cross(self, cx: int, cy: int, color: tuple[int, int, int]) -> None:
        self._push("cross", int(cx), int(cy), color)

    def junction_line(
        self, x: int, w: int, y: int, color: tuple[int, int, int]
    ) -> None:
        self._push("junction_line", int(x), int(w), int(y), color)

    def mask_overlay(
        self,
        x: int,
        y: int,
        mask_u8: np.ndarray,
        color: tuple[int, int, int],
        alpha: float = 0.35,
    ) -> None:
        self._push("mask_overlay", int(x), int(y), mask_u8, color, float(alpha))

    def render(self, img: np.ndarray | None) -> None:
        if not self.enabled or img is None or not self.ops:
            return
        draw_ops = {
            "rect": self.detector._draw_rect,
            "center": self.detector._draw_center,
            "cross": self.detector._draw_cross,
            "junction_line": self.detector._draw_junction_line,
            "mask_overlay": self.detector._draw_mask_overlay,
        }
        for kind, args in self.ops:
            drawer = draw_ops.get(kind)
            if drawer is not None:
                drawer(img, *args)


@register_detector("wego_tray")
@register_detector("tray")
class TrayDetector:
    """
    Tray inspection with one horizontal pair of anchors per row.

    - Overlay uses input image as the base.
    - Cumulative drawing: green marks keep even if later stages fail.
    """

    _FAIL_STAGE_PRIORITY: ClassVar[dict[str, int]] = {
        "STEM_NOT_FOUND_NG": 0,
        "JUNCTION_LINE_NOT_FOUND_NG": 1,
        "JUNCTION_LINE_HEIGHT_NG": 2,
        "COLOR_BAND_NOT_FOUND_NG": 3,
        "COLOR_BAND_ALIGNMENT_NG": 4,
    }

    # Public API and pipeline
    def __init__(
        self,
        params: dict,
        generate_overlay: bool = True,
        input_pixel_format: str | None = None,
        preview_max_edge: int = 1280,
    ):
        self.recipe = TrayRecipe(params)
        self.params = self.recipe.params
        self.generate_overlay = bool(generate_overlay)
        self.preview_max_edge = max(0, int(preview_max_edge))
        if input_pixel_format and input_pixel_format.lower() != "bgr8":
            raise ValueError("tray requires camera.capture_output_format=bgr8")

    def detect(self, img: np.ndarray):
        """Keep the runtime's four-value detector contract."""
        result = self.inspect(img)
        return result.ok, result.message, result.overlay, result.code

    def inspect(self, img: np.ndarray) -> TrayInspection:
        if img is None or img.size == 0:
            return TrayInspection(False, "Error: empty image", None, "ERROR")
        if img.ndim != 3 or img.shape[2] != 3 or img.dtype != np.uint8:
            return TrayInspection(
                False,
                f"Error: expected BGR8 image HxWx3, got shape={img.shape}",
                None,
                "ERROR",
            )
        img_h, img_w = img.shape[:2]
        try:
            slot_rois = self.slot_rois(img_w, img_h)
        except ValueError as exc:
            return TrayInspection(False, str(exc), None, "ERROR")

        overlay_img = img.copy() if self.generate_overlay else None
        overlay = _OverlayRecorder(detector=self, enabled=overlay_img is not None)
        results = _TrayResults()
        slots_stem_ok = self._locate_stem_stage(img, slot_rois, overlay, results)
        slots_junction_line_ok = self._process_junction_line_stage(
            slots_stem_ok, overlay, results
        )
        self._process_color_band_stage(slots_junction_line_ok, overlay, results)
        overlay.render(overlay_img)
        if overlay_img is not None:
            overlay_img = resize_image_max_edge(overlay_img, self.preview_max_edge)
        return self._finalize_result(overlay_img, results)

    def _finalize_result(self, overlay_img: np.ndarray | None, results: _TrayResults):
        if not results.failures:
            return TrayInspection(
                True, "OK", overlay_img, "OK", readings=results.readings
            )
        failures = sorted(
            results.failures,
            key=lambda f: (f.row, f.col, self._FAIL_STAGE_PRIORITY.get(f.code, 99)),
        )
        first = failures[0]
        return TrayInspection(
            False,
            f"NG: {first.code} r={first.row} c={first.col}",
            overlay_img,
            first.code,
            failures,
            results.readings,
        )

    def _keep_largest_component_inplace(self, mask_u8: np.ndarray) -> None:
        num, labels, stats, _ = cv2.connectedComponentsWithStats(
            mask_u8, connectivity=8
        )
        if num <= 1:
            mask_u8.fill(0)
            return
        if num == 2:
            return
        # Skip label 0 (background)
        areas = stats[1:, cv2.CC_STAT_AREA]
        if areas.size == 0:
            mask_u8.fill(0)
            return
        largest_label = int(1 + int(np.argmax(areas)))
        mask_u8.fill(0)
        mask_u8[labels == largest_label] = 255

    def slot_rois(self, img_w: int, img_h: int) -> list[_SlotRoi]:
        self.recipe.check_image(img_w, img_h)
        slot_layout_cfg = self.recipe.layout
        slot_rois: list[_SlotRoi] = []
        roi_w = slot_layout_cfg.roi_width_px
        roi_h = slot_layout_cfg.roi_height_px
        for row_idx in range(slot_layout_cfg.rows):
            cols = slot_layout_cfg.slots_per_row[row_idx]
            x_left, y_top = slot_layout_cfg.left_anchors[row_idx]
            x_right, _ = slot_layout_cfg.right_anchors[row_idx]
            x_step = 0.0 if cols <= 1 else (x_right - x_left) / float(cols - 1)
            for col_idx in range(cols):
                x = round(x_left + col_idx * x_step)
                slot_rois.append(
                    _SlotRoi(
                        row=row_idx,
                        col=col_idx,
                        x=x,
                        y=y_top,
                        w=roi_w,
                        h=roi_h,
                    )
                )
        return slot_rois

    def _junction_line_search_strip_spans(
        self, cx_in_roi: float, roi_w: int
    ) -> tuple[int, int, int, int]:
        junction_line_cfg = self.recipe.junction
        cx_i = _round_and_clamp_int(cx_in_roi, 0, roi_w - 1)
        outer_radius = int(junction_line_cfg.outer_radius_px)
        inner_exclude_radius = int(junction_line_cfg.inner_exclude_radius_px)
        lx0, lx1 = _clamp_span_exclusive(
            cx_i - outer_radius, cx_i - inner_exclude_radius, 0, roi_w
        )
        rx0, rx1 = _clamp_span_exclusive(
            cx_i + inner_exclude_radius, cx_i + outer_radius, 0, roi_w
        )
        return lx0, lx1, rx0, rx1

    def _draw_rect(
        self,
        img: np.ndarray,
        rect: tuple[int, int, int, int],
        color: tuple[int, int, int],
        thickness: int | None = None,
    ) -> None:
        x, y, w, h = rect
        cv2.rectangle(
            img,
            (int(x), int(y)),
            (int(x + w - 1), int(y + h - 1)),
            color,
            thickness=max(
                1,
                int(
                    self.recipe.result.stroke_width_px
                    if thickness is None
                    else thickness
                ),
            ),
        )

    def _draw_center(
        self, img: np.ndarray, cx: int, cy: int, color: tuple[int, int, int]
    ) -> None:
        r = max(1, int(self.recipe.result.stroke_width_px))
        cv2.circle(img, (int(cx), int(cy)), r, color, thickness=-1)

    def _draw_cross(
        self, img: np.ndarray, cx: int, cy: int, color: tuple[int, int, int]
    ) -> None:
        arm = max(2, int(self.recipe.result.stroke_width_px) * 2)
        t = max(1, int(self.recipe.result.stroke_width_px))
        cv2.line(
            img,
            (int(cx - arm), int(cy - arm)),
            (int(cx + arm), int(cy + arm)),
            color,
            thickness=t,
        )
        cv2.line(
            img,
            (int(cx - arm), int(cy + arm)),
            (int(cx + arm), int(cy - arm)),
            color,
            thickness=t,
        )

    def _draw_junction_line(
        self, img: np.ndarray, x: int, w: int, y: int, color: tuple[int, int, int]
    ) -> None:
        cv2.line(
            img,
            (int(x), int(y)),
            (int(x + w), int(y)),
            color,
            thickness=self.recipe.result.stroke_width_px,
        )

    def _draw_mask_overlay(
        self,
        img: np.ndarray,
        x: int,
        y: int,
        mask_u8: np.ndarray,
        color: tuple[int, int, int],
        alpha: float = 0.35,
    ) -> None:
        if mask_u8 is None or mask_u8.size == 0:
            return
        h, w = mask_u8.shape[:2]
        roi = img[y : y + h, x : x + w]
        if roi.shape[:2] != (h, w):
            return
        m = mask_u8 > 0
        if not bool(np.any(m)):
            return
        color_img = np.empty_like(roi)
        color_img[:] = color
        blended = cv2.addWeighted(roi, 1.0 - float(alpha), color_img, float(alpha), 0.0)
        roi[m] = blended[m]

    def _record_slot_failure(
        self,
        overlay: _OverlayRecorder,
        results: _TrayResults,
        code: str,
        row: int,
        col: int,
        rect: tuple[int, int, int, int] | None = None,
        rects: list[tuple[int, int, int, int]] | None = None,
    ) -> None:
        if rect is not None:
            overlay.rect(rect, self.recipe.result.ng_bgr)
        if rects:
            for r in rects:
                overlay.rect(r, self.recipe.result.ng_bgr)
        results.consider(code, row, col)

    # Detection stages: stem
    def _locate_stem_stage(
        self,
        img: np.ndarray,
        slot_rois: list[_SlotRoi],
        overlay: _OverlayRecorder,
        results: _TrayResults,
    ) -> list[_SlotInspectionState]:
        stem_cfg = self.recipe.stem
        debug_overlay_cfg = self.recipe.debug
        overlay_cfg = self.recipe.result
        slots_stem_ok: list[_SlotInspectionState] = []

        for slot_roi in slot_rois:
            r, c = slot_roi.row, slot_roi.col
            reading = SlotReading(r, c, *slot_roi.rect)
            results.readings.append(reading)
            x, y, w, h = slot_roi.rect
            roi_bgr = img[y : y + h, x : x + w]
            roi_hsv = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2HSV)
            stem_mask_raw = cv2.inRange(roi_hsv, stem_cfg.hsv_lower, stem_cfg.hsv_upper)
            self._keep_largest_component_inplace(stem_mask_raw)

            if debug_overlay_cfg.stem_mask:
                overlay.mask_overlay(
                    x,
                    y,
                    stem_mask_raw,
                    debug_overlay_cfg.mask_overlay_bgr,
                    alpha=0.55,
                )

            center = stem_center(
                stem_mask_raw, stem_cfg.min_area_px, stem_cfg.bottom_exclude_percentile
            )
            if center is None:
                self._record_slot_failure(
                    overlay, results, "STEM_NOT_FOUND_NG", r, c, rect=slot_roi.rect
                )
                continue
            stem_cx_roi, stem_cy_roi, y_stem_bottom_anchor = center
            overlay.center(
                round(x + stem_cx_roi), round(y + stem_cy_roi), overlay_cfg.ok_bgr
            )

            slots_stem_ok.append(
                _SlotInspectionState(
                    reading=reading,
                    row=r,
                    col=c,
                    roi_rect=(x, y, w, h),
                    x_stem_center=float(x + stem_cx_roi),
                    y_stem_bottom_anchor=int(y + y_stem_bottom_anchor),
                    roi_hsv=roi_hsv,
                )
            )
        return slots_stem_ok

    # Detection stages: junction line
    def _locate_junction_line_candidates(
        self,
        slots_stem_ok: list[_SlotInspectionState],
        overlay: _OverlayRecorder,
        results: _TrayResults,
    ) -> tuple[list[_SlotInspectionState], list[list[int]]]:
        junction_line_cfg = self.recipe.junction
        debug_overlay_cfg = self.recipe.debug
        slots_junction_line_located: list[_SlotInspectionState] = []
        junction_line_y_by_row: list[list[int]] = [
            [] for _ in range(self.recipe.layout.rows)
        ]

        for slot in slots_stem_ok:
            x, y, w, h = slot.roi_rect
            junction_line_white_row_cfg = junction_line_cfg.white_row_cfgs[slot.row]
            search_y0, search_y1 = _clamp_span_inclusive(
                slot.y_stem_bottom_anchor - junction_line_cfg.y_from_anchor_up_px,
                slot.y_stem_bottom_anchor + junction_line_cfg.y_from_anchor_down_px,
                y,
                y + h - 1,
            )
            lx0, lx1, rx0, rx1 = self._junction_line_search_strip_spans(
                slot.x_stem_center - x, w
            )
            search_strip_rects = [
                _rect_from_inclusive(x + lx0, search_y0, x + lx1 - 1, search_y1),
                _rect_from_inclusive(x + rx0, search_y0, x + rx1 - 1, search_y1),
            ]

            if debug_overlay_cfg.junction_line:
                for rect in search_strip_rects:
                    overlay.rect(rect, debug_overlay_cfg.guide_bgr, thickness=1)

            search_y0_roi, search_y1_roi = _clamp_span_inclusive(
                search_y0 - y, search_y1 - y, 0, h - 1
            )
            junction_window_hsv = slot.roi_hsv[search_y0_roi : search_y1_roi + 1, :]
            junction_white_mask = cv2.inRange(
                junction_window_hsv,
                junction_line_white_row_cfg.lower,
                junction_line_white_row_cfg.upper,
            )
            # Build a single virtual search region by concatenating the left/right
            # strips. All later row-wise operations work on this merged region.
            merged_search_strips_white_mask = np.concatenate(
                (junction_white_mask[:, lx0:lx1], junction_white_mask[:, rx0:rx1]),
                axis=1,
            )
            candidate = white_transition(
                merged_search_strips_white_mask,
                junction_line_cfg.split_min_rows_above,
                junction_line_cfg.split_min_rows_below,
                junction_line_cfg.split_smooth_window_rows,
            )
            contrast = candidate[1] if candidate else None
            slot.reading.contrast = contrast
            # A flat or reversed transition is not a usable height reference.
            if (
                candidate is None
                or contrast <= 0
                or contrast < junction_line_cfg.min_contrast
            ):
                self._record_slot_failure(
                    overlay,
                    results,
                    "JUNCTION_LINE_NOT_FOUND_NG",
                    slot.row,
                    slot.col,
                    rects=search_strip_rects,
                )
                continue

            slot.y_junction_line = search_y0 + candidate[0]
            slots_junction_line_located.append(slot)
            junction_line_y_by_row[slot.row].append(int(slot.y_junction_line))

        return slots_junction_line_located, junction_line_y_by_row

    def _validate_junction_line_height_stage(
        self,
        slots_junction_line_located: list[_SlotInspectionState],
        junction_line_y_by_row: list[list[int]],
        overlay: _OverlayRecorder,
        results: _TrayResults,
    ) -> list[_SlotInspectionState]:
        junction_line_cfg = self.recipe.junction
        overlay_cfg = self.recipe.result
        junction_line_height_baseline_by_row: list[float | None] = [
            float(np.median(ys)) if ys else None for ys in junction_line_y_by_row
        ]

        slots_junction_line_ok: list[_SlotInspectionState] = []
        for slot in slots_junction_line_located:
            junction_line_height_baseline = junction_line_height_baseline_by_row[
                slot.row
            ]
            x, y, w, h = slot.roi_rect
            if junction_line_height_baseline is None:
                self._record_slot_failure(
                    overlay,
                    results,
                    "JUNCTION_LINE_NOT_FOUND_NG",
                    slot.row,
                    slot.col,
                    rect=(x, y, w, h),
                )
                continue

            lx0, lx1, rx0, rx1 = self._junction_line_search_strip_spans(
                slot.x_stem_center - x, w
            )
            # Draw only on left/right strips to avoid covering the center feature.
            line_segments = [
                (x + lx0, max(0, lx1 - lx0 - 1)),
                (x + rx0, max(0, rx1 - rx0 - 1)),
            ]

            y_junction_line = (
                int(slot.y_junction_line) if slot.y_junction_line is not None else y
            )
            slot.reading.height_delta_px = (
                y_junction_line - junction_line_height_baseline
            )
            junction_line_height_abs_deviation_px = abs(slot.reading.height_delta_px)
            junction_line_height_ok = junction_line_height_abs_deviation_px <= float(
                junction_line_cfg.height_check_max_deviation_px
            )
            line_color = (
                overlay_cfg.ok_bgr if junction_line_height_ok else overlay_cfg.ng_bgr
            )
            for seg_x, seg_w in line_segments:
                overlay.junction_line(seg_x, seg_w, y_junction_line, line_color)
            if not junction_line_height_ok:
                results.consider(
                    "JUNCTION_LINE_HEIGHT_NG",
                    slot.row,
                    slot.col,
                    junction_line_height_abs_deviation_px,
                )
                continue
            slots_junction_line_ok.append(slot)

        return slots_junction_line_ok

    def _process_junction_line_stage(
        self,
        slots_stem_ok: list[_SlotInspectionState],
        overlay: _OverlayRecorder,
        results: _TrayResults,
    ) -> list[_SlotInspectionState]:
        slots_junction_line_located, junction_line_y_by_row = (
            self._locate_junction_line_candidates(slots_stem_ok, overlay, results)
        )
        return self._validate_junction_line_height_stage(
            slots_junction_line_located,
            junction_line_y_by_row,
            overlay,
            results,
        )

    # Detection stages: color band
    def _color_band_search_window(
        self, slot: _SlotInspectionState
    ) -> tuple[int, int, int, int, tuple[int, int, int, int]]:
        color_band_cfg = self.recipe.band
        x, y, w, h = slot.roi_rect
        y_junction_line = slot.y_junction_line
        if y_junction_line is None:
            raise ValueError("slot.y_junction_line must be set before color band stage")
        x1_max = x + w - 1
        y1_max = y + h - 1
        y0f, y1f = _clamp_span_inclusive(
            int(y_junction_line) + color_band_cfg.y_below_junction_line_from_px,
            int(y_junction_line) + color_band_cfg.y_below_junction_line_to_px,
            y,
            y1_max,
        )
        xc = _round_and_clamp_int(slot.x_stem_center, x, x1_max)
        x0f, x1f = _clamp_span_inclusive(
            xc - color_band_cfg.x_radius_from_stem_center_px,
            xc + color_band_cfg.x_radius_from_stem_center_px,
            x,
            x1_max,
        )
        return x0f, y0f, x1f, y1f, _rect_from_inclusive(x0f, y0f, x1f, y1f)

    def _find_color_band_span_in_window(
        self,
        slot: _SlotInspectionState,
        x0f: int,
        y0f: int,
        x1f: int,
        y1f: int,
    ) -> tuple[int, int] | None:
        color_band_cfg = self.recipe.band
        x, y, w, h = slot.roi_rect
        lx0, lx1 = _clamp_span_inclusive(x0f - x, x1f - x, 0, w - 1)
        ly0, ly1 = _clamp_span_inclusive(y0f - y, y1f - y, 0, h - 1)
        roi_hsv = slot.roi_hsv[ly0 : ly1 + 1, lx0 : lx1 + 1]
        run = band_span(
            roi_hsv,
            color_band_cfg.hue_low,
            color_band_cfg.hue_high,
            color_band_cfg.saturation_threshold,
            color_band_cfg.saturation_smooth_window_cols,
        )
        if run is None:
            slot.reading.band_width_px = 0
            return None

        left, right = run
        width = right - left + 1
        slot.reading.band_width_px = width
        width_too_narrow = width < int(color_band_cfg.width_check_min_px)
        width_too_wide = int(color_band_cfg.width_check_max_px) > 0 and width > int(
            color_band_cfg.width_check_max_px
        )
        if width_too_narrow or width_too_wide:
            return None
        return int(x0f + left), int(x0f + right)

    def _color_band_reference_x(
        self, slot: _SlotInspectionState, slot_count: int
    ) -> float:
        color_band_cfg = self.recipe.band
        t = 0.0 if slot_count <= 1 else float(slot.col) / float(slot_count - 1)
        edge_shift_px = float(color_band_cfg.alignment_reference_x_shift_px)
        base_shift = (-edge_shift_px) + (2.0 * edge_shift_px) * t
        return float(slot.x_stem_center) + base_shift

    def _process_color_band_stage(
        self,
        slots_junction_line_ok: list[_SlotInspectionState],
        overlay: _OverlayRecorder,
        results: _TrayResults,
    ) -> None:
        debug_overlay_cfg = self.recipe.debug
        overlay_cfg = self.recipe.result
        slots_per_row = self.recipe.layout.slots_per_row
        for slot in slots_junction_line_ok:
            if slot.y_junction_line is None:
                results.consider("JUNCTION_LINE_NOT_FOUND_NG", slot.row, slot.col)
                continue
            x0f, y0f, x1f, y1f, color_band_search_rect = self._color_band_search_window(
                slot
            )

            if debug_overlay_cfg.color_band:
                overlay.rect(
                    color_band_search_rect,
                    debug_overlay_cfg.guide_bgr,
                    thickness=1,
                )

            if y1f <= y0f or x1f <= x0f:
                self._record_slot_failure(
                    overlay,
                    results,
                    "COLOR_BAND_NOT_FOUND_NG",
                    slot.row,
                    slot.col,
                    rect=color_band_search_rect,
                )
                continue

            span = self._find_color_band_span_in_window(
                slot,
                x0f,
                y0f,
                x1f,
                y1f,
            )
            if span is None:
                self._record_slot_failure(
                    overlay,
                    results,
                    "COLOR_BAND_NOT_FOUND_NG",
                    slot.row,
                    slot.col,
                    rect=color_band_search_rect,
                )
                continue

            xL, xR = span
            x_color_band_center = float((xL + xR) / 2.0)
            y_color_band_center = round((y0f + y1f) / 2.0)
            x_color_band_center_i = round(x_color_band_center)

            if debug_overlay_cfg.color_band:
                overlay.rect(
                    _rect_from_inclusive(xL, y0f, xL, y1f),
                    debug_overlay_cfg.guide_bgr,
                    thickness=1,
                )
                overlay.rect(
                    _rect_from_inclusive(xR, y0f, xR, y1f),
                    debug_overlay_cfg.guide_bgr,
                    thickness=1,
                )

            overlay.center(
                x_color_band_center_i,
                int(y_color_band_center),
                overlay_cfg.ok_bgr,
            )
            slot_count = int(slots_per_row[slot.row])
            reference = self._color_band_reference_x(slot, slot_count)
            slot.reading.offset_px = x_color_band_center - reference
            if abs(slot.reading.offset_px) > self.recipe.band.alignment_tolerance_px:
                overlay.cross(
                    x_color_band_center_i,
                    int(y_color_band_center),
                    overlay_cfg.ng_bgr,
                )
                results.consider(
                    "COLOR_BAND_ALIGNMENT_NG",
                    slot.row,
                    slot.col,
                    abs(slot.reading.offset_px),
                )


__all__ = ["SlotFailure", "SlotReading", "TrayDetector", "TrayInspection"]

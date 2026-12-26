"""Tray inspection shared by the station, replay and browser tuner."""

from dataclasses import dataclass, field
from statistics import median

import cv2
import numpy as np

from utils.image_codec import resize_image_max_edge

from .base import register_detector
from .tray_overlay import Rect, TrayOverlay
from .tray_recipe import TrayRecipe
from .tray_signals import band_span, stem_center, white_transition


def _span(start: int, stop: int, size: int, *, minimum: int = 1) -> tuple[int, int]:
    """Clip a half-open slice to the ROI, retaining the last pixel at the edge."""
    start = max(0, min(start, size - 1))
    return start, min(size, max(start + minimum, stop))


@dataclass(frozen=True, slots=True)
class SlotFailure:
    code: str
    row: int
    col: int
    deviation_px: float | None = None


@dataclass(slots=True)
class SlotReading:
    """Measurements in source pixels. None means the stage was not reached."""

    row: int
    col: int
    x: int
    y: int
    w: int
    h: int
    contrast: float | None = None
    height_delta_px: float | None = None
    band_width_px: int | None = None
    offset_px: float | None = None

    @property
    def rect(self) -> Rect:
        return self.x, self.y, self.w, self.h

    def failure(self, code: str, deviation: float | None = None) -> SlotFailure:
        return SlotFailure(code, self.row, self.col, deviation)


@dataclass(slots=True)
class _Stem:
    slot: SlotReading
    hsv: np.ndarray
    center_x: float
    bottom_y: int


@dataclass(slots=True)
class _Junction:
    stem: _Stem
    y: int
    strips: tuple[Rect, Rect]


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


@register_detector("wego_tray")
@register_detector("tray")
class TrayDetector:
    """Inspect one horizontal row of slots per anchor pair."""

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
            readings = self.slot_rois(img_w, img_h)
        except ValueError as exc:
            return TrayInspection(False, str(exc), None, "ERROR")

        overlay = TrayOverlay(img, self.recipe, self.generate_overlay)
        failures = self._inspect_slots(img, readings, overlay)
        preview = overlay.image
        if preview is not None:
            preview = resize_image_max_edge(preview, self.preview_max_edge)
        if not failures:
            return TrayInspection(True, "OK", preview, "OK", readings=readings)
        # A failed slot leaves the pipeline immediately, so each has one cause.
        failures.sort(key=lambda f: (f.row, f.col))
        first = failures[0]
        return TrayInspection(
            False,
            f"NG: {first.code} r={first.row} c={first.col}",
            preview,
            first.code,
            failures,
            readings,
        )

    def _inspect_slots(
        self, img: np.ndarray, readings: list[SlotReading], overlay: TrayOverlay
    ) -> list[SlotFailure]:
        failures: list[SlotFailure] = []
        stems = []
        for slot in readings:
            stem = self._stem(img, slot, overlay)
            if stem is None:
                failures.append(slot.failure("STEM_NOT_FOUND_NG"))
            else:
                stems.append(stem)

        # Finish each drawing layer across the tray before starting the next one.
        # This preserves annotation order even when neighbouring ROIs overlap.
        rows: list[list[_Junction]] = [[] for _ in self.recipe.layout.slots_per_row]
        for stem in stems:
            junction = self._junction(stem, overlay)
            if junction is None:
                failures.append(stem.slot.failure("JUNCTION_LINE_NOT_FOUND_NG"))
            else:
                rows[stem.slot.row].append(junction)

        for junction in self._check_heights(rows, overlay, failures):
            failure = self._check_band(junction, overlay)
            if failure:
                failures.append(failure)
        return failures

    def slot_rois(self, img_w: int, img_h: int) -> list[SlotReading]:
        self.recipe.check_image(img_w, img_h)
        layout = self.recipe.layout
        slots = []
        for row, count in enumerate(layout.slots_per_row):
            left, y = layout.left_anchors[row]
            right, _ = layout.right_anchors[row]
            step = (right - left) / max(1, count - 1)
            for col in range(count):
                x = round(left + col * step)
                slots.append(
                    SlotReading(
                        row, col, x, y, layout.roi_width_px, layout.roi_height_px
                    )
                )
        return slots

    def _stem(
        self, img: np.ndarray, slot: SlotReading, overlay: TrayOverlay
    ) -> _Stem | None:
        cfg = self.recipe.stem
        x, y, w, h = slot.rect
        hsv = cv2.cvtColor(img[y : y + h, x : x + w], cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, cfg.hsv_lower, cfg.hsv_upper)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        if count > 2:  # label zero is the background
            largest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
            mask[labels != largest] = 0
        overlay.stem_mask(x, y, mask)
        center = stem_center(mask, cfg.min_area_px, cfg.bottom_exclude_percentile)
        if center is None:
            overlay.outline(slot.rect)
            return None
        cx, cy, bottom = center
        overlay.center(round(x + cx), round(y + cy))
        return _Stem(slot, hsv, x + cx, y + bottom)

    def _junction(self, stem: _Stem, overlay: TrayOverlay) -> _Junction | None:
        cfg = self.recipe.junction
        x, y, w, h = stem.slot.rect
        bottom = stem.bottom_y - y
        top, stop = _span(
            bottom - cfg.y_from_anchor_up_px,
            bottom + cfg.y_from_anchor_down_px + 1,
            h,
            minimum=2,
        )
        cx = round(stem.center_x - x)
        outer, inner = cfg.outer_radius_px, cfg.inner_exclude_radius_px
        l0, l1 = _span(cx - outer, cx - inner, w)
        r0, r1 = _span(cx + inner, cx + outer, w)
        strips = (
            (x + l0, y + top, l1 - l0, stop - top),
            (x + r0, y + top, r1 - r0, stop - top),
        )
        if self.recipe.debug.junction_line:
            for strip in strips:
                overlay.outline(strip, guide=True)

        white = cfg.white_row_cfgs[stem.slot.row]
        mask = cv2.inRange(stem.hsv[top:stop], white.lower, white.upper)
        candidate = white_transition(
            np.concatenate((mask[:, l0:l1], mask[:, r0:r1]), axis=1),
            cfg.split_min_rows_above,
            cfg.split_min_rows_below,
            cfg.split_smooth_window_rows,
        )
        if candidate is not None:
            offset, contrast = candidate
            stem.slot.contrast = contrast
            if contrast > 0 and contrast >= cfg.min_contrast:
                return _Junction(stem, y + top + offset, strips)
        for strip in strips:
            overlay.outline(strip)
        return None

    def _check_heights(
        self,
        rows: list[list[_Junction]],
        overlay: TrayOverlay,
        failures: list[SlotFailure],
    ) -> list[_Junction]:
        accepted = []
        limit = self.recipe.junction.height_check_max_deviation_px
        for row in rows:
            if not row:
                continue
            baseline = float(median(j.y for j in row))
            for junction in row:
                slot = junction.stem.slot
                slot.height_delta_px = junction.y - baseline
                deviation = abs(slot.height_delta_px)
                overlay.junction(junction.strips, junction.y, deviation <= limit)
                if deviation > limit:
                    failures.append(slot.failure("JUNCTION_LINE_HEIGHT_NG", deviation))
                else:
                    accepted.append(junction)
        return accepted

    def _check_band(
        self, junction: _Junction, overlay: TrayOverlay
    ) -> SlotFailure | None:
        cfg = self.recipe.band
        stem = junction.stem
        slot = stem.slot
        x, y, w, h = slot.rect
        # Round in source coordinates before translating into the slot.
        cx = round(stem.center_x) - x
        radius = cfg.x_radius_from_stem_center_px
        x0, x1 = _span(cx - radius, cx + radius + 1, w, minimum=2)
        line = junction.y - y
        y0, y1 = _span(
            line + cfg.y_below_junction_line_from_px,
            line + cfg.y_below_junction_line_to_px + 1,
            h,
            minimum=2,
        )
        window = (x + x0, y + y0, x1 - x0, y1 - y0)
        if self.recipe.debug.color_band:
            overlay.outline(window, guide=True)
        span = self._band_span(slot, stem.hsv[y0:y1, x0:x1])
        if span is None:
            overlay.outline(window)
            return slot.failure("COLOR_BAND_NOT_FOUND_NG")

        left, right = (x + x0 + i for i in span)
        if self.recipe.debug.color_band:
            for edge in (left, right):
                overlay.outline((edge, y + y0, 1, y1 - y0), guide=True)
        center = (left + right) / 2.0
        count = self.recipe.layout.slots_per_row[slot.row]
        t = slot.col / max(1, count - 1)
        shift = cfg.alignment_reference_x_shift_px
        reference = stem.center_x + (-shift + 2.0 * shift * t)
        slot.offset_px = center - reference
        deviation = abs(slot.offset_px)
        misaligned = deviation > cfg.alignment_tolerance_px
        overlay.center(
            round(center), round(y + (y0 + y1 - 1) / 2), misaligned=misaligned
        )
        if misaligned:
            return slot.failure("COLOR_BAND_ALIGNMENT_NG", deviation)
        return None

    def _band_span(self, slot: SlotReading, hsv: np.ndarray) -> tuple[int, int] | None:
        if min(hsv.shape[:2]) < 2:
            return None
        cfg = self.recipe.band
        span = band_span(
            hsv,
            cfg.hue_low,
            cfg.hue_high,
            cfg.saturation_threshold,
            cfg.saturation_smooth_window_cols,
        )
        if span is None:
            slot.band_width_px = 0
            return None
        width = span[1] - span[0] + 1
        slot.band_width_px = width
        if width < cfg.width_check_min_px or (
            cfg.width_check_max_px and width > cfg.width_check_max_px
        ):
            return None
        return span


__all__ = ["SlotFailure", "SlotReading", "TrayDetector", "TrayInspection"]

"""The one tray recipe schema used by production, offline replay and tuning."""

import math
from dataclasses import dataclass

import numpy as np

# Legacy defaults, independent of any station's first recipe or its filename.
_DEFAULTS = {
    "slot_layout": {
        "slots_per_row": [17, 17, 17],
        "slot_roi": {"width_px": 100, "height_px": 200},
    },
    "stem": {
        "hsv": {"lower": [10, 140, 30], "upper": [50, 255, 255]},
        "min_area_px": 50,
        "bottom_exclude_percentile": 90.0,
    },
    "junction_line": {
        "search_band": {
            "y_from_anchor_px": {"up": 20, "down": 40},
            "x_radius_from_stem_center_px": {"outer": 34, "inner_exclude": 12},
        },
        "split": {
            "smooth_window_rows": 9,
            "min_split_rows": {"above": 5, "below": 5},
            "min_contrast": 0.0,
        },
        "height_check": {"max_deviation_px": 15},
    },
    "color_band": {
        "search_window": {
            "y_below_junction_line_px": {"from": 10, "to": 30},
            "x_radius_from_stem_center_px": 25,
        },
        "color_response": {
            "hue_range": {"low": 0, "high": 179},
            "saturation": {"threshold": 30, "smooth_window_cols": 5},
        },
        "width_check_px": {"min": 10, "max": 0},
        "alignment_check": {"reference_x_shift_px": 8.0, "tolerance_px": 5.0},
    },
    "result_overlay": {
        "ok_bgr": [0, 200, 0],
        "ng_bgr": [0, 0, 220],
        "stroke_width_px": 4,
    },
    "debug_overlay": {
        "slot_layout": False,
        "stem_mask": False,
        "junction_line": False,
        "color_band": False,
    },
}


def _fill(template, value, path):
    """Copy only known fields, rejecting float-to-int and string-to-bool coercion."""
    if isinstance(template, dict):
        if not isinstance(value, dict):
            raise TypeError(f"{path} must be a mapping")
        for key in value:
            if key not in template:
                raise ValueError(f"Unknown recipe field {path}.{key}")
        return {
            k: _fill(v, value.get(k, v), f"{path}.{k}") for k, v in template.items()
        }
    if isinstance(template, list):
        if not isinstance(value, list) or len(value) != len(template):
            raise ValueError(f"{path} needs {len(template)} entries")
        return [
            _fill(t, v, f"{path}[{i}]")
            for i, (t, v) in enumerate(zip(template, value, strict=True))
        ]
    if isinstance(template, float):
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{path} must be a finite number")
    elif type(value) is not type(template):
        raise ValueError(f"{path} must be {type(template).__name__}")
    return value


def _require(ok, path, message):
    if not ok:
        raise ValueError(f"{path} {message}")


def normalize_recipe(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise TypeError("Recipe must be a mapping")
    if "slot_layout" not in raw:
        raise ValueError("slot_layout is required")
    if not isinstance(raw["slot_layout"], dict):
        raise TypeError("slot_layout must be a mapping")
    layout = raw["slot_layout"]
    defaults = _DEFAULTS["slot_layout"]
    counts = layout.get("slots_per_row", defaults["slots_per_row"])
    _require(
        isinstance(counts, list)
        and counts
        and all(type(c) is int and c > 0 for c in counts),
        "slot_layout.slots_per_row",
        "must contain positive integers",
    )
    for name in ("left_anchors", "right_anchors"):
        points = layout.get(name)
        _require(
            isinstance(points, list)
            and len(points) == len(counts)
            and all(isinstance(pt, dict) and set(pt) == {"x", "y"} for pt in points),
            f"slot_layout.{name}",
            "needs one x,y pair per row",
        )
    anchors = [{"x": 0, "y": 0}] * len(counts)
    template = {
        **_DEFAULTS,
        "slot_layout": {
            **defaults,
            "slots_per_row": [1] * len(counts),
            "left_anchors": anchors,
            "right_anchors": anchors,
        },
        "junction_line": {
            **_DEFAULTS["junction_line"],
            "white_by_row": [{"s_max": 50, "v_min": 50}] * len(counts),
        },
    }
    params = _fill(template, raw, "recipe")
    _validate_layout(params["slot_layout"])
    _validate_stem(params["stem"])
    _validate_junction(params["junction_line"])
    _validate_band(params["color_band"])
    _validate_overlay(params["result_overlay"])
    return params


def _validate_layout(layout):
    _require(
        min(layout["slot_roi"].values()) > 0,
        "slot_layout.slot_roi",
        "must have positive dimensions",
    )
    for i, (left, right) in enumerate(
        zip(layout["left_anchors"], layout["right_anchors"], strict=True)
    ):
        _require(
            left["y"] == right["y"] and 0 <= left["x"] <= right["x"] and left["y"] >= 0,
            f"slot_layout row {i + 1}",
            "needs ordered, horizontal anchors inside the image",
        )
        _require(
            right["x"] - left["x"] >= layout["slots_per_row"][i] - 1,
            f"slot_layout row {i + 1}",
            "has coincident slots",
        )


def _validate_stem(stem):
    hsv = stem["hsv"]
    for lo, hi, limit in zip(hsv["lower"], hsv["upper"], [179, 255, 255], strict=True):
        _require(
            0 <= lo <= hi <= limit,
            "stem.hsv",
            "requires ordered HSV bounds within 179,255,255",
        )
    _require(stem["min_area_px"] > 0, "stem.min_area_px", "must be positive")
    _require(
        0 <= stem["bottom_exclude_percentile"] <= 100,
        "stem.bottom_exclude_percentile",
        "must be 0..100",
    )


def _normalize_window(block, key):
    _require(0 <= block[key] <= 4095, key, "must be 0..4095")
    block[key] |= 1  # Preserve the original odd-window rule, including 0 -> 1.


def _validate_junction(junction):
    search = junction["search_band"]
    x = search["x_radius_from_stem_center_px"]
    _require(
        x["outer"] > x["inner_exclude"] >= 0,
        "junction_line.search_band",
        "requires outer > inner >= 0",
    )
    _require(
        min(search["y_from_anchor_px"].values()) >= 0,
        "junction_line.y_from_anchor_px",
        "must be nonnegative",
    )
    for i, white in enumerate(junction["white_by_row"]):
        _require(
            all(0 <= n <= 255 for n in white.values()),
            f"junction_line.white_by_row[{i}]",
            "must be 0..255",
        )
    _require(
        junction["height_check"]["max_deviation_px"] >= 0,
        "junction_line.height_check",
        "must be nonnegative",
    )
    split = junction["split"]
    _normalize_window(split, "smooth_window_rows")
    _require(
        0 <= split["min_contrast"] <= 1,
        "junction_line.split.min_contrast",
        "must be 0..1",
    )
    _require(
        min(split["min_split_rows"].values()) > 0,
        "junction_line.split.min_split_rows",
        "must be positive",
    )


def _validate_band(band):
    window = band["search_window"]
    y = window["y_below_junction_line_px"]
    _require(
        0 <= y["from"] < y["to"],
        "color_band.y_below_junction_line_px",
        "requires 0 <= from < to",
    )
    _require(
        window["x_radius_from_stem_center_px"] > 0,
        "color_band.search_window",
        "needs a positive radius",
    )
    response = band["color_response"]
    _require(
        all(0 <= h <= 179 for h in response["hue_range"].values()),
        "color_band.hue_range",
        "must be 0..179",
    )
    saturation = response["saturation"]
    _require(
        0 <= saturation["threshold"] <= 255,
        "color_band.saturation.threshold",
        "must be 0..255",
    )
    _normalize_window(saturation, "smooth_window_cols")
    width = band["width_check_px"]
    _require(
        width["min"] >= 0 and (width["max"] == 0 or width["max"] >= width["min"]),
        "color_band.width_check_px",
        "requires min <= max or max = 0",
    )
    _require(
        band["alignment_check"]["tolerance_px"] >= 0,
        "color_band.alignment_check.tolerance_px",
        "must be nonnegative",
    )


def _validate_overlay(overlay):
    _require(
        all(0 <= n <= 255 for n in overlay["ok_bgr"] + overlay["ng_bgr"]),
        "result_overlay",
        "BGR must be 0..255",
    )
    _require(
        1 <= overlay["stroke_width_px"] <= 256,
        "result_overlay.stroke_width_px",
        "must be 1..256",
    )


@dataclass(frozen=True, slots=True)
class _SlotLayoutCfg:
    slots_per_row: list[int]
    left_anchors: list[tuple[int, int]]
    right_anchors: list[tuple[int, int]]
    roi_width_px: int
    roi_height_px: int


@dataclass(frozen=True, slots=True)
class _StemStageCfg:
    hsv_lower: np.ndarray
    hsv_upper: np.ndarray
    min_area_px: int
    bottom_exclude_percentile: float


@dataclass(frozen=True, slots=True)
class _JunctionLineWhiteRowCfg:
    lower: np.ndarray
    upper: np.ndarray


@dataclass(frozen=True, slots=True)
class _JunctionLineStageCfg:
    y_from_anchor_up_px: int
    y_from_anchor_down_px: int
    outer_radius_px: int
    inner_exclude_radius_px: int
    white_row_cfgs: list[_JunctionLineWhiteRowCfg]
    split_smooth_window_rows: int
    split_min_rows_above: int
    split_min_rows_below: int
    min_contrast: float
    height_check_max_deviation_px: int


@dataclass(frozen=True, slots=True)
class _ColorBandStageCfg:
    y_below_junction_line_from_px: int
    y_below_junction_line_to_px: int
    x_radius_from_stem_center_px: int
    hue_low: int
    hue_high: int
    saturation_threshold: int
    saturation_smooth_window_cols: int
    width_check_min_px: int
    width_check_max_px: int
    alignment_reference_x_shift_px: float
    alignment_tolerance_px: float


@dataclass(frozen=True, slots=True)
class _ResultOverlayCfg:
    ok_bgr: tuple[int, int, int]
    ng_bgr: tuple[int, int, int]
    stroke_width_px: int


@dataclass(frozen=True, slots=True)
class _DebugOverlayCfg:
    slot_layout: bool
    stem_mask: bool
    junction_line: bool
    color_band: bool
    guide_bgr: tuple[int, int, int]
    mask_overlay_bgr: tuple[int, int, int]


class TrayRecipe:
    """Typed stage settings and the corresponding portable YAML document."""

    def __init__(self, raw: dict):
        p = self.params = normalize_recipe(raw)
        layout = p["slot_layout"]
        roi = layout["slot_roi"]
        self.layout = _SlotLayoutCfg(
            slots_per_row=layout["slots_per_row"],
            left_anchors=[(a["x"], a["y"]) for a in layout["left_anchors"]],
            right_anchors=[(a["x"], a["y"]) for a in layout["right_anchors"]],
            roi_width_px=roi["width_px"],
            roi_height_px=roi["height_px"],
        )
        stem = p["stem"]
        self.stem = _StemStageCfg(
            hsv_lower=np.array(stem["hsv"]["lower"], dtype=np.uint8),
            hsv_upper=np.array(stem["hsv"]["upper"], dtype=np.uint8),
            min_area_px=stem["min_area_px"],
            bottom_exclude_percentile=stem["bottom_exclude_percentile"],
        )
        j = p["junction_line"]
        search = j["search_band"]
        split = j["split"]
        self.junction = _JunctionLineStageCfg(
            y_from_anchor_up_px=search["y_from_anchor_px"]["up"],
            y_from_anchor_down_px=search["y_from_anchor_px"]["down"],
            outer_radius_px=search["x_radius_from_stem_center_px"]["outer"],
            inner_exclude_radius_px=search["x_radius_from_stem_center_px"][
                "inner_exclude"
            ],
            white_row_cfgs=[
                _JunctionLineWhiteRowCfg(
                    lower=np.array([0, 0, w["v_min"]], dtype=np.uint8),
                    upper=np.array([179, w["s_max"], 255], dtype=np.uint8),
                )
                for w in j["white_by_row"]
            ],
            split_smooth_window_rows=split["smooth_window_rows"],
            split_min_rows_above=split["min_split_rows"]["above"],
            split_min_rows_below=split["min_split_rows"]["below"],
            min_contrast=split["min_contrast"],
            height_check_max_deviation_px=j["height_check"]["max_deviation_px"],
        )
        b = p["color_band"]
        window = b["search_window"]
        col = b["color_response"]
        self.band = _ColorBandStageCfg(
            y_below_junction_line_from_px=window["y_below_junction_line_px"]["from"],
            y_below_junction_line_to_px=window["y_below_junction_line_px"]["to"],
            x_radius_from_stem_center_px=window["x_radius_from_stem_center_px"],
            hue_low=col["hue_range"]["low"],
            hue_high=col["hue_range"]["high"],
            saturation_threshold=col["saturation"]["threshold"],
            saturation_smooth_window_cols=col["saturation"]["smooth_window_cols"],
            width_check_min_px=b["width_check_px"]["min"],
            width_check_max_px=b["width_check_px"]["max"],
            alignment_reference_x_shift_px=b["alignment_check"]["reference_x_shift_px"],
            alignment_tolerance_px=b["alignment_check"]["tolerance_px"],
        )
        overlay = p["result_overlay"]
        self.result = _ResultOverlayCfg(
            tuple(overlay["ok_bgr"]),
            tuple(overlay["ng_bgr"]),
            overlay["stroke_width_px"],
        )
        self.debug = _DebugOverlayCfg(
            **p["debug_overlay"], guide_bgr=(220, 0, 0), mask_overlay_bgr=(140, 60, 0)
        )

    def check_image(self, width: int, height: int) -> None:
        """Do not silently move or shrink a tuned ROI to fit another resolution."""
        layout = self.layout
        for row, (x, y) in enumerate(layout.right_anchors, 1):
            if x + layout.roi_width_px > width or y + layout.roi_height_px > height:
                raise ValueError(f"ROI outside {width} × {height} image in row {row}")

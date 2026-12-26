"""Small, testable image measurements used by the tray detector."""

import math

import cv2
import numpy as np


def stem_center(mask: np.ndarray, min_area: int, percentile: float):
    """Locate the centroid up to the requested foreground rank, inclusive."""
    total = cv2.countNonZero(mask)
    if total < min_area:
        return None
    # inRange and connected-component filtering produce exactly 0 or 255.
    counts = cv2.reduce(mask, 1, cv2.REDUCE_SUM, dtype=cv2.CV_32S).ravel() // 255
    rank = math.floor((percentile / 100) * (total - 1))
    cut = int(np.searchsorted(counts.cumsum(), rank + 1))
    # The first cumulative count reaching rank+1 is itself a nonempty row.
    m = cv2.moments(mask[: cut + 1], binaryImage=True)
    return m["m10"] / m["m00"], m["m01"] / m["m00"], cut


def _smooth(values: np.ndarray, window: int, *, vertical: bool):
    if window <= 1 or values.size <= 1:
        return values
    size = (1, window) if vertical else (window, 1)
    source = values.reshape(-1, 1) if vertical else values.reshape(1, -1)
    return cv2.blur(source, size, borderType=cv2.BORDER_REPLICATE).ravel()


def white_transition(mask: np.ndarray, above: int, below: int, window: int):
    """Return candidate row and signed white-coverage gain below it."""
    rows, columns = mask.shape
    if rows < above + below or not columns:
        return None
    profile = (mask.mean(axis=1) / 255.0).astype(np.float32)
    smoothed = _smooth(profile, window, vertical=True)
    if smoothed.min() == smoothed.max():
        return 0, 0.0
    prefix = np.concatenate(([0.0], np.cumsum(smoothed, dtype=np.float32)))
    candidates = np.arange(above, rows - below + 1)
    upper = prefix[candidates] / candidates
    lower = (prefix[-1] - prefix[candidates]) / (rows - candidates)
    gain = lower - upper
    best = int(np.argmax(gain))
    return int(candidates[best]), float(gain[best])


def _longest_run(mask: np.ndarray):
    """Inclusive bounds, preferring the leftmost run in a tie."""
    start = None
    best = None
    for i, on in enumerate(mask):
        if on and start is None:
            start = i
        elif not on and start is not None:
            if best is None or i - start > best[1] - best[0] + 1:
                best = (start, i - 1)
            start = None
    if start is not None and (
        best is None or mask.size - start > best[1] - best[0] + 1
    ):
        best = (start, mask.size - 1)
    return best


def band_span(
    hsv: np.ndarray, hue_low: int, hue_high: int, threshold: int, window: int
):
    """Find a band whose color is supported across the height of the window."""
    saturation = hsv[:, :, 1]
    if (hue_low, hue_high) != (0, 179):
        h = hsv[:, :, 0]
        inside = (
            (h >= hue_low) & (h <= hue_high)
            if hue_low <= hue_high
            else (h >= hue_low) | (h <= hue_high)
        )
        # Pixels outside the selected hue provide no color evidence. Dropping
        # them would let a single speck define the median of an entire column.
        saturation = np.where(inside, saturation, 0)
    profile = np.median(saturation, axis=0).astype(np.float32)
    response = _smooth(profile, window, vertical=False)
    return _longest_run((response >= threshold) & (response > 0))

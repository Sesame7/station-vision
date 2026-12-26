"""Synthetic inspection fixtures. Pixel positions are independent of the recipe."""

from pathlib import Path

import cv2
import numpy as np

EXAMPLE = Path(__file__).with_name("example.yaml")
CASES = {
    "ok": {},
    "missing": {(0, 1): "missing"},
    "height": {(1, 4): "height"},
    "no-band": {(0, 5): "no-band"},
    "offset": {(0, 3): "offset"},
    "mixed": {(0, 2): "offset", (1, 4): "height", (1, 6): "missing"},
}


def sample_image(case: str) -> np.ndarray:
    """Return a freshly drawn 2 × 7 tray. No captured frames or plant identifiers."""
    faults = CASES[case]
    h, w = 455, 1036
    y, x = np.ogrid[:h, :w]
    shade = 67 + 12 * np.cos(x / 185) + 5 * np.sin(y / 48)
    img = np.stack((shade + 11, shade + 4, shade), axis=2).astype(np.uint8)
    cv2.rectangle(img, (6, 6), (w - 7, h - 7), (116, 110, 106), 2)
    for xx in (18, w - 19):
        for yy in (18, 227, h - 19):
            cv2.circle(img, (xx, yy), 6, (30, 29, 25), -1)
            cv2.circle(img, (xx, yy), 4, (140, 138, 132), -1)
            cv2.line(img, (xx - 2, yy + 2), (xx + 2, yy - 2), (51, 49, 46), 2)
    for r in range(2):
        for c in range(7):
            cx, top = 89 + 143 * c, 25 + 215 * r
            fault = faults.get((r, c))
            _pocket(img, cx, top)
            if fault != "missing":
                _part(img, cx, top + (21 if fault == "height" else 0), fault)
    return img


def _pocket(img, cx, top):
    for size, value in ((57, 98), (55, 19), (52, 40), (47, 26)):
        cv2.line(
            img, (cx, top + 53), (cx, top + 137), (value + 5, value, value), size * 2
        )
    for y in (top + 62, top + 136):
        cv2.line(img, (cx - 52, y), (cx + 52, y), (51, 48, 47), 3)


def _part(img, cx, top, fault):
    line = top + 92
    cv2.line(img, (cx, top + 18), (cx, line), (32, 142, 201), 15)
    cv2.line(img, (cx - 3, top + 17), (cx - 3, line), (58, 202, 250), 4)
    cv2.line(img, (cx + 6, top + 20), (cx + 6, line), (22, 106, 164), 2)
    for dx in range(-41, 42):
        v = int(155 + 79 * np.cos((dx + 6) / 32))
        cv2.line(img, (cx + dx, line), (cx + dx, line + 66), (v, v, v), 1)
    for dy, color in ((0, 247), (41, 155), (45, 245), (59, 141), (62, 201)):
        cv2.line(img, (cx - 40, line + dy), (cx + 40, line + dy), (color,) * 3, 2)
    if fault != "no-band":
        bx = cx + (13 if fault == "offset" else 0)
        cv2.rectangle(img, (bx - 7, line + 3), (bx + 7, line + 35), (178, 76, 29), -1)
        cv2.line(img, (bx - 4, line + 4), (bx - 4, line + 34), (231, 142, 67), 2)

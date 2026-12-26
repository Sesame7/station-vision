"""Optional diagnostics drawn directly onto an independent preview image."""

import cv2
import numpy as np

from .tray_recipe import TrayRecipe

Rect = tuple[int, int, int, int]  # x, y, width, height in source pixels


class TrayOverlay:
    def __init__(self, source: np.ndarray, recipe: TrayRecipe, enabled: bool):
        self.image = source.copy() if enabled else None
        self.debug = recipe.debug
        self.ok = recipe.result.ok_bgr
        self.ng = recipe.result.ng_bgr
        self.stroke = recipe.result.stroke_width_px

    def outline(self, rect: Rect, *, guide: bool = False) -> None:
        if self.image is None:
            return
        x, y, w, h = rect
        color = self.debug.guide_bgr if guide else self.ng
        cv2.rectangle(
            self.image,
            (x, y),
            (x + w - 1, y + h - 1),
            color,
            1 if guide else self.stroke,
        )

    def center(self, x: int, y: int, *, misaligned: bool = False) -> None:
        if self.image is None:
            return
        cv2.circle(self.image, (x, y), self.stroke, self.ok, thickness=-1)
        if misaligned:
            arm = 2 * self.stroke
            for dy in (arm, -arm):
                cv2.line(
                    self.image,
                    (x - arm, y - dy),
                    (x + arm, y + dy),
                    self.ng,
                    self.stroke,
                )

    def junction(self, strips: tuple[Rect, Rect], y: int, valid: bool) -> None:
        """Leave the stem visible between the two segments."""
        if self.image is None:
            return
        for x, _, width, _ in strips:
            cv2.line(
                self.image,
                (x, y),
                (x + width - 1, y),
                self.ok if valid else self.ng,
                self.stroke,
            )

    def stem_mask(self, x: int, y: int, mask: np.ndarray) -> None:
        if self.image is None or not self.debug.stem_mask:
            return
        h, w = mask.shape
        roi = self.image[y : y + h, x : x + w]
        pixels = mask > 0
        if pixels.any():
            tint = np.full_like(roi, self.debug.mask_overlay_bgr)
            blended = cv2.addWeighted(roi, 1.0 - 0.55, tint, 0.55, 0.0)
            roi[pixels] = blended[pixels]

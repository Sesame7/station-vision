"""Shared capture loop for the two software-triggered industrial cameras."""

import ctypes
import logging
import time
from abc import abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np

from utils.path_time import UtcDailyDirCache, build_dated_frame_path

from .base import BaseCamera, CameraConfig, CaptureResult


@dataclass(slots=True)
class ConvertedFrame:
    """The adapter allocates this buffer. It outlives the SDK's input frame."""

    buffer: ctypes.Array
    width: int
    height: int
    pixel_type: int
    frame_id: int


class IndustrialCamera(BaseCamera):
    def __init__(self, cfg: CameraConfig):
        super().__init__(cfg)
        self.log = logging.getLogger(f"vision_runtime.{type(self).__module__}")
        self._dates = UtcDailyDirCache()
        self.mono = cfg.output_pixel_format.lower() == "mono8"

    @abstractmethod
    def _trigger(self) -> int: ...

    @abstractmethod
    def _grab(self) -> tuple[int, object | None]: ...

    @abstractmethod
    def _release(self, raw) -> None: ...

    @abstractmethod
    def _convert(self, raw) -> tuple[ConvertedFrame | None, str | None]: ...

    @abstractmethod
    def _save(self, path: str, frame: ConvertedFrame) -> int: ...

    def capture_once(self, idx, triggered_at: datetime | None = None) -> CaptureResult:
        error = "capture_failed"
        for _ in range(self.cfg.max_retry_per_frame):
            status = self._trigger()
            if status:
                error = f"trigger(0x{status:08X})"
                continue

            start = time.perf_counter()
            status, raw = self._grab()
            if status or raw is None:
                error = f"grab(0x{status:08X})"
                continue
            grab_ms = (time.perf_counter() - start) * 1000
            try:
                frame, reason = self._convert(raw)
                if frame is None:
                    error = reason or "capture_failed"
                    continue
                return self._result(frame, idx, triggered_at, grab_ms)
            finally:
                self._release(raw)

        self.log.error(
            "[%s] failed after %d attempts: %s",
            idx,
            self.cfg.max_retry_per_frame,
            error,
        )
        return CaptureResult(
            trigger_seq=idx, device_id=str(self.cfg.device_index), error=error
        )

    def _result(
        self, frame: ConvertedFrame, idx, triggered_at, grab_ms: float
    ) -> CaptureResult:
        now = datetime.now(UTC)
        shape = (
            (frame.height, frame.width) if self.mono else (frame.height, frame.width, 3)
        )
        image = np.ctypeslib.as_array(frame.buffer).reshape(shape)
        path = None
        if self.cfg.save_images:
            path, _ = build_dated_frame_path(
                self.cfg.save_dir,
                idx if idx is not None else frame.frame_id,
                self.cfg.ext,
                ts_utc=triggered_at or now,
                cache=self._dates,
            )
            status = self._save(path, frame)
            if status:
                self.log.warning("[%s] save failed (0x%08X): %s", idx, status, path)
                path = None
        self.log.info("[%5s] %s", idx, path or "captured (no file save)")
        return CaptureResult(
            success=True,
            trigger_seq=idx,
            device_id=str(self.cfg.device_index),
            image=image,
            original_path=path,
            timings={"grab_ms": grab_ms},
            captured_at=now,
        )

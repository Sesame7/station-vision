"""Bounded local sampling. Never use thumbnails or write to the recipe directory."""

import os
import threading
from collections import deque
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np

from core.contracts import OutputRecord
from station.bundle import MAX_IMAGE_BYTES, MAX_SAMPLES, MIB

MEMORY_LIMIT = 112 * MIB


@dataclass(frozen=True, slots=True)
class Sample:
    key: str
    seq: int
    utc: str
    verdict: str
    code: str
    recipe: dict
    source: Path | np.ndarray
    signature: tuple[int, int] | None = None

    def read_image(self) -> tuple[str, bytes]:
        if isinstance(self.source, np.ndarray):
            ok, png = cv2.imencode(
                ".png", self.source, [cv2.IMWRITE_PNG_COMPRESSION, 1]
            )
            if not ok:
                raise ValueError("原图编码失败")
            return ".png", png.tobytes()
        # Only reopen a file the camera actually saved. Refuse replacement.
        path = self.source
        if path.is_symlink() or not path.is_file():
            raise ValueError("原图已移动，请重新留样")
        with path.open("rb") as stream:
            stat = os.fstat(stream.fileno())
            if self.signature != (stat.st_size, stat.st_mtime_ns):
                raise ValueError("原图已被改写，请重新留样")
            data = stream.read(MAX_IMAGE_BYTES + 1)
            end = os.fstat(stream.fileno())
        if len(data) != stat.st_size or end.st_mtime_ns != stat.st_mtime_ns:
            raise ValueError("原图过大或读取不完整")
        return path.suffix.lower(), data

    def status(self) -> dict:
        return {
            "key": self.key,
            "seq": self.seq,
            "utc": self.utc,
            "result": self.verdict,
            "code": self.code,
        }


class SampleShelf:
    """Recent saved files cost only metadata. A requested burst holds exact pixels."""

    def __init__(self):
        self._lock = threading.Lock()
        self._items: deque[Sample] = deque(maxlen=MAX_SAMPLES)
        self._held: list[Sample] | None = None
        self._mode = "recent"
        self._bytes = 0
        self._note = ""

    def control(self, action: str) -> None:
        if action not in ("all", "ng", "stop", "recent", "hold", "resume"):
            raise ValueError("未知取样操作")
        with self._lock:
            if action == "hold":
                if self._mode != "recent" or not self._items:
                    raise ValueError("暂无可固定的相机存图")
                self._held = list(self._items)
                return
            if action == "resume":
                self._held = None
                return
            if action == "stop":
                if self._mode in ("all", "ng"):
                    self._mode = "ready"
                return
            self._held = None
            self._items.clear()
            self._mode = action
            self._bytes = 0
            self._note = ""

    def status(self) -> dict:
        with self._lock:
            return {
                "mode": "held" if self._held else self._mode,
                "note": "" if self._held else self._note,
                "items": [item.status() for item in (self._held or self._items)],
            }

    def select(self, keys: list[str]) -> list[Sample]:
        if (
            not isinstance(keys, list)
            or not 1 <= len(keys) <= MAX_SAMPLES
            or not all(isinstance(k, str) for k in keys)
        ):
            raise ValueError("请选择要导出的原图")
        with self._lock:
            chosen = [item for item in (self._held or self._items) if item.key in keys]
        if len(chosen) != len(keys):
            raise ValueError("记录已更新，请重新选择原图")
        return chosen

    def _source(self, image: np.ndarray, saved: str | None):
        if self._mode == "recent":
            if not saved:
                return None
            path = Path(saved)
            stat = path.stat()
            return path, (stat.st_size, stat.st_mtime_ns)
        if image.nbytes > MAX_IMAGE_BYTES or self._bytes + image.nbytes > MEMORY_LIMIT:
            self._mode = "ready"
            self._note = "已到原图内存上限，留样已停止"
            return None
        pixels = image.copy()
        self._bytes += pixels.nbytes
        return pixels, None

    def record(
        self, rec: OutputRecord, image: np.ndarray, params: dict, saved: str | None
    ) -> None:
        if rec.result not in ("NG", "OK") or rec.triggered_at is None:
            return
        with self._lock:
            if self._mode == "ready" or (self._mode == "ng" and rec.result != "NG"):
                return
            try:
                source = self._source(image, saved)
            except (MemoryError, OSError):
                self._note = "本次原图不可用，请核对存图设置或重新留样"
                return
            if source is None:
                return
            # The detector owns a normalized recipe which is never edited in place.
            self._items.append(
                Sample(
                    uuid4().hex,
                    rec.trigger_seq,
                    rec.triggered_at.astimezone(UTC).isoformat(),
                    rec.result,
                    rec.result_code or "",
                    params,
                    *source,
                )
            )
            if self._mode != "recent" and len(self._items) == MAX_SAMPLES:
                self._mode = "ready"

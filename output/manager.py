"""OutputManager: persist results and fan out to output channels."""

import csv
import logging
import os
import queue
import threading
import time
from collections import Counter, OrderedDict, deque
from datetime import datetime
from typing import NamedTuple, Protocol
from uuid import uuid4

from core.contracts import OutputRecord
from utils.path_time import coerce_utc_datetime

logger = logging.getLogger("vision_runtime.output.manager")


class OutputChannel(Protocol):
    def start(self): ...
    def stop(self): ...
    def publish(self, rec: OutputRecord, overlay: tuple[bytes, str] | None): ...
    def publish_heartbeat(self, ts: float | None = None): ...
    def raise_if_failed(self): ...


class ResultSnapshot(NamedTuple):
    records: list[tuple[OutputRecord, str | None]]
    stats: dict[str, int | float]


class ResultStore:
    _STOP_SENTINEL = None
    PREVIEW_BUDGET = 12 * 1024 * 1024

    def __init__(self, base_dir: str, max_records: int = 10, write_csv: bool = True):
        self.base_dir = base_dir
        self.csv_root_dir = os.path.join(base_dir, "images")
        self._max_records = max_records
        self._records: deque[tuple[OutputRecord, str | None]] = deque(
            maxlen=max_records
        )
        self._previews: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
        self._preview_bytes = 0
        self._latest_overlay: tuple[bytes, str] | None = None
        self._lock = threading.Lock()
        self._counts: Counter[str] = Counter()
        self.heartbeat_seq = 0
        self._write_queue: queue.Queue[OutputRecord | None] | None = (
            queue.Queue() if write_csv else None
        )
        self._writer_thread = (
            threading.Thread(target=self._writer_loop, daemon=True)
            if write_csv
            else None
        )
        self._writer_error: Exception | None = None
        if write_csv:
            os.makedirs(self.csv_root_dir, exist_ok=True)
        # Fresh start on each run; do not preload historical CSV into registers.
        if self._writer_thread:
            self._writer_thread.start()

    def stop(self, timeout: float = 5.0):
        thread = self._writer_thread
        q = self._write_queue
        if thread is None or q is None:
            return
        q.put(self._STOP_SENTINEL)
        thread.join(timeout=timeout)
        if thread.is_alive():
            logger.warning(
                "ResultStore writer thread did not exit within %.2fs", timeout
            )
            return
        self._writer_thread = None
        self._write_queue = None

    def _remember(self, rec: OutputRecord, overlay: tuple[bytes, str] | None):
        # Trigger numbers restart on recipe changes. Each preview gets its own
        # identity so that an open review can never turn into a different tray.
        if self._records and len(self._records) == self._max_records:
            _, old_key = self._records[-1]
            if old_key is not None and old_key in self._previews:
                self._preview_bytes -= len(self._previews.pop(old_key)[0])
        key = None
        if overlay and len(overlay[0]) <= self.PREVIEW_BUDGET:
            while (
                self._previews
                and self._preview_bytes + len(overlay[0]) > self.PREVIEW_BUDGET
            ):
                _, expired = self._previews.popitem(last=False)
                self._preview_bytes -= len(expired[0])
            key = uuid4().hex
            self._previews[key] = overlay
            self._preview_bytes += len(overlay[0])
        self._records.appendleft((rec, key))

    def submit(self, rec: OutputRecord, overlay: tuple[bytes, str] | None):
        with self._lock:
            self._remember(rec, overlay)
            # Never show an earlier part when this result has no image.
            self._latest_overlay = overlay
            self._counts[rec.result] += 1
        if self._write_queue is not None:
            self._write_queue.put(rec)

    def reset(self):
        with self._lock:
            self._records.clear()
            self._previews.clear()
            self._preview_bytes = 0
            self._latest_overlay = None
            self._counts.clear()

    @property
    def latest_records(self) -> list[OutputRecord]:
        with self._lock:
            return [rec for rec, _ in self._records]

    def snapshot(self) -> ResultSnapshot:
        """Match the history and counters even when a new frame arrives during polling."""
        with self._lock:
            records = [
                (rec, key if key in self._previews else None)
                for rec, key in self._records
            ]
            return ResultSnapshot(records, self._stats())

    def preview_by_id(self, key: str) -> tuple[bytes, str] | None:
        with self._lock:
            return self._previews.get(key)

    @property
    def max_records(self) -> int:
        return self._max_records

    def latest_overlay(self) -> tuple[bytes, str] | None:
        with self._lock:
            return self._latest_overlay

    def latest_preview(self) -> tuple[OutputRecord | None, tuple[bytes, str] | None]:
        """Read the verdict and its preview under the same lock."""
        with self._lock:
            return self._records[0][0] if self._records else None, self._latest_overlay

    def stats(self):
        with self._lock:
            return self._stats()

    def _stats(self):
        total = self._counts.total()
        ok = self._counts["OK"]
        ng = self._counts["NG"]
        return {
            "total": total,
            "ok": ok,
            "ng": ng,
            "timeout": self._counts["TIMEOUT"],
            # The station and PLC count timeouts in the overall error total.
            "error": total - ok - ng,
            "pass_rate": ok / total if total else 0.0,
        }

    def raise_if_failed(self):
        err = self._writer_error
        if err is not None:
            raise RuntimeError(
                f"ResultStore writer thread failed ({type(err).__name__})"
            ) from err
        thread = self._writer_thread
        if thread is not None and not thread.is_alive():
            raise RuntimeError("ResultStore writer thread stopped unexpectedly")

    def _writer_loop(self):
        try:
            queue_ref = self._write_queue
            if queue_ref is None:
                raise RuntimeError("writer queue missing")
            while True:
                item = queue_ref.get()
                try:
                    if item is None:
                        break
                    self._append_csv(item)
                finally:
                    queue_ref.task_done()
        except Exception as exc:
            self._writer_error = exc
            logger.exception("ResultStore CSV writer thread failed")

    def _append_csv(self, rec: OutputRecord):
        day = coerce_utc_datetime(
            rec.triggered_at or rec.captured_at or rec.detected_at
        ).date()
        day_dir = os.path.join(self.csv_root_dir, day.isoformat())
        os.makedirs(day_dir, exist_ok=True)
        csv_path = os.path.join(day_dir, "records.csv")
        write_header = not os.path.exists(csv_path)
        trigger = coerce_utc_datetime(rec.triggered_at)
        with open(csv_path, "a", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            if write_header:
                writer.writerow(
                    [
                        "id",
                        "trigger_date",
                        "trigger_time",
                        "save_finish_time",
                        "result",
                        "result_code",
                        "duration_ms",
                        "remark",
                    ]
                )
            writer.writerow(
                [
                    rec.trigger_seq,
                    trigger.date().isoformat(),
                    _fmt_time(trigger),
                    _fmt_time(coerce_utc_datetime(rec.detected_at)),
                    rec.result,
                    rec.result_code or "",
                    f"{(rec.duration_ms or 0.0):.3f}",
                    rec.remark or "",
                ]
            )


def _fmt_time(dt: datetime) -> str:
    return dt.strftime("%H:%M:%S.%f")[:-3] + "Z"


class OutputManager:
    def __init__(self, store: ResultStore):
        self.store = store
        self._channels: list[OutputChannel] = []

    def publish(self, rec: OutputRecord, overlay: tuple[bytes, str] | None):
        self.store.submit(rec, overlay)
        for ch in self._channels:
            try:
                ch.publish(rec, overlay)
            except Exception:
                logger.exception(
                    "Output channel publish failed: channel=%r trigger_seq=%s",
                    ch,
                    rec.trigger_seq,
                )

    def add_channel(self, channel: OutputChannel):
        self._channels.append(channel)

    def start(self):
        for ch in self._channels:
            ch.start()

    def stop(self):
        for channel in self._channels:
            try:
                channel.stop()
            except Exception:
                logger.exception("Output channel stop failed: %r", channel)
        try:
            self.store.stop()
        except Exception:
            logger.exception("Result store stop failed")

    def tick(self):
        ts = time.time()
        self.store.heartbeat_seq += 1
        for ch in self._channels:
            try:
                ch.publish_heartbeat(ts)
            except Exception:
                logger.exception(
                    "Output channel heartbeat failed: channel=%r seq=%s",
                    ch,
                    self.store.heartbeat_seq,
                )

    def raise_if_failed(self):
        self.store.raise_if_failed()
        for ch in self._channels:
            checker = getattr(ch, "raise_if_failed", None)
            if checker is None:
                continue
            checker()


__all__ = ["OutputChannel", "OutputManager", "ResultStore"]

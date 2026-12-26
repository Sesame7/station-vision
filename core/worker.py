import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np

from core.contracts import OutputRecord, TriggerEvent
from detect.tray import TrayDetector
from utils.image_codec import encode_image_jpeg, resize_image_max_edge
from utils.lifecycle import drain_queue_nowait_with_task_done

logger = logging.getLogger("vision_runtime.workers")


ResultSink = Callable[[OutputRecord, tuple[bytes, str] | None], None]


class BaseWorker:
    def __init__(self, inbox: queue.Queue, result_sink: ResultSink):
        self.name = type(self).__name__
        self.inbox = inbox
        self.result_sink = result_sink
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_error: Exception | None = None

    def start(self):
        if self._thread is not None:
            raise RuntimeError(
                f"{self.name} is single-use; start() may only be called once"
            )
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0):
        self._stop_evt.set()
        if self._thread:
            self._thread.join(timeout=timeout)
            if self._thread.is_alive():
                logger.warning("%s worker thread did not exit cleanly", self.name)

    def _run(self):
        try:
            self.run()
        except Exception as e:
            self._last_error = e
            logger.exception("%s worker error", self.name)

    @property
    def is_alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    @property
    def has_started(self) -> bool:
        return self._thread is not None

    @property
    def last_error(self) -> Exception | None:
        return self._last_error

    def run(self):
        while not self._stop_evt.is_set():
            try:
                item = self.inbox.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                self.process(item)
            finally:
                self.inbox.task_done()
                del item  # Release the previous image while the station is idle.

    def process(self, item):
        raise NotImplementedError

    def wait_idle(self, timeout_s: float = 5.0) -> bool:
        # A timed Queue.join(). The queue counts items from put() to task_done(),
        # including the interval between get() and the first line of process().
        q = self.inbox
        with q.all_tasks_done:
            return q.all_tasks_done.wait_for(
                lambda: q.unfinished_tasks == 0, timeout=max(0.0, float(timeout_s))
            )


@dataclass
class AcqTask:
    frame_id: int
    triggered_at: datetime
    source: str
    device_id: str
    start_monotonic_s: float
    captured_at: datetime
    image: np.ndarray
    grab_ms: float | None = None
    original_path: str | None = None

    def context(self, record: OutputRecord | None = None) -> str:
        detail = (
            f"frame_id={self.frame_id} source={self.source} device_id={self.device_id}"
        )
        if record is not None:
            detail += f" result={record.result} result_code={record.result_code}"
        return detail


def make_queue_overflow_record(
    frame_id: int,
    source: str,
    device_id: str,
    triggered_at: datetime,
    captured_at: datetime,
    detected_at: datetime,
    start_monotonic_s: float | None = None,
    t0: float | None = None,
    remark: str = "queue_overflow",
) -> OutputRecord:
    if start_monotonic_s is None:
        start_monotonic_s = t0
    duration_ms = (
        (time.perf_counter() - start_monotonic_s) * 1000
        if start_monotonic_s is not None
        else 0.0
    )
    return OutputRecord(
        trigger_seq=frame_id,
        source=source,
        device_id=device_id,
        result="ERROR",
        triggered_at=triggered_at,
        captured_at=captured_at,
        detected_at=detected_at,
        message="Error: queue overflow",
        result_code="QUEUE_OVERFLOW",
        duration_ms=duration_ms,
        remark=remark,
    )


class CameraWorker(BaseWorker):
    def __init__(
        self,
        camera,
        trigger_queue: queue.Queue,
        detect_queue_mgr: "DetectQueueManager",
        result_sink: ResultSink,
    ):
        super().__init__(trigger_queue, result_sink)
        self.camera = camera
        self.detect_queue_mgr = detect_queue_mgr

    def process(self, event: TriggerEvent):
        frame_id = int(event.trigger_seq or 0)
        source = event.source
        device_id = str(self.camera.cfg.device_index)
        context = f"frame_id={frame_id} source={source} device_id={device_id}"
        if frame_id <= 0:
            raise RuntimeError(f"CameraWorker stage=validate_trigger_event {context}")

        start = (
            event.monotonic_ms / 1000.0
            if isinstance(event.monotonic_ms, (int, float))
            else time.perf_counter()
        )
        triggered_at = event.triggered_at or datetime.now(UTC)
        try:
            result = self.camera.capture_once(frame_id, triggered_at=triggered_at)
        except Exception as exc:
            raise RuntimeError(f"CameraWorker stage=capture {context}") from exc
        device_id = str(result.device_id or device_id)
        captured_at = result.captured_at or datetime.now(UTC)
        if not result.success or result.image is None:
            error = result.error or "capture_failed"
            logger.warning(
                "[%5s] src=%s dev=%s camera_error=%s",
                frame_id,
                source,
                device_id,
                error,
            )
            message = error if error.startswith("Error:") else f"Error: {error}"
            record = OutputRecord(
                trigger_seq=frame_id,
                source=source,
                device_id=device_id,
                result="ERROR",
                message=message,
                remark=message,
                result_code="CAMERA_ERROR",
                triggered_at=triggered_at,
                captured_at=captured_at,
                detected_at=datetime.now(UTC),
                duration_ms=(time.perf_counter() - start) * 1000,
            )
            self.result_sink(record, None)
            return

        task = AcqTask(
            frame_id=frame_id,
            triggered_at=triggered_at,
            source=source,
            device_id=device_id,
            start_monotonic_s=start,
            captured_at=captured_at,
            image=result.image,
            original_path=result.original_path,
            grab_ms=(result.timings or {}).get("grab_ms"),
        )
        try:
            self.detect_queue_mgr.enqueue(task)
        except Exception as exc:
            raise RuntimeError(
                f"CameraWorker stage=enqueue_detect {task.context()}"
            ) from exc


class DetectQueueManager:
    def __init__(
        self,
        maxsize: int,
        result_sink: ResultSink,
    ):
        self.queue = queue.Queue(maxsize=maxsize)
        self.result_sink = result_sink

    def enqueue(self, task: AcqTask):
        def _record_drop(dropped: AcqTask, remark: str = "queue_overflow"):
            now = datetime.now(UTC)
            rec = make_queue_overflow_record(
                frame_id=dropped.frame_id,
                source=dropped.source,
                device_id=dropped.device_id,
                triggered_at=dropped.triggered_at,
                captured_at=dropped.captured_at,
                detected_at=now,
                start_monotonic_s=dropped.start_monotonic_s,
                remark=remark,
            )
            self.result_sink(rec, None)

        try:
            self.queue.put_nowait(task)
            return
        except queue.Full:
            try:
                dropped = self.queue.get_nowait()
            except queue.Empty:
                dropped = None

            if dropped:
                logger.warning(
                    "Detect queue overflow: drop_oldest frame=%s src=%s dev=%s qsize=%d/%d",
                    dropped.frame_id,
                    dropped.source,
                    dropped.device_id,
                    self.queue.qsize(),
                    self.queue.maxsize,
                )
                try:
                    _record_drop(dropped)
                finally:
                    # Keep queue counters consistent even if result_sink fails.
                    self.queue.task_done()
            try:
                self.queue.put_nowait(task)
                return
            except queue.Full:
                # A concurrent producer/consumer race can still leave the queue full.
                _record_drop(task, remark="queue_overflow_incoming")
                logger.warning(
                    "Detect queue overflow: drop_incoming frame=%s src=%s dev=%s qsize=%d/%d",
                    task.frame_id,
                    task.source,
                    task.device_id,
                    self.queue.qsize(),
                    self.queue.maxsize,
                )

    def clear(self):
        drain_queue_nowait_with_task_done(self.queue)


class DetectWorker(BaseWorker):
    def __init__(
        self,
        detect_queue_mgr: DetectQueueManager,
        result_sink: ResultSink,
        detector,
        timeout_ms: float = 2000.0,
        preview_enabled: bool = True,
        preview_max_edge: int = 1280,
        samples=None,
    ):
        super().__init__(detect_queue_mgr.queue, result_sink)
        self.detector = detector
        self._detector_lock = threading.Lock()
        self.timeout_ms = timeout_ms
        self.preview_enabled = preview_enabled
        self.preview_max_edge = max(0, int(preview_max_edge))
        self.samples = samples

    def replace_detector(self, detector) -> None:
        with self._detector_lock:
            self.detector = detector

    def process(self, task: AcqTask):
        start = time.perf_counter()
        with self._detector_lock:
            detector = self.detector
        img = task.image
        inspection = None
        try:
            if isinstance(detector, TrayDetector):
                inspection = detector.inspect(img)
                ok, message = inspection.ok, inspection.message
                overlay, code = inspection.overlay, inspection.code
            else:
                ok, message, overlay, code = detector.detect(img)
        except Exception as exc:
            raise RuntimeError(f"DetectWorker stage=detect {task.context()}") from exc

        detect_ms = (time.perf_counter() - start) * 1000
        rec = _make_detect_output_record(
            task, bool(ok), str(message), code, detect_ms, self.timeout_ms
        )
        valid = rec.result in ("OK", "NG")
        if valid and inspection is not None:
            rec.data = inspection.station_data(img.shape[1], img.shape[0])

        preview = None
        if valid and self.preview_enabled and overlay is not None:
            try:
                preview = encode_image_jpeg(
                    resize_image_max_edge(overlay, self.preview_max_edge),
                    quality=85,
                    subsampling=1,
                )
            except Exception as exc:
                raise RuntimeError(
                    f"DetectWorker stage=preview_encode {task.context(rec)}"
                ) from exc

        log = logger.info if valid else logger.warning
        log(
            "[%5s] src=%s dev=%s grab=%.2fms detect=%.2fms total=%.2fms result=%s msg=%s",
            task.frame_id,
            task.source,
            task.device_id,
            task.grab_ms or 0.0,
            detect_ms,
            rec.duration_ms or 0.0,
            rec.result,
            rec.message,
        )
        try:
            self.result_sink(rec, preview)
        except Exception as exc:
            raise RuntimeError(
                f"DetectWorker stage=publish {task.context(rec)}"
            ) from exc
        if inspection is not None and self.samples is not None:
            self.samples.record(rec, img, detector.params, task.original_path)


def _make_detect_output_record(
    task: AcqTask,
    ok: bool,
    message: str,
    result_code: str | None,
    detect_ms: float,
    timeout_ms: float | None,
) -> OutputRecord:
    detected_at = datetime.now(UTC)
    duration_ms = (time.perf_counter() - task.start_monotonic_s) * 1000
    result = "OK" if ok else "NG"
    msg = str(message or "")
    code = str(result_code).strip() if result_code is not None else None
    if timeout_ms and detect_ms > timeout_ms:
        result = "TIMEOUT"
        msg = f"Timeout: detect {detect_ms:.1f} ms > {timeout_ms:.1f} ms"
        code = "TIMEOUT"
    elif not ok and code == "ERROR":
        # A malformed frame or incompatible geometry is not a product rejection.
        result = "ERROR"
    elif result == "NG" and not msg.startswith("NG:"):
        msg = f"NG: {msg}" if msg else "NG"
    elif result == "OK" and not msg:
        msg = "OK"

    return OutputRecord(
        trigger_seq=task.frame_id,
        source=task.source,
        device_id=task.device_id,
        result=result,
        triggered_at=task.triggered_at,
        captured_at=task.captured_at,
        detected_at=detected_at,
        message=msg,
        data=None,
        result_code=code or result,
        duration_ms=duration_ms,
        remark=msg,
    )


__all__ = [
    "AcqTask",
    "CameraWorker",
    "DetectQueueManager",
    "DetectWorker",
    "make_queue_overflow_record",
]

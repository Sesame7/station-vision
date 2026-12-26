import os
import time
import unittest
from datetime import UTC, datetime

import numpy as np

from core.config import load_config
from core.worker import AcqTask, DetectQueueManager
from main import build_app

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))
TEST_CONFIG_DIR = os.path.join(REPO_ROOT, "config", "tests")
TEST_IMAGE_DIR = os.path.join(REPO_ROOT, "data", "test")


def _wait_for_records(store, count: int, timeout_s: float = 2.0):
    start = time.perf_counter()
    while (time.perf_counter() - start) < timeout_s:
        records = store.latest_records
        if len(records) >= count:
            return records
        time.sleep(0.05)
    raise AssertionError(f"timeout waiting for {count} records")


def _assert_test_images_present():
    if not os.path.isfile(os.path.join(TEST_IMAGE_DIR, "ok.png")):
        raise AssertionError(f"missing ok image: {TEST_IMAGE_DIR}")
    if not os.path.isfile(os.path.join(TEST_IMAGE_DIR, "ng.png")):
        raise AssertionError(f"missing ng image: {TEST_IMAGE_DIR}")


def _make_acq_task(frame_id: int, now: datetime) -> AcqTask:
    return AcqTask(
        frame_id=frame_id,
        triggered_at=now,
        source="TEST",
        device_id="mock",
        start_monotonic_s=time.perf_counter(),
        captured_at=now,
        image=np.zeros((2, 2, 3), dtype=np.uint8),
    )


def _build_test_runtime():
    cfg = load_config(TEST_CONFIG_DIR)
    cfg.runtime.save_dir = TEST_IMAGE_DIR
    cfg.trigger.debounce_ms = 0.0
    cfg.camera.image_dir = TEST_IMAGE_DIR
    cfg.runtime.detect_queue_capacity = 5
    cfg.trigger.tcp.enabled = False
    cfg.trigger.modbus.enabled = False
    runtime, triggers, _ = build_app(cfg)
    if triggers:
        raise AssertionError("test configuration must have no external triggers")
    return runtime


class TestMinimalFlow(unittest.TestCase):
    def test_detect_queue_overflow_keeps_newest_task(self):
        dropped_ids = []
        now = datetime.now(UTC)

        def _sink(rec, _overlay):
            dropped_ids.append(int(rec.trigger_seq))

        detect_queue_mgr = DetectQueueManager(maxsize=1, result_sink=_sink)

        detect_queue_mgr.enqueue(_make_acq_task(1, now))
        detect_queue_mgr.enqueue(_make_acq_task(2, now))

        self.assertEqual(detect_queue_mgr.queue.qsize(), 1)
        remaining = detect_queue_mgr.queue.get_nowait()
        self.assertEqual(remaining.frame_id, 2)
        self.assertEqual(dropped_ids, [1])

    def test_dequeued_work_is_busy_until_task_done(self):
        runtime = _build_test_runtime()
        self.addCleanup(runtime.stop)
        for worker in (runtime.camera_worker, runtime.detect_worker):
            with self.subTest(worker=worker.name):
                worker.inbox.put_nowait(object())
                worker.inbox.get_nowait()
                self.assertTrue(worker.inbox.empty())
                self.assertFalse(worker.wait_idle(0))
                worker.inbox.task_done()
                self.assertTrue(worker.wait_idle(0))

    def test_recipe_guard_includes_the_configured_camera_timeout(self):
        runtime = _build_test_runtime()
        self.addCleanup(runtime.stop)
        runtime.camera_worker.camera.cfg.timeout_ms = 8100
        self.assertGreaterEqual(runtime._recipe_switch_settle_timeout_s(500), 9.6)

    def test_trigger_mock_camera_overexposure(self):
        _assert_test_images_present()
        runtime = _build_test_runtime()
        self.assertIsNotNone(runtime.app_context.batch_api)
        batch_status = runtime.app_context.batch_api.batch_status()  # type: ignore[union-attr]
        self.assertEqual(batch_status.get("current"), "=@NO-BATCH_+")

        runtime.start()
        try:
            time.sleep(0.05)
            ok1 = runtime.app_context.trigger_gateway.report_raw_trigger("TEST")
            ok2 = runtime.app_context.trigger_gateway.report_raw_trigger("TEST")
            self.assertTrue(ok1 and ok2)
            records = _wait_for_records(runtime.app_context.results, 2)
        finally:
            runtime.stop()

        records = sorted(records, key=lambda r: r.trigger_seq)
        self.assertEqual(records[0].result, "OK")
        self.assertEqual(records[1].result, "NG")

"""Failures at a station boundary should remain visible and isolated."""

import asyncio
import unittest
from unittest.mock import Mock, patch

from core.contracts import OutputRecord
from output.manager import OutputManager, ResultStore
from utils.lifecycle import LoopRunner
from utils.modbus.modbus_server_io import _require_values


class TestFaultHandling(unittest.TestCase):
    def test_shutdown_timeout_is_reported_when_thread_is_still_busy(self):
        runner = LoopRunner()
        runner._loop = loop = Mock()
        runner._thread = thread = Mock()
        loop.is_closed.return_value = False
        thread.is_alive.return_value = True
        promise = Mock()
        promise.result.side_effect = TimeoutError("shutdown incomplete")

        def pending(coro, _loop):
            coro.close()
            return promise

        with (
            patch("asyncio.run_coroutine_threadsafe", side_effect=pending),
            self.assertLogs("vision_runtime.runtime", level="WARNING"),
            self.assertRaises(TimeoutError),
        ):
            runner.shutdown_loop(0.01)
        promise.cancel.assert_called_once()
        loop.call_soon_threadsafe.assert_called_once_with(loop.stop)
        loop.close.assert_not_called()

    def test_named_background_task_and_normal_shutdown(self):
        runner = LoopRunner()

        async def name():
            return asyncio.current_task().get_name()

        async def on_loop():
            return await runner.spawn_background_task(name(), task_name="inner")

        try:
            self.assertEqual(
                runner.spawn_background_task(name(), task_name="outer").result(2),
                "outer",
            )
            self.assertEqual(runner.run_async(on_loop(), timeout=2), "inner")
        finally:
            runner.shutdown_loop(2)
        self.assertIsNone(runner._thread)

    def test_failed_output_does_not_block_other_outputs_or_stop(self):
        output = OutputManager(ResultStore(".", write_csv=False))
        broken, healthy = Mock(), Mock()
        broken.publish.side_effect = OSError("unavailable")
        broken.stop.side_effect = RuntimeError("already stopped")
        output.add_channel(broken)
        output.add_channel(healthy)
        rec = OutputRecord(trigger_seq=7, result="OK")
        with self.assertLogs("vision_runtime.output.manager", level="ERROR") as log:
            output.publish(rec, None)
            output.stop()
        self.assertEqual(len(log.records), 2)
        healthy.publish.assert_called_once_with(rec, None)
        healthy.stop.assert_called_once()
        self.assertEqual(output.store.stats()["ok"], 1)

    def test_heartbeat_survives_batch_counter_reset(self):
        store = ResultStore(".", write_csv=False)
        output = OutputManager(store)
        output.tick()
        store.reset()
        output.tick()
        self.assertEqual(store.heartbeat_seq, 2)

    def test_bad_modbus_payload_is_not_a_successful_read(self):
        with self.assertRaises(TypeError):
            _require_values(None, 2, "test")
        self.assertEqual(_require_values([7], 2, "test"), [7, 0])

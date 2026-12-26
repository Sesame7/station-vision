"""Exercise the station's control paths without opening a device or a socket."""

import queue
import unittest
from argparse import Namespace
from unittest.mock import Mock, call, patch

from core.config.loader import ConfigError, _build_camera_config
from debug_tools.modbus_write_hr_once import _write_request
from trigger.base import TriggerConfig
from trigger.gateway import TriggerGateway
from trigger.modbus import ModbusTrigger
from utils.modbus.modbus_server_io import (
    RECIPE_ACK_ERR,
    RECIPE_ACK_IDLE,
    RECIPE_ACK_OK,
    RECIPE_ACK_RUNNING,
)


class TestControlInputs(unittest.TestCase):
    def test_selected_camera_overrides_common_in_any_order(self):
        cfg = _build_camera_config(
            {
                "type": "mock",
                "mock": {"width": 256},
                "common": {"width": 128, "height": 56},
                "other": {"width": 64},
            },
            "example",
        )
        self.assertEqual((cfg.type, cfg.width, cfg.height), ("mock", 256, 56))
        for bad in ({"common": []}, {"width": 64}, {"mock": {"typo": 2}}):
            with self.subTest(bad=bad), self.assertRaises(ConfigError):
                _build_camera_config({"type": "mock", **bad}, "example")

    def test_register_shortcut_and_generic_addressing(self):
        args = Namespace(hr_offset=50, address=3, slot=None, seq=None, values=[6])
        self.assertEqual(_write_request(args), (53, [6]))
        args.slot, args.seq = 1, 65535
        with patch("builtins.print"), self.assertRaises(SystemExit) as conflict:
            _write_request(args)
        self.assertEqual(conflict.exception.code, 2)
        args.values = None
        self.assertEqual(_write_request(args), (50, [1, 65535]))

    def test_rejected_events_do_not_consume_sequence_numbers(self):
        events = queue.Queue()
        gateway = TriggerGateway(
            events,
            ip_whitelist={"127.0.0.1"},
            debounce_ms=10,
            high_priority_sources={"MODBUS"},
            high_priority_cooldown_ms=80,
        )
        with patch(
            "trigger.gateway.time.perf_counter", side_effect=[1, 1, 1, 1.005, 1.03, 1.1]
        ):
            gateway.set_accepting(False)
            self.assertFalse(gateway.report_raw_trigger("MODBUS"))
            gateway.set_accepting(True)
            self.assertFalse(gateway.report_raw_trigger("TCP", remote_ip="denied"))
            self.assertTrue(gateway.report_raw_trigger("MODBUS"))
            self.assertFalse(gateway.report_raw_trigger("MODBUS"))
            self.assertFalse(gateway.report_raw_trigger("WEB", remote_ip="127.0.0.1"))
            self.assertTrue(
                gateway.report_raw_trigger("TCP", remote_ip=("127.0.0.1", 1234))
            )
        self.assertEqual([events.get_nowait().trigger_seq for _ in range(2)], [1, 2])
        self.assertTrue(events.empty())

    def test_overflow_replaces_oldest_and_reports_only_that_event(self):
        events = queue.Queue(maxsize=1)
        dropped = []
        gateway = TriggerGateway(events, debounce_ms=0, on_overflow=dropped.append)
        self.assertTrue(gateway.report_raw_trigger("A"))
        with self.assertLogs("vision_runtime.gateway", level="WARNING"):
            self.assertTrue(gateway.report_raw_trigger("B"))
        self.assertEqual([d.trigger_seq for d in dropped], [1])
        self.assertEqual(events.get_nowait().trigger_seq, 2)
        events.task_done()
        self.assertEqual(events.unfinished_tasks, 0)


class TestStationHandshake(unittest.TestCase):
    def setUp(self):
        self.io = Mock()
        self.accept = Mock(return_value=True)
        self.switch = Mock(return_value=(True, "ready"))
        self.trigger = ModbusTrigger(
            TriggerConfig(),
            self.accept,
            self.io,
            on_recipe_switch=self.switch,
            loop_runner=Mock(),
        )
        self.poll(1, 65535)

    def poll(self, value, seq):
        self.io.read_coils.return_value = [value]
        self.io.read_holding_registers.return_value = [2, seq]
        self.trigger._poll_once()

    def test_first_poll_does_not_fire_then_each_change_runs_once(self):
        self.accept.assert_not_called()
        self.switch.assert_not_called()
        self.io.write_recipe_ack.assert_called_once_with(
            seq=65535, status=RECIPE_ACK_IDLE
        )
        self.io.reset_mock()
        self.poll(0, 0)
        self.assertEqual(
            self.io.method_calls,
            [
                call.read_coils(0, 1),
                call.read_holding_registers(0, 2),
                call.toggle_di(1),
                call.write_recipe_ack_status(RECIPE_ACK_RUNNING),
                call.write_recipe_ack(seq=0, status=RECIPE_ACK_OK),
            ],
        )
        self.poll(0, 0)
        self.accept.assert_called_once_with("MODBUS")
        self.switch.assert_called_once_with(2)
        self.accept.return_value = False
        self.poll(1, 0)
        self.io.toggle_di.assert_called_once_with(1)

    def test_bad_recipe_is_acknowledged_and_does_not_repeat(self):
        self.switch.side_effect = ValueError("unknown slot")
        with self.assertLogs("vision_runtime.trigger.modbus", level="WARNING"):
            self.poll(1, 3)
        self.poll(1, 3)
        self.io.write_recipe_ack.assert_called_with(seq=3, status=RECIPE_ACK_ERR)
        self.switch.assert_called_once_with(2)
        self.switch.side_effect = None
        self.switch.return_value = True
        self.poll(1, 4)
        self.io.write_recipe_ack.assert_called_with(seq=4, status=RECIPE_ACK_OK)

    def test_io_error_keeps_its_stage_and_cause(self):
        self.io.read_coils.side_effect = OSError("offline")
        with self.assertRaisesRegex(RuntimeError, "read_inputs") as caught:
            self.poll(0, 8)
        self.assertIsInstance(caught.exception.__cause__, OSError)
        self.accept.assert_not_called()

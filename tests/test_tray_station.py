"""Expected values are annotated independently of the detector and of the UI."""

import copy
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import yaml

from core.contracts import OutputRecord
from core.worker import AcqTask, DetectQueueManager, DetectWorker
from detect import RecipeManager, create_detector
from detect.recipe_manager import parse_recipe_yaml
from detect.tray import TrayDetector
from detect.wego_tray import WegoTrayDetector
from main import build_app
from output.hmi import _failed_slot
from output.manager import ResultStore
from output.modbus import _map_result_bits, _map_result_codes
from station.replay import _prepare, replay_folder
from station.samples import CASES, EXAMPLE, sample_image
from station.tuning import inspect_sample, parse_draft

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {
    "ok": [],
    "missing": [("STEM_NOT_FOUND_NG", 0, 1)],
    "height": [("JUNCTION_LINE_HEIGHT_NG", 1, 4)],
    "no-band": [("COLOR_BAND_NOT_FOUND_NG", 0, 5)],
    "offset": [("COLOR_BAND_ALIGNMENT_NG", 0, 3)],
    "mixed": [
        ("COLOR_BAND_ALIGNMENT_NG", 0, 2),
        ("JUNCTION_LINE_HEIGHT_NG", 1, 4),
        ("STEM_NOT_FOUND_NG", 1, 6),
    ],
}


def parameters():
    return parse_recipe_yaml(EXAMPLE.read_text(encoding="utf-8"))


def expected_record(case):
    failures = EXPECTED[case]
    if failures:
        code, row, col = failures[0]
        return "NG", code, f"NG: {code} r={row} c={col}"
    return "OK", "OK", "OK"


class TestCommandLine(unittest.TestCase):
    def test_chinese_help_in_redirected_windows_logs(self):
        for module in ("station", "tools.tuner_windows"):
            with self.subTest(module=module):
                proc = subprocess.run(
                    [sys.executable, "-m", module, "--help"],
                    cwd=ROOT,
                    env={**os.environ, "PYTHONIOENCODING": "cp1252"},
                    capture_output=True,
                    check=False,
                    timeout=20,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("离线调参", proc.stdout.decode("utf-8"))


class TestTrayInspection(unittest.TestCase):
    def test_annotations_and_runtime_contract(self):
        self.assertEqual(CASES.keys(), EXPECTED.keys())
        det = TrayDetector(parameters())
        self.assertIs(WegoTrayDetector, TrayDetector)
        for case, expected in EXPECTED.items():
            with self.subTest(case=case):
                frame = sample_image(case)
                before = frame.copy()
                detail = det.inspect(frame)
                got = [(f.code, f.row, f.col) for f in detail.failures]
                self.assertEqual(got, expected)
                ok, message, overlay, code = det.detect(frame)
                self.assertEqual(
                    ("OK" if ok else "NG", code, message), expected_record(case)
                )
                self.assertEqual(detail.message, message)
                self.assertEqual(detail.ok, ok)
                np.testing.assert_array_equal(overlay, detail.overlay)
                np.testing.assert_array_equal(before, frame)

    def test_defects_are_in_slot_order_and_marked_at_known_pixels(self):
        result = TrayDetector(parameters()).inspect(sample_image("mixed"))
        self.assertEqual([f.deviation_px for f in result.failures], [13.0, 21.0, None])
        for x, y in ((388, 132), (636, 352), (885, 240)):
            with self.subTest(x=x, y=y):
                np.testing.assert_array_equal(result.overlay[y, x], [67, 64, 254])

    def test_preview_does_not_affect_verdict(self):
        frame = sample_image("height")
        for enabled, limit in ((False, 1280), (True, 512), (True, 0)):
            det = create_detector(
                "tray", parameters(), generate_overlay=enabled, preview_max_edge=limit
            )
            ok, message, overlay, code = det.detect(frame)
            self.assertFalse(ok)
            self.assertEqual(("NG", code, message), expected_record("height"))
            if enabled:
                self.assertEqual(overlay.shape[1], limit or frame.shape[1])
            else:
                self.assertIsNone(overlay)

    def test_overlapping_debug_layers_never_change_measurements(self):
        params = parameters()
        layout = params["slot_layout"]
        for side in ("left_anchors", "right_anchors"):
            layout[side][1] = layout[side][0].copy()
        frame = sample_image("offset")
        original = frame.copy()
        plain = TrayDetector(params, generate_overlay=False).inspect(frame)
        params["debug_overlay"] = dict.fromkeys(params["debug_overlay"], True)
        debug = TrayDetector(params).inspect(frame)
        self.assertEqual(debug.readings, plain.readings)
        self.assertEqual(debug.failures, plain.failures)
        self.assertEqual([(f.row, f.col) for f in debug.failures], [(0, 3), (1, 3)])
        np.testing.assert_array_equal(frame, original)
        self.assertFalse(np.array_equal(debug.overlay, frame))

    def test_malformed_frames_never_pass(self):
        det = TrayDetector(parameters())
        for frame in (
            None,
            np.zeros((2, 0)),
            np.zeros((5, 5)),
            np.zeros((5, 5, 3), np.float32),
        ):
            ok, _, _, code = det.detect(frame)
            self.assertFalse(ok)
            self.assertEqual(code, "ERROR")

    def test_legacy_recipes_load_in_both_modes(self):
        directory = ROOT / "config/wego_tray"
        for impl in ("tray", "wego_tray"):
            recipes = RecipeManager(
                impl=impl,
                recipe_dir=str(directory),
                default_recipe="001.yaml",
                preview_enabled=False,
                preview_max_edge=1280,
                input_pixel_format="bgr8",
            )
            for slot, name in enumerate(("001.yaml", "002.yaml"), start=1):
                self.assertEqual(recipes.recipe_name_at_slot(slot), name)
                runtime = recipes.build_detector_for(name)
                offline = parse_draft((directory / name).read_bytes())
                self.assertEqual(runtime.params, offline)
                self.assertIsInstance(runtime, TrayDetector)

    def test_invalid_dimensions_do_not_rewrite_anchors(self):
        params = parameters()
        before = copy.deepcopy(params)
        with self.assertRaisesRegex(ValueError, "ROI outside"):
            inspect_sample(params, np.zeros((77, 55, 3), np.uint8))
        self.assertEqual(params, before)

    def test_schema_rejects_ambiguous_values(self):
        for path, bad in [
            ("stem.hsv.lower", [0, 0]),
            ("stem.min_area_px", False),
            ("stem.min_area_px", 0),
            ("slot_layout.slots_per_row", [1.5, 2]),
            ("slot_layout.left_anchors", [{"x": 1, "y": 2}]),
            ("junction_line.white_by_row", []),
            ("color_band.width_check_px", {"min": 20, "max": 3}),
            ("color_band.alignment_check.tolerance_px", float("nan")),
            ("color_band.alignment_check.tolerence_px", 15),
            ("debug_overlay.stem_mask", "false"),
        ]:
            with self.subTest(field=path):
                params = parameters()
                parts = path.split(".")
                obj = params
                for key in parts[:-1]:
                    obj = obj[key]
                obj[parts[-1]] = bad
                with self.assertRaises((ValueError, TypeError)):
                    TrayDetector(params)

    def test_duplicate_keys_are_not_silently_overwritten(self):
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            parse_recipe_yaml("stem: {min_area_px: 20, min_area_px: 100}")

    def test_failures_exposed_in_station_coordinates_only(self):
        self.assertEqual(
            _failed_slot(expected_record("mixed")[2]), {"row": 0, "col": 2}
        )
        self.assertIsNone(_failed_slot("capture failed: path"))
        self.assertIsNone(_failed_slot("OK"))

    def test_wrong_resolution_is_an_error_not_a_bad_part(self):
        wrong_size = sample_image("ok")[:, :400]
        ok, message, overlay, code = TrayDetector(parameters()).detect(wrong_size)
        self.assertFalse(ok)
        self.assertIsNone(overlay)
        self.assertIn("ROI outside", message)
        self.assertEqual(code, "ERROR")
        records = []

        def collect(rec, preview):
            records.append(rec)
            self.assertIsNone(preview)

        worker = DetectWorker(
            DetectQueueManager(1, collect), collect, TrayDetector(parameters())
        )
        now = datetime.now(UTC)
        with self.assertLogs("vision_runtime.workers", "WARNING"):
            worker.process(AcqTask(1, now, "REPLAY", "mock", 0, now, wrong_size))
        (rec,) = records
        self.assertEqual((rec.result, rec.result_code), ("ERROR", "ERROR"))
        # The existing PLC contract asserts both NG and ERROR on a fault.
        self.assertEqual(_map_result_bits(rec), (0, 1, 1))
        self.assertEqual(_map_result_codes(rec), (3, 2))

    def test_preview_cannot_carry_over_to_a_new_error(self):
        store = ResultStore(".", write_csv=False)
        image = (b"first-frame", "image/jpeg")
        first = OutputRecord(trigger_seq=1, result="OK")
        fault = OutputRecord(trigger_seq=2, result="ERROR")
        store.submit(first, image)
        self.assertEqual(store.latest_preview(), (first, image))
        store.submit(fault, None)
        self.assertEqual(store.latest_preview(), (fault, None))
        self.assertIsNone(store.latest_overlay())
        store.reset()
        self.assertEqual(store.latest_preview(), (None, None))


class TestStationReplay(unittest.TestCase):
    def test_production_pipeline_matches_annotations_without_external_io(self):
        with (
            patch(
                "main.create_trigger", side_effect=AssertionError("external trigger")
            ),
            patch(
                "socket.socket.bind", side_effect=AssertionError("unexpected listener")
            ),
        ):
            records = replay_folder()
        self.assertEqual(len(records), len(EXPECTED))
        for index, (name, rec) in enumerate(records, start=1):
            case = Path(name).stem.split("-", 1)[1]
            self.assertEqual(rec.trigger_seq, index)
            self.assertEqual(rec.source, "REPLAY")
            self.assertEqual(rec.data["tray"]["slots"], 14)
            details = rec.data["tray"]["issues"]
            self.assertEqual(
                [(f["code"], f["row"], f["col"]) for f in details], EXPECTED[case]
            )
            for item in details:
                x, y, w, h = item["roi"]
                self.assertTrue(0 <= x < x + w <= 1 and 0 <= y < y + h <= 1)
            self.assertEqual(
                (rec.result, rec.result_code, rec.message), expected_record(case)
            )

    def test_exported_copy_survives_reload_and_changes_only_affected_decisions(self):
        params = parameters()
        params["color_band"]["alignment_check"]["tolerance_px"] = 13
        result = inspect_sample(params, sample_image("mixed"), synthetic=True)
        self.assertEqual(len(result["failures"]), 2)
        self.assertEqual(result["code"], "JUNCTION_LINE_HEIGHT_NG")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            draft = folder / "配方副本.yaml"
            draft.write_text(result["yaml"], encoding="utf-8")
            self.assertEqual(yaml.safe_load(result["yaml"]), params)
            for case in ("mixed", "offset"):
                cv2.imencode(".png", sample_image(case))[1].tofile(
                    folder / f"{case}.png"
                )
            mixed, offset = replay_folder(draft, folder)
            self.assertEqual(mixed[1].message, result["message"])
            self.assertEqual(offset[1].result, "OK")
            self.assertEqual(len(list(folder.iterdir())), 3)
        self.assertEqual(
            parameters()["color_band"]["alignment_check"]["tolerance_px"], 5
        )

    def test_replay_reads_unicode_paths_without_opencv_file_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "现场 复测"
            folder.mkdir()
            cv2.imencode(".png", sample_image("ok"))[1].tofile(folder / "托盘一.png")
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "station",
                    "replay",
                    "--images",
                    str(folder),
                    "--recipe",
                    str(EXAMPLE),
                ],
                cwd=ROOT,
                capture_output=True,
                timeout=20,
                check=True,
            )
            self.assertIn("托盘一.png  OK", result.stdout.decode("utf-8"))
            self.assertNotIn(b"findDecoder", result.stderr)

    def test_replay_uses_camera_order_for_mixed_case_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for case, name in (("missing", "Z.png"), ("ok", "a.png")):
                cv2.imencode(".png", sample_image(case))[1].tofile(folder / name)
            records = replay_folder(EXAMPLE, folder)
            self.assertEqual(
                [(name, r.result) for name, r in records],
                [("a.png", "OK"), ("Z.png", "NG")],
            )

    def test_switch_keeps_plc_slot_order_across_an_invalid_recipe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = _prepare(root, None, None)
            cfg.detect.switch_guard_ms = 0
            recipes = root / "recipes"
            (recipes / "Z.YAML").write_bytes(EXAMPLE.read_bytes())
            (recipes / "a.yml").write_text("stem: broken", encoding="utf-8")
            with self.assertLogs("vision_runtime.recipe", "WARNING"):
                runtime, _, _ = build_app(cfg)
            try:
                status = runtime.recipe_status()
                self.assertEqual(status["current_slot"], 3)
                self.assertEqual(
                    [(r["name"], r["valid"]) for r in status["slots"]],
                    [("Z.YAML", True), ("a.yml", False), ("replay.yaml", True)],
                )
                store = runtime.app_context.results
                store.submit(OutputRecord(trigger_seq=1, result="OK"), None)
                self.assertFalse(runtime.switch_recipe_slot(2)[0])
                self.assertEqual(store.stats()["ok"], 1)
                self.assertTrue(runtime.switch_recipe_slot(4)[0])
                self.assertEqual(runtime.recipe_status()["current_slot"], 1)
                self.assertEqual(store.stats()["total"], 0)
                self.assertTrue(runtime.switch_recipe_slot(3)[0])
                self.assertEqual(runtime.recipe_status()["current_slot"], 3)
            finally:
                runtime.stop()

    def test_bad_switch_does_not_pause_or_clear_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = _prepare(root, None, None)
            (root / "recipes/z.yaml").write_text("stem: broken", encoding="utf8")
            with self.assertLogs("vision_runtime.recipe", level="WARNING"):
                runtime, _, _ = build_app(cfg)
            try:
                before = runtime.detect_worker.detector
                self.assertTrue(
                    runtime.app_context.trigger_gateway.report_raw_trigger("REPLAY")
                )
                with patch.object(
                    runtime.app_context.trigger_gateway, "set_accepting"
                ) as gate:
                    ok, message = runtime.switch_recipe_slot(2)
                self.assertFalse(ok)
                self.assertIn("invalid", message)
                gate.assert_not_called()
                self.assertEqual(
                    runtime.app_context.trigger_gateway.trigger_queue.qsize(), 1
                )
                self.assertIs(runtime.detect_worker.detector, before)
                self.assertEqual(runtime.recipe_status()["current_slot"], 1)
            finally:
                runtime.stop()

"""The operator screen must pair a tray verdict with that tray's preview."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase, make_mocked_request

from core.contracts import OutputRecord
from output.hmi import _ApiServer
from output.manager import ResultStore


class TestStationScreen(AioHTTPTestCase):
    async def get_application(self):
        self.store = ResultStore(".", write_csv=False)
        self.control = Mock()
        self.control.recipe_status.return_value = {}
        self.control.batch_status.return_value = {}
        context = SimpleNamespace(
            results=self.store,
            simulated=True,
            recipe_api=self.control,
            batch_api=self.control,
        )
        index = Path(__file__).resolve().parents[1] / "output/web/index.html"
        self.api = _ApiServer("127.0.0.1", 0, context, str(index), loop_runner=Mock())
        return self.api.app

    async def test_recipe_and_batch_endpoints_forward_a_valid_selection_once(self):
        self.control.switch_recipe_slot.return_value = (True, "switched")
        self.control.recipe_status.return_value = {"current_slot": 2}
        self.control.set_batch.return_value = (True, "ready")
        self.control.batch_status.return_value = {"name": "test"}
        for path, body, key, expected in [
            ("/recipe/select", {"slot": "2"}, "recipe", {"current_slot": 2}),
            ("/batch/select", {"name": " test "}, "batch", {"name": "test"}),
        ]:
            response = await self.client.post(path, json=body)
            self.assertEqual(response.status, 200)
            self.assertEqual((await response.json())[key], expected)
        self.control.switch_recipe_slot.assert_called_once_with(2)
        self.control.set_batch.assert_called_once_with("test")

    async def test_nonlocal_operator_only_gets_current_preview(self):
        self.store.submit(
            OutputRecord(trigger_seq=1, result="OK"), (b"image", "image/jpeg")
        )
        request = make_mocked_request("GET", "/status").clone(remote="192.0.2.1")
        response = await self.api._status(request)
        self.assertIsNone(json.loads(response.text)["records"][0]["preview_id"])
        with self.assertRaises(web.HTTPForbidden):
            await self.api._history_preview(request)
        self.assertEqual((await self.api._latest_preview(request)).body, b"image")

    async def test_malformed_requests_do_not_change_station_state(self):
        for path, body in (
            ("/recipe/select", [1]),
            ("/recipe/select", {"slot": True}),
            ("/recipe/select", {"slot": 1.9}),
            ("/batch/select", ["example"]),
        ):
            response = await self.client.post(path, json=body)
            self.assertEqual(response.status, 400)
        self.control.switch_recipe_slot.assert_not_called()
        self.control.set_batch.assert_not_called()

    async def test_record_has_tray_location_without_raw_diagnostic_text(self):
        self.store.submit(
            OutputRecord(
                trigger_seq=3,
                result="NG",
                result_code="STEM_NOT_FOUND_NG",
                message="NG: STEM_NOT_FOUND_NG r=1 c=2",
            ),
            None,
        )
        response = await self.client.get("/status")
        data = await response.json()
        self.assertTrue(data["simulated"])
        record = data["records"][0]
        self.assertEqual(record["slot"], {"row": 1, "col": 2})
        self.assertEqual(record["result_code"], "STEM_NOT_FOUND_NG")
        self.assertNotIn("message", record)
        self.assertEqual(data["stats"]["ng"], 1)

    async def test_preview_suppresses_stale_frames_and_keeps_legacy_endpoint(self):
        self.store.submit(
            OutputRecord(trigger_seq=3, result="OK"), (b"tray", "image/jpeg")
        )
        for url in ("/preview/latest?seq=3", "/preview/latest"):
            response = await self.client.get(url)
            self.assertEqual(await response.read(), b"tray")
        self.store.submit(OutputRecord(trigger_seq=4, result="ERROR"), None)
        stale = await self.client.get("/preview/latest?seq=3")
        self.assertEqual(stale.status, 404)
        current = await self.client.get("/preview/latest?seq=4")
        self.assertEqual(current.content_type, "image/svg+xml")
        self.assertIn("ERR", await current.text())

    async def test_status_snapshot_counts_timeout_as_an_error_and_survives_reset(self):
        for seq, result in enumerate(("OK", "NG", "TIMEOUT", "ERROR"), 1):
            self.store.submit(OutputRecord(trigger_seq=seq, result=result), None)
        before = self.store.snapshot()
        payload = await (await self.client.get("/status")).json()
        self.assertEqual(
            payload["stats"],
            {"total": 4, "ok": 1, "ng": 1, "timeout": 1, "error": 2, "pass_rate": 0.25},
        )
        self.assertEqual(payload["stats"], before.stats)
        self.assertEqual(payload["latest_seq"], 4)
        self.store.reset()
        fresh = await (await self.client.get("/status")).json()
        self.assertEqual(fresh["records"], [])
        self.assertEqual(fresh["stats"], dict.fromkeys(before.stats, 0))
        self.assertEqual(len(before.records), 4)
        self.assertEqual(before.stats["total"], 4)

    async def test_local_review_cannot_cross_recipe_reset_or_reuse_an_id(self):
        first = OutputRecord(trigger_seq=3, result="OK")
        self.store.submit(first, (b"one", "image/jpeg"))
        self.store.submit(OutputRecord(trigger_seq=4), None)
        data = await (await self.client.get("/status")).json()
        key = data["records"][1]["preview_id"]
        path = f"/preview/history/{key}"
        image = await self.client.get(path)
        self.assertEqual(await image.read(), b"one")
        self.assertEqual(image.headers["Cache-Control"], "no-store")
        self.store.reset()
        self.store.submit(first, (b"two", "image/jpeg"))
        self.assertEqual((await self.client.get(path)).status, 404)
        self.assertNotEqual(self.store.snapshot().records[0][1], key)

    async def test_review_eviction_is_bounded_by_bytes_and_record_count(self):
        self.store.PREVIEW_BUDGET = 6
        for n in range(3):
            self.store.submit(OutputRecord(trigger_seq=n), (b"aaaa", "image/jpeg"))
        recs = self.store.snapshot().records
        self.assertIsNotNone(recs[0][1])
        self.assertIsNone(recs[1][1])
        self.assertIsNone(recs[2][1])
        for n in range(self.store.max_records):
            self.store.submit(OutputRecord(trigger_seq=n + 3), None)
        self.assertIsNone(self.store.preview_by_id(recs[0][1]))
        self.assertEqual(len(self.store.snapshot().records), self.store.max_records)

"""The operator screen must pair a tray verdict with that tray's preview."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from aiohttp.test_utils import AioHTTPTestCase

from core.contracts import OutputRecord
from output.hmi import _ApiServer
from output.manager import OutputManager, ResultStore


class TestStationScreen(AioHTTPTestCase):
    async def get_application(self):
        self.store = ResultStore(".", write_csv=False)
        context = SimpleNamespace(results=OutputManager(self.store), simulated=True)
        index = Path(__file__).resolve().parents[1] / "output/web/index.html"
        return _ApiServer("127.0.0.1", 0, context, str(index), loop_runner=Mock()).app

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

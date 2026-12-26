"""Transfer original frames and effective parameters through the two local APIs."""

import io
import json
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZIP_DEFLATED, ZipFile

import cv2
import numpy as np
from aiohttp import MultipartReader, web
from aiohttp.test_utils import (
    AioHTTPTestCase,
    TestClient,
    TestServer,
    make_mocked_request,
)

from core.contracts import OutputRecord
from detect.tray import TrayDetector
from main import build_app
from output.hmi import _ApiServer
from output.manager import ResultStore
from output.sampling import SampleShelf
from station.bundle import legacy_verdicts, pack_samples, parse_draft, unpack_samples
from station.replay import _prepare
from station.samples import EXAMPLE, sample_image
from station.tuning import create_app, serve

OP = {"X-Station": "operator"}
TUNER = {"X-Station": "tuner"}


def record(seq=1, result="OK"):
    return OutputRecord(
        trigger_seq=seq,
        result=result,
        result_code="OK" if result == "OK" else "STEM_NOT_FOUND_NG",
        triggered_at=datetime(2026, 2, 10, 4, 2, 6, 350000, tzinfo=UTC),
    )


def keys(shelf):
    return [e["key"] for e in shelf.status()["items"]]


class TestSamples(unittest.TestCase):
    def setUp(self):
        self.shelf = SampleShelf()
        self.recipe = parse_draft(EXAMPLE.read_bytes())
        self.image = sample_image("ok")

    def capture(self, seq=1, verdict="OK", path=None):
        self.shelf.record(record(seq, verdict), self.image, self.recipe, path)

    def test_no_unsolicited_memory_retention_stop_and_clear(self):
        self.capture()
        self.assertFalse(keys(self.shelf))
        self.shelf.control("ng")
        self.capture(1)
        self.capture(2, "TIMEOUT")
        self.capture(3, "NG")
        chosen = keys(self.shelf)
        self.assertEqual([i.seq for i in self.shelf.select(chosen)], [3])
        self.shelf.control("stop")
        self.capture(4, "NG")
        self.assertEqual(keys(self.shelf), chosen)
        self.shelf.control("recent")
        self.assertFalse(keys(self.shelf))
        with self.assertRaises(ValueError):
            self.shelf.select(chosen)

    def test_memory_and_frame_limits_stop_collection(self):
        self.shelf.control("all")
        with patch("output.sampling.MEMORY_LIMIT", self.image.nbytes):
            self.capture(1)
            self.capture(2)
        self.assertEqual(len(keys(self.shelf)), 1)
        self.assertEqual(self.shelf.status()["mode"], "ready")
        self.shelf.control("all")
        for i in range(1, 10):
            self.capture(i)
        self.assertEqual(self.shelf.status()["mode"], "ready")
        self.assertEqual(
            [x.seq for x in self.shelf.select(keys(self.shelf))], list(range(1, 7))
        )

    def test_operator_can_hold_a_selection_while_new_frames_arrive(self):
        with self.assertRaises(ValueError):
            self.shelf.control("hold")
        with tempfile.TemporaryDirectory() as tmp:
            photo = Path(tmp) / "saved.png"
            cv2.imencode(".png", self.image)[1].tofile(photo)
            self.capture(path=str(photo))
            chosen = keys(self.shelf)
            self.shelf.control("hold")
            for seq in range(2, 12):
                self.capture(seq, path=str(photo))
            self.assertEqual(self.shelf.status()["mode"], "held")
            self.assertEqual(keys(self.shelf), chosen)
            self.assertEqual(
                self.shelf.select(chosen)[0].read_image()[1], photo.read_bytes()
            )
            self.shelf.control("resume")
            self.assertEqual(
                [s.seq for s in self.shelf.select(keys(self.shelf))], list(range(6, 12))
            )
            with self.assertRaises(ValueError):
                self.shelf.select(chosen)
            self.shelf.control("hold")
            self.shelf.control("recent")
            self.assertFalse(keys(self.shelf))

    def test_no_export_of_replaced_or_evicted_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            photo = Path(tmp) / "生产机原图.bmp"
            cv2.imencode(".bmp", self.image)[1].tofile(photo)
            self.capture(path=str(photo))
            first = keys(self.shelf)
            self.assertNotIn(tmp, json.dumps(self.shelf.status()))
            for seq in range(2, 8):
                self.capture(seq, path=str(photo))
            with self.assertRaises(ValueError):
                self.shelf.select(first)
            current = self.shelf.select(keys(self.shelf)[:1])
            blob = pack_samples(current)
            self.assertNotIn("生产机原图".encode(), blob.getvalue())
            _, rows = unpack_samples(blob)
            self.assertEqual(rows[0][1], photo.read_bytes())
            photo.write_bytes(b"replacement")
            with self.assertRaises(ValueError):
                pack_samples(current)

    def test_invalid_selections_and_mixed_recipes_are_rejected(self):
        self.shelf.control("all")
        self.capture()
        self.recipe = parse_draft(EXAMPLE.read_bytes())
        self.recipe["stem"]["min_area_px"] += 1
        self.capture(2)
        chosen = keys(self.shelf)
        for bad in (None, {}, [], ["../path"], [chosen[0]] * 2, [[]]):
            with self.subTest(keys=bad), self.assertRaises(ValueError):
                self.shelf.select(bad)
        with self.assertRaisesRegex(ValueError, "不同配方"):
            pack_samples(self.shelf.select(chosen))

    def test_import_rejects_modified_manifest_paths_and_compressed_files(self):
        self.shelf.control("all")
        self.capture()
        data = pack_samples(self.shelf.select(keys(self.shelf)))
        with ZipFile(data) as z:
            originals = {name: z.read(name) for name in z.namelist()}
        for replace, compression in [
            ({"../image.png": b"data"}, 0),
            ({"records.csv": b"partial"}, 0),
            ({}, ZIP_DEFLATED),
            (
                {"records.csv": originals["records.csv"].replace(b"_00001", b"_00002")},
                0,
            ),
        ]:
            buf = io.BytesIO()
            with ZipFile(buf, "w", compression=compression) as z:
                for name, value in {**originals, **replace}.items():
                    z.writestr(name, value)
            with self.assertRaises(ValueError):
                unpack_samples(buf)

    def test_legacy_csv_matches_time_and_id_and_skips_ambiguous_rows(self):
        table = b"id,trigger_time,result\n1,04:02:06.350Z,NG\n1,07:02:06.350Z,OK\n1,07:02:06.350Z,NG\n2,04:02:06.350Z,OK\n2,"
        self.assertEqual(
            legacy_verdicts(table),
            {"04-02-06.350Z_00001": "NG", "04-02-06.350Z_00002": "OK"},
        )


class TestStationIntegration(unittest.TestCase):
    def test_samples_follow_runtime_and_are_cleared_on_recipe_switch(self):
        with tempfile.TemporaryDirectory() as tmp, patch("output.hmi.HmiOutput"):
            root = Path(tmp)
            cfg = _prepare(root, None, None)
            (root / "recipes/second.yaml").write_bytes(EXAMPLE.read_bytes())
            cfg.detect.switch_guard_ms = 0
            cfg.output.hmi.enabled = True
            runtime, triggers, _ = build_app(cfg)
            self.assertFalse(triggers)
            shelf = runtime.app_context.samples
            self.assertIsNotNone(shelf)
            runtime.start()
            try:
                gateway = runtime.app_context.trigger_gateway
                for seq in (1, 2):
                    self.assertTrue(gateway.report_raw_trigger("DEMO"))
                    deadline = time.monotonic() + 3
                    while not keys(shelf) and time.monotonic() < deadline:
                        time.sleep(0.01)
                    chosen = keys(shelf)
                    self.assertEqual(len(chosen), 1)
                    sample = shelf.select(chosen)[0]
                    self.assertEqual(
                        sample.seq,
                        runtime.app_context.results.latest_records[-1].trigger_seq,
                    )
                    self.assertEqual(sample.recipe, parse_draft(EXAMPLE.read_bytes()))
                    if seq == 1:
                        self.assertTrue(runtime.switch_recipe_slot(2)[0])
                        self.assertEqual(runtime.recipe_status()["current_slot"], 2)
                        self.assertFalse(keys(shelf))
                        with self.assertRaises(ValueError):
                            shelf.select(chosen)
            finally:
                runtime.stop()

    def test_portable_tuner_starts_on_an_available_loopback_port(self):
        def fake_run(app, *, sock, print, **_):
            self.assertEqual(sock.getsockname()[0], "127.0.0.1")
            self.assertGreater(sock.getsockname()[1], 0)
            print("ready")

        with (
            patch("station.tuning.web.run_app", side_effect=fake_run),
            patch("builtins.print"),
            patch("webbrowser.open_new_tab") as open_tab,
        ):
            serve(0)
            open_tab.assert_not_called()
            serve(0, open_browser=True)
            open_tab.assert_called_once()
            self.assertRegex(open_tab.call_args.args[0], r"^http://127\.0\.0\.1:\d+/$")


class TestTransferHttp(AioHTTPTestCase):
    async def get_application(self):
        self.samples = SampleShelf()
        context = SimpleNamespace(
            samples=self.samples,
            results=ResultStore(".", write_csv=False),
        )
        index = Path(__file__).resolve().parents[1] / "output/web/index.html"
        self.api = _ApiServer("127.0.0.1", 0, context, str(index), loop_runner=Mock())
        return self.api.app

    async def test_burst_matches_the_exact_frame_and_recipe_across_both_servers(self):
        res = await self.client.post("/samples", headers=OP, json={"action": "all"})
        self.assertEqual(res.status, 200)
        image = sample_image("missing")
        params = parse_draft(EXAMPLE.read_bytes())
        params["stem"]["min_area_px"] += 5
        self.samples.record(record(4, "NG"), image, params, None)
        image.fill(0)
        status = await (await self.client.get("/status")).json()
        item = status["samples"]["items"][0]
        response = await self.client.post(
            "/samples", headers=OP, json={"action": "export", "keys": [item["key"]]}
        )
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.content_type, "application/zip")
        data = await response.read()
        with ZipFile(io.BytesIO(data)) as z:
            self.assertEqual(
                sorted(z.namelist()), ["01_00004.png", "recipe.yaml", "records.csv"]
            )
            self.assertEqual(legacy_verdicts(z.read("records.csv")), {"01_00004": "NG"})
        async with TestClient(TestServer(create_app())) as tuner:
            result = await tuner.post("/api/bundle", headers=TUNER, data=data)
            self.assertEqual(result.status, 200)
            body = MultipartReader.from_response(result)
            meta = json.loads(await (await body.next()).text())
            self.assertEqual(meta["recipe"], params)
            self.assertEqual(meta["rows"][0]["result"], "NG")
            part = await body.next()
            self.assertEqual(part.filename, "01_00004.png")
            output = cv2.imdecode(
                np.frombuffer(await part.read(), np.uint8), cv2.IMREAD_COLOR
            )
            np.testing.assert_array_equal(output, sample_image("missing"))
            self.assertEqual(
                TrayDetector(meta["recipe"]).inspect(output).code, item["code"]
            )
            self.assertIsNone(await body.next())
            invalid = await tuner.post("/api/bundle", headers=TUNER, data=b"not a zip")
            self.assertEqual(invalid.status, 400)

    async def test_saved_bmp_is_streamed_to_the_tuner_without_reencoding(self):
        params = parse_draft(EXAMPLE.read_bytes())
        pixels = sample_image("ok")
        bmp = cv2.imencode(".bmp", pixels)[1].tobytes()
        self.assertGreater(len(bmp), 1024**2)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "capture.bmp"
            path.write_bytes(bmp)
            self.samples.record(record(), pixels, params, str(path))
            response = await self.client.post(
                "/samples",
                headers=OP,
                json={"action": "export", "keys": keys(self.samples)},
            )
            self.assertEqual(response.status, 200)
            self.assertEqual(response.content_type, "application/zip")
            package = io.BytesIO(await response.read())
        async with TestClient(TestServer(create_app())) as tuner:
            imported = await tuner.post("/api/bundle", headers=TUNER, data=package)
            self.assertEqual(imported.status, 200)
            form = MultipartReader.from_response(imported)
            meta = json.loads(await (await form.next()).text())
            self.assertEqual(meta["rows"][0]["result"], "OK")
            image = await form.next()
            self.assertEqual(image.filename, "01_00001.bmp")
            self.assertEqual(await image.read(), bmp)
            self.assertIsNone(await form.next())

    async def test_only_same_origin_loopback_can_control_sampling(self):
        for headers in (
            {},
            {**OP, "Origin": "http://elsewhere.invalid"},
            {**OP, "Host": "example.invalid"},
        ):
            response = await self.client.post(
                "/samples", json={"action": "all"}, headers=headers
            )
            self.assertEqual(response.status, 403)
        remote = make_mocked_request("POST", "/samples", headers=OP).clone(
            remote="192.0.2.30"
        )
        with self.assertRaises(web.HTTPForbidden):
            await self.api._samples(remote)
        self.assertIsNone(json.loads((await self.api._status(remote)).text)["samples"])
        self.assertEqual(self.samples.status()["mode"], "recent")

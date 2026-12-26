"""Exercise the local tuner as a browser client, including image uploads."""

import io
import json

import cv2
from aiohttp import FormData
from aiohttp.test_utils import AioHTTPTestCase

from station.samples import EXAMPLE, sample_image
from station.tuning import MAX_RECIPE_BYTES, create_app, parse_draft

HEADERS = {"X-Station": "tuner"}


def image_form(frame):
    body = FormData()
    body.add_field("recipe", json.dumps(parse_draft(EXAMPLE.read_bytes())))
    body.add_field(
        "image",
        io.BytesIO(cv2.imencode(".bmp", frame)[1].tobytes()),
        filename="多处异常.bmp",
        content_type="image/bmp",
    )
    return body


class TestTuningWeb(AioHTTPTestCase):
    async def get_application(self):
        return create_app()

    async def test_edited_demo_can_be_reimported_without_changing_defaults(self):
        demo = await (await self.client.get("/api/demo")).json()
        params = demo["recipe"]
        params["color_band"]["alignment_check"]["tolerance_px"] = 13
        form = FormData(default_to_multipart=True)
        form.add_field("recipe", json.dumps(params))
        form.add_field("sample", "mixed")
        response = await self.client.post("/api/inspect", data=form, headers=HEADERS)
        self.assertEqual(response.status, 200)
        data = await response.json()
        self.assertEqual(len(data["failures"]), 2)
        self.assertEqual(data["code"], "JUNCTION_LINE_HEIGHT_NG")
        loaded = await self.client.post(
            "/api/recipe", data=data["yaml"].encode(), headers=HEADERS
        )
        self.assertEqual(await loaded.json(), params)
        fresh = await (await self.client.get("/api/demo")).json()
        self.assertEqual(fresh["recipe"], parse_draft(EXAMPLE.read_bytes()))

    async def test_bitmap_larger_than_recipe_limit_preserves_all_defects(self):
        response = await self.client.post(
            "/api/inspect", data=image_form(sample_image("mixed")), headers=HEADERS
        )
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        result = await response.json()
        self.assertEqual(len(result["slots"]), 14)
        self.assertEqual(
            [x["deviation_px"] for x in result["failures"]], [13, 21, None]
        )
        self.assertTrue(result["overlay"].startswith("data:image/jpeg;base64,"))

    async def test_wrong_size_returns_diagnostic_instead_of_a_verdict(self):
        response = await self.client.post(
            "/api/inspect", data=image_form(sample_image("ok")[:50]), headers=HEADERS
        )
        self.assertEqual(response.status, 400)
        self.assertIn("ROI outside", (await response.json())["error"])

    async def test_bad_or_oversized_recipe_is_rejected(self):
        for text, code in [(b"a: 1\na: 2", 400), (b" " * (MAX_RECIPE_BYTES + 1), 413)]:
            response = await self.client.post("/api/recipe", data=text, headers=HEADERS)
            self.assertEqual(response.status, code)

    async def test_tuner_exposes_no_station_controls_and_rejects_foreign_posts(self):
        for path in ("/trigger", "/recipe/select", "/batch/select"):
            response = await self.client.post(path, headers=HEADERS)
            self.assertEqual(response.status, 404)
        for headers in ({}, {**HEADERS, "Origin": "http://elsewhere.invalid"}):
            response = await self.client.post(
                "/api/recipe", data=EXAMPLE.read_bytes(), headers=headers
            )
            self.assertEqual(response.status, 403)

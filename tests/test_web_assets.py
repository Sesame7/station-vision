import os
import tempfile
import unittest
from html import unescape
from pathlib import Path

from tools.export_inspection import write_html

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))
WEB_DIR = os.path.join(REPO_ROOT, "output", "web")
INDEX_PATH = os.path.join(WEB_DIR, "index.html")
CSS_PATH = os.path.join(WEB_DIR, "hmi.css")
JS_PATH = os.path.join(WEB_DIR, "hmi.js")


class TestWebAssets(unittest.TestCase):
    def test_offline_review_includes_license_and_image_terms(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "review.html"
            write_html(target, {}, {"source": "sample", "overlay": "example"})
            html = target.read_text(encoding="utf-8")
        license_text = (Path(REPO_ROOT) / "LICENSE").read_text(encoding="utf-8")
        self.assertEqual(unescape(html).count(license_text.strip()), 1)
        self.assertIn("/station-vision/blob/main/NOTICE.md", html)
        self.assertNotIn("<!-- standalone-license -->", html)

    def test_split_asset_files_exist(self):
        self.assertTrue(os.path.isfile(INDEX_PATH), f"missing file: {INDEX_PATH}")
        self.assertTrue(os.path.isfile(CSS_PATH), f"missing file: {CSS_PATH}")
        self.assertTrue(os.path.isfile(JS_PATH), f"missing file: {JS_PATH}")
        self.assertTrue(os.path.isfile(os.path.join(WEB_DIR, "review.js")))

    def test_index_references_static_assets(self):
        with open(INDEX_PATH, "r", encoding="utf-8") as f:
            html = f.read()
        self.assertIn('href="/static/hmi.css"', html)
        self.assertIn('src="/static/hmi.js"', html)
        # Ensure index stays as a thin shell and does not regress to inline blobs.
        self.assertNotIn("<style>", html)
        self.assertNotIn("<script>\n", html)

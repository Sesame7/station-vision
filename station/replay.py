"""Sequential replay through the station, with all device and network I/O off."""

import tempfile
import time
from pathlib import Path

import cv2
import yaml

from camera.mock import MockCamera
from core.config import load_config
from main import build_app

from .samples import CASES, EXAMPLE, sample_image


def _prepare(root: Path, recipe: Path | None, folder: Path | None):
    if (recipe is None) != (folder is None):
        raise ValueError("Pass a tray recipe and images together")
    text = (recipe or EXAMPLE).read_text(encoding="utf-8-sig")
    recipes = root / "recipes"
    recipes.mkdir()
    (recipes / "replay.yaml").write_text(text, encoding="utf-8")
    if folder is None:
        folder = root / "samples"
        folder.mkdir()
        for index, case in enumerate(CASES):
            path = folder / f"{index + 1:02}-{case}.png"
            cv2.imencode(".png", sample_image(case))[1].tofile(path)
    # Do not import a station configuration from the sample folder.
    config = {
        "runtime": {"save_dir": str(root)},
        "camera": {
            "type": "mock",
            "common": {"save_images": False, "capture_output_format": "bgr8"},
            "mock": {
                "image_dir": str(folder.resolve()),
                "order": "name_asc",
                "end_mode": "stop",
            },
        },
        "trigger": {
            "debounce_ms": 0,
            "tcp": {"enabled": False},
            "modbus": {"enabled": False},
        },
        "detect": {
            "impl": "tray",
            "recipe_dir": "recipes",
            "default_recipe": "replay.yaml",
            "preview_enabled": False,
        },
        "output": {
            "hmi": {"enabled": False},
            "modbus": {"enabled": False},
            "write_csv": False,
            "overlay_archive": {"enabled": False},
        },
    }
    (root / "main_replay.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    return load_config(str(root))


def run_demo():
    """Serve the real operator screen against a fixed, synthetic mock station."""
    with tempfile.TemporaryDirectory(prefix="station-demo-") as tmp:
        cfg = _prepare(Path(tmp), None, None)
        cfg.camera.end_mode = "loop"
        cfg.output.hmi.enabled = True
        cfg.detect.preview_enabled = True
        cfg.comm.http.host = "127.0.0.1"
        cfg.comm.http.port = 8766
        runtime, triggers, _ = build_app(cfg)
        if triggers or runtime.app_context.modbus_io is not None:
            raise RuntimeError("Unexpected interface in demo configuration")
        try:
            runtime.start()
            runtime.app_context.trigger_gateway.report_raw_trigger("DEMO")
            print(
                "Station Vision · 模拟相机   http://127.0.0.1:8766/   Ctrl+C 退出",
                flush=True,
            )
            runtime.run()
        except KeyboardInterrupt:
            pass
        finally:
            runtime.stop()


def replay_folder(recipe: Path | None = None, images: Path | None = None):
    """Accept exactly one trigger per frame. A missed result is a replay error."""
    with tempfile.TemporaryDirectory(prefix="station-replay-") as tmp:
        cfg = _prepare(Path(tmp), recipe, images)
        runtime, triggers, _ = build_app(cfg)
        camera = runtime.camera_worker.camera
        if (
            not isinstance(camera, MockCamera)
            or triggers
            or runtime.app_context.modbus_io is not None
        ):
            raise RuntimeError("Replay cannot use external I/O")
        runtime.start()
        results = []
        try:
            for seq, name in enumerate(camera.sample_names, start=1):
                if not runtime.app_context.trigger_gateway.report_raw_trigger("REPLAY"):
                    raise RuntimeError(f"Trigger rejected for {name}")
                deadline = time.monotonic() + 10
                # Only one trigger is outstanding. Wait for capture, then detection,
                # using one deadline instead of polling the full history every 5 ms.
                for worker in (runtime.camera_worker, runtime.detect_worker):
                    if not worker.wait_idle(deadline - time.monotonic()):
                        raise TimeoutError(f"{worker.name} timed out for {name}")
                runtime.check_health()
                record, _ = runtime.app_context.results.latest_preview()
                if record is None or record.trigger_seq != seq:
                    raise RuntimeError(f"No matching result for {name}")
                if record.result not in ("OK", "NG"):
                    raise RuntimeError(f"{name} {record.result} {record.message}")
                results.append((name, record))
        finally:
            runtime.stop()
        return results

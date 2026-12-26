"""Stateless, loopback-only tuning. No station imports, file writes or directory API."""

import asyncio
import base64
import csv
import io
import json
import socket
import time
from dataclasses import asdict
from pathlib import Path

import cv2
import numpy as np
import yaml
from aiohttp import MultipartWriter, web

from detect.tray import TrayDetector
from utils.image_codec import encode_image_jpeg, resize_image_max_edge

from .bundle import (
    MAX_BUNDLE_BYTES,
    MAX_IMAGE_BYTES,
    MAX_INDEX_BYTES,
    MAX_RECIPE_BYTES,
    legacy_verdicts,
    parse_draft,
    unpack_samples,
)
from .samples import CASES, EXAMPLE, sample_image

WEB = Path(__file__).with_name("web")


async def _read_upload(request, limit):
    buf = io.BytesIO()
    async for chunk in request.content.iter_chunked(256 * 1024):
        if buf.tell() + len(chunk) > limit:
            raise web.HTTPRequestEntityTooLarge(
                max_size=limit, actual_size=buf.tell() + len(chunk)
            )
        buf.write(chunk)
    return buf


def _open_bundle(data: io.BytesIO):
    recipe, samples = unpack_samples(data)
    # Browser File objects are the same as those from the regular image picker.
    # No server-side session, untrusted filenames on disk or base64 expansion.
    body = MultipartWriter("form-data")
    meta = {"recipe": recipe, "rows": [row for row, _ in samples]}
    body.append(json.dumps(meta)).set_content_disposition("form-data", name="meta")
    for row, image in samples:
        body.append(io.BytesIO(image)).set_content_disposition(
            "form-data", name="image", filename=row["image"]
        )
    return body


def _preview(image: np.ndarray, synthetic: bool) -> str:
    if synthetic:
        data = cv2.imencode(".png", image)[1].tobytes()
        mime = "image/png"
    else:
        data, mime = encode_image_jpeg(resize_image_max_edge(image, 2048), quality=94)
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def inspect_sample(params: dict, image: np.ndarray, *, synthetic=False):
    """Full pixel coordinates and all failed slots. Only the display is resized."""
    detector = TrayDetector(params, preview_max_edge=0)
    h, w = image.shape[:2]
    start = time.perf_counter()
    result = detector.inspect(image)
    elapsed = (time.perf_counter() - start) * 1000
    if result.overlay is None:
        raise ValueError(result.message)
    return {
        "code": result.code,
        "ok": result.ok,
        "message": result.message,
        "failures": [asdict(item) for item in result.failures],
        "slots": [asdict(r) for r in result.readings],
        "width": w,
        "height": h,
        "ms": round(elapsed, 1),
        "source": _preview(image, synthetic),
        "overlay": _preview(result.overlay, synthetic),
        "params": detector.params,
        "yaml": yaml.safe_dump(detector.params, sort_keys=False, allow_unicode=True),
    }


def _image(fields):
    if "sample" in fields:
        name = fields["sample"].decode()
        if name not in CASES or "image" in fields:
            raise ValueError("请选择一个模拟样本或一张图片")
        return sample_image(name)
    data = fields.get("image")
    if not data:
        raise ValueError("请选择图片")
    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("图片无法解码")
    return image


def _trial(params, image):
    result = TrayDetector(params, generate_overlay=False).inspect(image)
    if result.code == "ERROR":
        return {"verdict": "ERROR", "error": result.message, "issues": []}
    return {
        "verdict": "OK" if result.ok else "NG",
        "code": result.code,
        "issues": [asdict(f) for f in result.failures],
    }


def _inspect(fields):
    params = parse_draft(fields["recipe"])
    image = _image(fields)
    return inspect_sample(params, image, synthetic="sample" in fields)


def _compare(fields):
    """Compare one frame at a time, never retaining uploaded files or overlays."""
    if "baseline" not in fields:
        raise ValueError("缺少原配方")
    before = parse_draft(fields["baseline"])
    after = parse_draft(fields["recipe"])
    image = _image(fields)
    old = _trial(before, image)
    new = old if before == after else _trial(after, image)
    return {"baseline": old, "current": new}


async def _read_fields(request):
    if request.content_type != "multipart/form-data":
        raise ValueError("需要图片和配方")
    fields = {}
    reader = await request.multipart()
    async for field in reader:
        if (
            field.name not in ("sample", "image", "recipe", "baseline")
            or field.name in fields
        ):
            raise ValueError("重复或未知字段")
        limit = MAX_IMAGE_BYTES if field.name == "image" else MAX_RECIPE_BYTES
        data = bytearray()
        while chunk := await field.read_chunk():
            data.extend(chunk)
            if len(data) > limit:
                raise web.HTTPRequestEntityTooLarge(
                    max_size=limit, actual_size=len(data)
                )
        fields[field.name] = data
    if "recipe" not in fields:
        raise ValueError("请选择配方")
    return fields


@web.middleware
async def local_only(request, handler):
    if request.host.partition(":")[0] not in {"127.0.0.1", "localhost"}:
        raise web.HTTPForbidden()
    if request.method == "POST":
        origin = request.headers.get("Origin")
        if (origin and origin != f"http://{request.host}") or request.headers.get(
            "X-Station"
        ) != "tuner":
            raise web.HTTPForbidden()
    try:
        response = await handler(request)
    except (
        ValueError,
        TypeError,
        yaml.YAMLError,
        csv.Error,
        OverflowError,
        RecursionError,
    ) as exc:
        response = web.json_response({"error": str(exc)[:400]}, status=400)
    except cv2.error:
        response = web.json_response({"error": "图片或检测参数无效"}, status=400)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data: blob:; frame-ancestors 'none'; base-uri 'none'"
    )
    return response


def create_app():
    app = web.Application(client_max_size=MAX_RECIPE_BYTES, middlewares=[local_only])
    lock = asyncio.Lock()

    async def index(_request):
        return web.FileResponse(WEB / "index.html")

    async def demo(_request):
        return web.json_response(
            {"recipe": parse_draft(EXAMPLE.read_bytes()), "cases": list(CASES)}
        )

    async def recipe(request):
        return web.json_response(parse_draft(await request.read()))

    async def bundle(request):
        async with lock:
            buf = await _read_upload(request, MAX_BUNDLE_BYTES)
            writer = await asyncio.to_thread(_open_bundle, buf)
        return web.Response(body=writer)

    async def index_csv(request):
        data = await _read_upload(request, MAX_INDEX_BYTES)
        return web.json_response(
            await asyncio.to_thread(legacy_verdicts, data.getvalue())
        )

    async def inspect(request):
        task = _compare if request.path == "/api/compare" else _inspect
        async with lock:
            result = await asyncio.to_thread(task, await _read_fields(request))
        return web.json_response(result)

    app.router.add_get("/", index)
    app.router.add_get("/api/demo", demo)
    app.router.add_post("/api/recipe", recipe)
    app.router.add_post("/api/bundle", bundle)
    app.router.add_post("/api/records", index_csv)
    app.router.add_post("/api/inspect", inspect)
    app.router.add_post("/api/compare", inspect)
    app.router.add_static("/ui", WEB)
    return app


def serve(port: int, *, open_browser: bool = False):
    # The portable build uses an OS-assigned port so an existing station can stay up.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", port))
        url = f"http://127.0.0.1:{listener.getsockname()[1]}/"

        def ready(_message: str):
            print(f"Station Vision · 离线调参   {url}", flush=True)
            print("调参期间请保留此窗口。按 Ctrl+C 退出。", flush=True)
            if open_browser:
                import webbrowser

                webbrowser.open_new_tab(url)

        web.run_app(create_app(), sock=listener, access_log=None, print=ready)

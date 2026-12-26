from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol

import cv2
from aiohttp import web

from core.contracts import OutputRecord
from station.bundle import pack_samples
from utils.lifecycle import LoopRunner

if TYPE_CHECKING:  # pragma: no cover - type hints only
    from core.runtime import ResultReadApi


class AppContextLike(Protocol):
    @property
    def trigger_gateway(self) -> Any: ...

    @property
    def results(self) -> ResultReadApi: ...

    @property
    def recipe_api(self) -> Any: ...

    @property
    def batch_api(self) -> Any: ...


L = logging.getLogger("vision_runtime.output.hmi")


def _failed_slot(message: str) -> dict[str, int] | None:
    match = re.fullmatch(r"NG: [A-Z_]+ r=(\d+) c=(\d+)", message or "")
    if not match:
        return None
    return {"row": int(match[1]), "col": int(match[2])}


def _to_unix_ms(val: datetime | None) -> int | None:
    if not isinstance(val, datetime):
        return None
    ref = val.astimezone(UTC) if val.tzinfo else val.replace(tzinfo=UTC)
    return int(ref.timestamp() * 1000.0)


def _serialize_record(rec: OutputRecord, preview_id: str | None) -> dict[str, Any]:
    # Keep status payload lean; frontend formats timestamps and other UI fields.
    return {
        "trigger_seq": int(rec.trigger_seq or 0),
        "result": str(rec.result or ""),
        "result_code": str(rec.result_code or ""),
        # Only expose the tray location, never raw camera errors or paths.
        "slot": _failed_slot(rec.message),
        "tray": (rec.data or {}).get("tray"),
        "preview_id": preview_id,
        "duration_ms": float(rec.duration_ms or 0.0),
        "triggered_at_ms": _to_unix_ms(rec.triggered_at),
    }


def _parse_since_seq(raw: str | None) -> int | None:
    if not raw:
        return None
    try:
        val = int(raw)
    except ValueError:
        return None
    return val if val >= 0 else None


async def _read_json_object(request: web.Request) -> dict[str, Any] | None:
    try:
        body = await request.json()
    except (ValueError, TypeError, LookupError):
        return None
    return body if isinstance(body, dict) else None


def _local(request: web.Request) -> bool:
    return request.remote in {"127.0.0.1", "::1"} and request.host.partition(":")[
        0
    ].lower() in {"localhost", "127.0.0.1"}


class _ApiServer:
    def __init__(
        self,
        host: str,
        port: int,
        context: AppContextLike,
        index_path: str,
        *,
        loop_runner: LoopRunner,
    ):
        self.host = host
        self.port = port
        self.context = context
        self.index_path = index_path
        self.app = web.Application()
        self._setup_routes()
        self._runner = None
        self._site = None
        self._started = False
        self._loop_runner = loop_runner
        self._packing = asyncio.Lock()

    def _setup_routes(self):
        routes = self.app.router
        routes.add_get("/", self._index)
        routes.add_get("/index.html", self._index)
        routes.add_static("/static/", os.path.dirname(self.index_path))
        routes.add_get("/status", self._status)
        routes.add_get("/preview/latest", self._latest_preview)
        routes.add_get("/preview/history/{key}", self._history_preview)
        routes.add_post("/samples", self._samples)
        routes.add_post("/trigger", self._trigger)
        routes.add_post("/recipe/select", self._recipe_select)
        routes.add_post("/batch/select", self._batch_select)

    async def _index(self, _request: web.Request):
        return web.FileResponse(self.index_path)

    async def _status(self, _request: web.Request):
        store = self.context.results
        history = store.recent_records()
        latest_seq = int(history[0][0].trigger_seq or 0) if history else None
        since_seq = _parse_since_seq(_request.query.get("since_seq"))
        full_snapshot = (
            since_seq is None or latest_seq is None or latest_seq < since_seq
        )
        local = _local(_request)
        records = [
            _serialize_record(rec, key if local else None)
            for rec, key in history
            if full_snapshot or rec.trigger_seq > since_seq
        ]
        payload = {
            "records": records,
            "samples": self._sample_status() if local else None,
            "archive_enabled": getattr(self.context, "archive_enabled", False),
            "simulated": bool(getattr(self.context, "simulated", False)),
            "stats": store.stats(),
            "max_records": store.max_records,
            "heartbeat_seq": store.heartbeat_seq(),
            "latest_seq": latest_seq,
            "full_snapshot": full_snapshot,
            "recipe": None,
            "batch": None,
        }
        recipe_api = getattr(self.context, "recipe_api", None)
        if recipe_api is not None:
            payload["recipe"] = recipe_api.recipe_status()
        batch_api = getattr(self.context, "batch_api", None)
        if batch_api is not None:
            payload["batch"] = batch_api.batch_status()
        return web.json_response(payload, headers={"Cache-Control": "no-store"})

    async def _history_preview(self, request: web.Request):
        # Preserve the existing networked live view. Historical images
        # are only for the operator on the station itself.
        if not _local(request):
            raise web.HTTPForbidden()
        item = self.context.results.preview_by_id(request.match_info["key"])
        if item is None:
            raise web.HTTPNotFound()
        data, ctype = item
        return web.Response(
            body=data, content_type=ctype, headers={"Cache-Control": "no-store"}
        )

    async def _latest_preview(self, request: web.Request):
        rec, item = self.context.results.latest_preview()
        expected = request.query.get("seq")
        if rec is None or (expected is not None and expected != str(rec.trigger_seq)):
            return web.Response(status=404)
        if item is not None:
            data, ctype = item
            return web.Response(body=data, content_type=ctype)

        # No binary preview available: for ERROR/TIMEOUT, return a placeholder preview
        # with a large abbreviation so HMI still shows a clear state.
        result = str(rec.result or "").upper()
        abbr = "ERR" if result == "ERROR" else ("TO" if result == "TIMEOUT" else "")
        if not abbr:
            return web.Response(status=404)
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">
  <rect width="100%" height="100%" fill="#000"/>
  <text x="50%" y="50%" fill="#ff3b30" font-size="220" font-family="Arial, sans-serif"
    font-weight="700" text-anchor="middle" dominant-baseline="middle">{abbr}</text>
</svg>"""
        return web.Response(body=svg.encode("utf-8"), content_type="image/svg+xml")

    def _sample_status(self):
        shelf = getattr(self.context, "samples", None)
        return shelf.status() if shelf else None

    async def _samples(self, request: web.Request):
        origin = request.headers.get("Origin")
        if (
            not _local(request)
            or request.headers.get("X-Station") != "operator"
            or (origin and origin != f"http://{request.host}")
        ):
            raise web.HTTPForbidden()
        shelf = getattr(self.context, "samples", None)
        if shelf is None:
            raise web.HTTPNotFound()
        body = await _read_json_object(request) or {}
        action = body.get("action")
        headers = {"Cache-Control": "no-store"}
        try:
            if action != "export":
                shelf.control(action)
                return web.json_response(shelf.status(), headers=headers)
            if self._packing.locked():
                return web.json_response({"error": "正在生成另一个调试包"}, status=409)
            async with self._packing:
                items = shelf.select(body.get("keys"))
                content = await asyncio.to_thread(pack_samples, items)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400, headers=headers)
        except (cv2.error, MemoryError, OSError):
            return web.json_response(
                {"error": "原图不可用，请重新留样或减少张数"},
                status=409,
                headers=headers,
            )
        headers["Content-Disposition"] = "attachment; filename=station-samples.zip"
        return web.Response(
            body=content, content_type="application/zip", headers=headers
        )

    async def _trigger(self, request: web.Request):
        remote_ip = request.remote
        ok = self.context.trigger_gateway.report_raw_trigger("WEB", remote_ip=remote_ip)
        return web.json_response({"accepted": ok})

    async def _recipe_select(self, request: web.Request):
        recipe_api = getattr(self.context, "recipe_api", None)
        if recipe_api is None:
            return web.json_response(
                {"ok": False, "message": "recipe switching unavailable"},
                status=404,
            )
        body = await _read_json_object(request)
        if body is None:
            return web.json_response(
                {"ok": False, "message": "invalid json body"},
                status=400,
            )
        raw_slot = body.get("slot")
        if raw_slot is None:
            return web.json_response(
                {"ok": False, "message": "recipe slot is required"},
                status=400,
            )
        try:
            if type(raw_slot) not in (str, int):
                raise TypeError("Expected an integer slot")
            slot = int(raw_slot)
        except (TypeError, ValueError):
            return web.json_response(
                {"ok": False, "message": "recipe slot must be an integer"},
                status=400,
            )
        ok, message = await asyncio.to_thread(recipe_api.switch_recipe_slot, slot)
        recipe_payload = recipe_api.recipe_status()
        return web.json_response(
            {"ok": bool(ok), "message": str(message), "recipe": recipe_payload},
            status=200 if ok else 400,
        )

    async def _batch_select(self, request: web.Request):
        batch_api = getattr(self.context, "batch_api", None)
        if batch_api is None:
            return web.json_response(
                {"ok": False, "message": "batch switching unavailable"},
                status=404,
            )
        body = await _read_json_object(request)
        if body is None:
            return web.json_response(
                {"ok": False, "message": "invalid json body"},
                status=400,
            )
        name = str(body.get("name") or "").strip()
        if not name:
            return web.json_response(
                {"ok": False, "message": "batch name is required"},
                status=400,
            )
        ok, message = await asyncio.to_thread(batch_api.set_batch, name)
        batch_payload = batch_api.batch_status()
        return web.json_response(
            {"ok": bool(ok), "message": str(message), "batch": batch_payload},
            status=200 if ok else 400,
        )

    def start(self):
        if self._started:
            return
        try:
            self._loop_runner.run_async(self._serve(), timeout=1.0)
        except Exception:
            self.stop()
            raise
        self._started = True

    async def _serve(self):
        self._runner = web.AppRunner(self.app, access_log=None)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, self.host, self.port)
        await self._site.start()
        L.info("HMI web service running @ http://%s:%d", self.host, self.port)

    def stop(self):
        async def _cleanup():
            if self._runner:
                await self._runner.cleanup()
            self._runner = None
            self._site = None

        self._loop_runner.run_async(_cleanup(), timeout=0.5)
        self._started = False
        L.info("HMI web service stopped")

    def raise_if_failed(self):
        if not self._started:
            return
        runner = self._runner
        site = self._site
        if runner is None or site is None:
            raise RuntimeError("HMI web service stopped unexpectedly")
        server = getattr(site, "_server", None)
        if server is None:
            raise RuntimeError("HMI web service server missing")
        is_serving = getattr(server, "is_serving", None)
        if callable(is_serving) and not bool(is_serving()):
            raise RuntimeError("HMI web service is not serving")


class HmiOutput:
    def __init__(
        self,
        host: str,
        port: int,
        context: AppContextLike,
        index_path: str,
        *,
        loop_runner: LoopRunner,
    ):
        self.server = _ApiServer(
            host,
            port,
            context,
            index_path=index_path,
            loop_runner=loop_runner,
        )

    def start(self):
        self.server.start()

    def stop(self):
        self.server.stop()

    def publish(self, rec: OutputRecord, overlay: tuple[bytes, str] | None):
        # HMI pulls data via HTTP; no push needed.
        _ = rec, overlay

    def publish_heartbeat(self, ts: float | None = None):
        # Heartbeat is served via /status; no push needed.
        _ = ts

    def raise_if_failed(self):
        self.server.raise_if_failed()

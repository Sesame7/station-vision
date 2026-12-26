# Output Module Design Notes

## 1. Goals and Boundaries

- After detection completes, fan out to Output immediately. Output has no internal queue/backpressure/timeout; the only backpressure point is Camera→Detect (see `runtime`).
- Heartbeat: Output channels may expose a 1 Hz heartbeat indicating "channel online". This does not represent full pipeline health.
- Keep the latest result and a small optional history for HMI/debugging; this module is not a full health-management layer.
- Do not re-compress or resize previews; by default, upstream already provides a compressed preview.
- File writing boundary: only Output may optionally write logs/CSV-like result summaries; images are saved only by Camera; other modules do not write files.
- Config fields and defaults are defined in `config.md` and are not expanded here; log switches/paths are also configuration-driven. Communication endpoints (host/port/offsets) are under `comm`.

## 2. Interfaces and Responsibilities

- `OutputChannel`: `start()/stop()` manage resources; `publish(rec, overlay)` is a synchronous entry (`overlay` may be `None`). Any IO inside the channel must be made asynchronous by the channel itself (prefer helpers from `utils/lifecycle.py` such as `spawn_background_task` or `run_async`). A channel must not call `shutdown_loop`. Channels may optionally expose `raise_if_failed()` for runtime health checks.
- Optional: `publish_heartbeat(ts)` to expose an online heartbeat (e.g., toggle Modbus bit or update HMI indicator).
- `OutputManager`: holds the channel list and fans out results. In-memory history/stats/latest preview are maintained by `ResultStore` (which `OutputManager` proxies to HMI/Modbus readers). On `publish`, it stores first, then calls channels in order; exceptions must not block later channels.

## 3. Channel Semantics (Summary)

- HMI: HTTP query only (no push). Endpoints `/status`, `/preview/latest`, `/trigger` (manual trigger), `/recipe/select`, `/batch/select`, and local `/samples`. Data sources are the runtime result read API (`AppContext.results`, implemented by `OutputManager`). Static resource `web/index.html`.
  - `/status` supports incremental pull with `since_seq` and returns lightweight records (`trigger_seq/result/result_code/slot/duration_ms/triggered_at_ms`) plus `latest_seq/full_snapshot` for client resync. The `simulated` flag identifies the mock camera. A tray failure reports a zero-based `slot` with row and column. The screen displays local time and one-based locations.
  - The optional `tray` field includes the number of slots and a list of issues. Each issue includes a zero-based location, code and a normalized rectangle in x, y, width, height order. The operator can review these while the live display keeps polling.
  - On loopback, `preview_id` lets the browser load `/preview/history/{key}` with caching disabled. Each image has its own opaque key independent of the trigger sequence. History is bounded by record count and a 12 MiB compressed image budget. Eviction may leave a record without an image. Reset clears this cache. The separate current preview remains available through the original endpoint.
  - `/preview/latest?seq=N` only serves the preview for the requested trigger if it is still current. A later result without an image clears the old preview. The unparameterized endpoint is still supported.
  - `/recipe/select` accepts a slot command and triggers runtime recipe switching.
  - `/batch/select` updates the active batch id used by overlay archive output.
  - The batch input appears only when overlay archival is enabled. A tray detector with an enabled HMI also offers local sample export. The service checks the loopback peer, host, origin when present, and operator header before accepting a sampling request.
  - The sample shelf tracks the last six saved OK/NG originals by file reference. Holding the current set preserves those references while new files arrive. A requested burst instead copies up to six subsequent frames or NG frames into a 112 MiB pixel budget after result publication. Reset and recipe switch clear this state. Camera files remain untouched.
  - On request the operator downloads a flat ZIP with `recipe.yaml`, `records.csv` and selected originals. ZIP creation runs off the detection thread. There is a 48 MiB limit per file and 128 MiB limit per transfer. These limits are independent of the preview cache. The offline tuner reads verified members in memory and never extracts paths from the archive.
  - Display logic: when there is no recent result, summary areas show an explicit empty state (e.g., “Idle”). When `result=ERROR` or `TIMEOUT`, `/preview/latest` returns a red SVG placeholder for on-site visibility.
  - Empty-state API: `/preview/latest` returns 404 when no preview exists.
- Modbus: `ModbusOutput` maps OutputRecord to result codes/bits, and `ModbusIO` performs register writes only. It updates Discrete Inputs (DI / function-code-2 area: OK/NG/ERR + toggles) and Input Registers (IR / function-code-4 area: timestamps/seq/codes). For PLC it only distinguishes OK/NG; Timeout/Error also map to NG (business NG and ERROR are unified as an NG signal; naming still uses NG/ERROR prefixes for upper-layer display). When emitting a result, update IR → DI bits → toggle result.
- CSV: asynchronously write result summaries in a background writer thread (no explicit rate limit in current implementation).

## 4. Integration Order

- Startup: SystemRuntime constructs channels and OutputManager → `start()` channels → begin accepting `publish`.
- Shutdown: stop channels first; each channel/adapter must complete its own task cleanup. Closing the async loop is done uniformly by SystemRuntime via `shutdown_loop()`; Output must not close the loop directly.
- `publish` is called synchronously by `DetectWorker`, so channels are responsible for making their own IO asynchronous and avoiding prolonged blocking of the detect thread.

## 5. Logging

- Default is terminal logs. If enabled in config, a channel may persist its own logs (such as result summaries). Paths/formats are channel-defined, but must not include raw preview data.

## 6. Test Points

- OutputManager: after multiple `publish` calls, last/history/preview remain consistent; an exception in one channel does not affect other channels.
- HMI: API data are consistent; when there is no preview, `/preview/latest` returns 404; recipe/batch APIs return consistent status and error messages.
- Modbus/TCP/GPIO/CSV: each channel should follow its output semantics and avoid blocking the detect thread; after channel shutdown, no dangling tasks should remain.

# Tray inspection

The offline tuner, mock replay and station use `detect.tray.TrayDetector` and
`detect.tray_recipe.TrayRecipe`. The legacy `wego_tray` key and Python class
name refer to this implementation. See [the single-station notes](single-station.md)
for workflow, naming and compatibility checks.

## 1. Goals and Constraints

- The station runs one detector through one `DetectWorker`. The older overexposure detector remains a smoke test.
- Queue decoupling: consumes the Camera→Detect queue; Detect→Output has no queue—after processing, results fan out directly.
- The main configuration selects a recipe directory and a default recipe. Both entry points validate the same tray parameters.
- Unified color: 3-channel images are always BGR (OpenCV semantics). If RGB is needed, the plugin must explicitly convert.
- Preview is display-only: original images are saved by Camera if enabled; Detect does not persist original images.

## 2. Contracts and Validation

- OutputRecord fields, time semantics, and channel conventions use `core/contracts` as the single source of truth and are not repeated here. The pipeline converts detection output into OutputRecord before fan-out.
- Input validation: dtype/channel (mono8/bgr8), dimensions, ROI bounds are detector responsibilities.
- Result constraints: top-level keys are fixed; extensions go into `data`. Plugins must not modify `trigger_seq/source/device_id`.
- Exceptions/timeouts: the worker classifies elapsed detect time as `TIMEOUT`, but detector/preview-encode/publish exceptions currently follow fail-fast semantics (the `DetectWorker` thread exits and runtime health checks stop the service).

## 3. Preview and Overlay

- The detector may return an overlay image; the worker optionally encodes it as JPEG for HMI preview.
- Preview encoding is controlled by `detect.preview_enabled`. Overlay generation follows the same switch when creating the detector.
- `detect.preview_max_edge` limits preview image size by the longest edge (default `1280`, `0` disables downscale). Detection itself still runs on full resolution input.
- `tray_overlay.py` draws on one copy of the input. Masks, junctions and band marks are drawn in stage order so overlapping slots never read the annotations. Disabling previews skips the copy.

## 4. DetectWorker Behavior

- Long-running thread: pulls tasks from the queue; when idle, block with a short timeout; respond to stop.
- Per-frame timeout: evaluated by the worker; when exceeding the threshold, the result is marked `TIMEOUT`. The thread is not forcibly aborted.
- Queue overflow: handled upstream by DropHead; DetectWorker will not see frames that were dropped.
- Shutdown: no detector-level close is currently invoked by the worker; detector teardown (if any) should be handled by the creator.

## 5. Logging

- Detection information is returned upstream through the result (`message` / `data`). Terminal logs follow the global logging policy.

## 6. Station and tuning results

The tray worker and tuner each call `inspect(image)` once per trial. The legacy
`detect(image)` API still returns `(ok, message, overlay, code)`. The message
identifies the first failure by row, column and stage. The station publishes
the failed slots and their normalized regions in `data.tray`. The tuner also
returns measurements for passed slots in source pixels. Missing measurements
are null. Logs and API coordinates start at zero. The UI counts from one.

The junction score measures mean white coverage below the candidate minus
mean coverage above it. A flat or reversed transition cannot establish a
height. The optional `junction_line.split.min_contrast` ranges from 0 to 1
and defaults to 0. Only positive scores meeting this minimum contribute to
the row median. With a restricted hue range, out-of-range pixels contribute
zero saturation to the column median. This prevents isolated points of the
target hue from forming a full band.

An empty image, unsupported pixel format or tray ROI outside the frame produces
`ERROR`. Neither entry point changes the anchor coordinates to fit a new image.

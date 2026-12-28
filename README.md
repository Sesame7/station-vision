# Station Vision

One fixed camera inspects a tray on each trigger. When a tray fails, an operator can take the images, active recipe and verdicts to another PC and rerun the **same OpenCV detector** offline.

**[Inspect a tray in your browser ↗](https://sesame7.github.io/station-vision/?lang=en)** · [Windows tuner and offline viewer](https://github.com/Sesame7/station-vision/releases/tag/v0.2.0-beta.1) · [中文说明](README.zh-CN.md)

[![Frame 00022, row 1, column 1. The junction is 36 pixels above the row median, outside a tolerance of 15 pixels. Open the interactive review.](docs/inspection/review.png)](https://sesame7.github.io/station-vision/?lang=en)

## Why did this tray fail?

The [three-row recipe](config/wego_tray/001.yaml) checks 51 positions. The first part in the top row sits visibly higher than its neighbors. Its junction is **36 pixels above the row median**, outside the ±15 px limit. The detector stops there for that slot. Blank band measurements mean the checks were skipped.

Run the same frame with the [two-row recipe](config/wego_tray/002.yaml) and it passes. That recipe covers only the bottom two rows. **The top row went unchecked.** This is why the station exports the actual recipe alongside each group of samples.

The [interactive review](https://sesame7.github.io/station-vision/?lang=en) shows the image, overlay and measurements from this public Git LFS frame. Click any part or use the arrow keys. It runs entirely in the browser with no upload or device connection.

## Try it offline

The [Windows x64 preview](https://github.com/Sesame7/station-vision/releases/tag/v0.2.0-beta.1) includes six synthetic examples. Extract the whole ZIP and run `StationVision-Tune.exe`. No Python, camera driver or PLC is needed. The operator screen and tuning controls are in Chinese. The interactive viewer supports English and Chinese.

For the full source, use Python 3.12 or 3.13 in a virtual environment. From the repository root, run these commands with that environment active.

```sh
python -m pip install -r requirements.txt
python -m station replay
```

Expect **1 OK and 5 NG**. The six cases cover a good tray, a missing part, a height error, a missing band, a shifted band and multiple issues. The synthetic demo does not require Git LFS.

| To try | Run in a separate terminal | Open |
| --- | --- | --- |
| Review and tune images | `python -m station tune --open` | [Local tuner](http://127.0.0.1:8765/) |
| Trigger the simulated station | `python -m station run --demo` | [Operator screen](http://127.0.0.1:8766/) |

Open the bundled sample ZIP in the tuner. Change **允许偏移** (band offset tolerance) from 5 to 13 px. Run **整组对比** (compare all). One tray changes from NG to OK. A second tray still fails, but its issue count falls from three to two. [See the six expected results](docs/single-station.md#六张合成图). These numbers demonstrate a boundary case. Keep production thresholds tied to a verified quality standard.

## Reproduce

Use a Git checkout with Git LFS for the original 3072 × 2048 frame. Both commands replay every image present in the directory. Find `06-07-09.629Z_00022.bmp` in the output.

```sh
git lfs pull --include="data/mock_images/*.bmp"
python -m station replay --recipe config/wego_tray/001.yaml --images data/mock_images
python -m station replay --recipe config/wego_tray/002.yaml --images data/mock_images
```

To fetch just [frame 00022](data/mock_images/06-07-09.629Z_00022.bmp), use its filename in the include pattern. Copy that BMP to an empty directory and pass the directory to `--images` to skip other LFS pointers.

| Recipe | Positions | Result on frame 00022 |
| --- | ---: | --- |
| 001 | 51 | `NG: JUNCTION_LINE_HEIGHT_NG r=0 c=0` |
| 002 | 34 | `OK` |

The log uses zero-based indices. The screen starts at row 1, column 1. [Regenerate the read-only example](tools/export_inspection.py) with `python -m tools.export_inspection`. Use `--html review.html` to create a single offline file.

## From the line to a desk

1. **Collect** up to six originals from the local operator screen. Select saved frames or request the next captures, optionally just rejects. Export before switching recipes or stopping the station.
2. **Open** the ZIP directly in the tuner. For older stations, choose a day folder with originals and `records.csv`, then load the matching tray YAML.
3. **Compare** the recorded verdict, the initial recipe and your proposed changes. Export a CSV and a separate YAML draft. The tuner never updates the station.

**Keep drafts outside the live recipe directory.** Filenames determine PLC recipe slot numbers. Adding or renaming a file can change their mapping. Treat exported field bundles as private production data.

## Where the work happens

| Task | Code |
| --- | --- |
| Trigger and acquire a frame | [Trigger sources](trigger/) · [Camera adapters](camera/) · [Worker queues](core/worker.py) |
| Inspect the tray | [Detector](detect/tray.py) · [Measurements](detect/tray_signals.py) · [Recipe validation](detect/tray_recipe.py) · [Overlay](detect/tray_overlay.py) |
| Report the result | [Operator screen](output/hmi.py) · [History and CSV](output/manager.py) · [PLC output](output/modbus.py) |
| Reproduce a verdict | [Sample collection](output/sampling.py) · [Bundle format](station/bundle.py) · [Tuner](station/tuning.py) · [Replay](station/replay.py) |

Regular commits skip Windows packaging. [Build and verify a portable tuner on demand](docs/portable-tuner.md) when a colleague needs a copy for a PC without Python.

## Scope and verification

This project combines the former VisionRuntime and [tray tuner](https://github.com/Sesame7/wego-tray-tuner). It targets one station, one BGR8 camera and evenly spaced positions within each row. The detector checks stem location, junction height, band width and offset. The station reports via Modbus and CSV.

**The combined release is an offline-tested preview.** The original tools were used on one production station. This revision still needs camera, PLC, timing and error-recovery checks on the target equipment. The public images have no independent quality labels and cannot establish accuracy.

- [Module map (中文)](docs/main.md) · [Station runtime](docs/runtime.md) · [Inspection logic](docs/detect.md)
- [Configuration](docs/config.md) · [Outputs and sampling](docs/output.md) · [Deployment](docs/deploy.md)
- [Migration notes (中文)](docs/single-station.md) · [Field guide (中文)](docs/tuning-quick-start.txt) · [Build the tuner (中文)](docs/portable-tuner.md)
- [Maintenance and issue reports](CONTRIBUTING.md) · [Private security reports](SECURITY.md)

## License and sample images

The original software and accompanying documentation text use the [MIT license](LICENSE). The [offline viewer](https://github.com/Sesame7/station-vision/releases/download/v0.2.0-beta.1/StationVision-Review-with-notices.html) includes the full license. Frame 00022 is a real capture. Its previews, overlays and measurements have [separate reuse terms](NOTICE.md). Run `python -m station replay` for six synthetic examples without production data.

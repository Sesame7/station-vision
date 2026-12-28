# Maintenance and issue reports

I maintain Station Vision as needed for a single camera and a single tray
inspection station. The station, replay tool and offline tuner share the
[tray detector](detect/tray.py).

## Reporting a problem

For a reproducible problem, [open an issue](https://github.com/Sesame7/station-vision/issues/new/choose)
in English or Chinese. Include the command or screen, steps to reproduce,
expected and actual results, operating system, Python version if applicable,
and release or commit. Use a synthetic example when possible. Keep production
images, exported station bundles and live settings private.

Report security issues privately using the [security policy](SECURITY.md).

## Inspection checks

- Reproduce the same frame and recipe in the tuner and replay tool.
- Check threshold changes against a known expected result. An old station
  verdict alone cannot establish ground truth.
- Check existing recipe keys and PLC slot numbering with simulated inputs.
  Record which checks still need the camera or PLC.

## Local setup

Create an environment with `python -m venv .venv`. Activate it with
`.\.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate`
in Bash, then run `python -m pip install -r requirements.txt`.

## Local checks

To match CI, install Ruff with `python -m pip install ruff==0.17.8`.

- `ruff check .`
- `ruff format --check .`
- `python -m unittest discover -s tests -v`
- `node --test tests/test_file_selection.mjs` for browser file grouping with a recent Node.js installation
- `python -m station replay` for an end-to-end synthetic run

The interactive example lives in `docs/inspection/`. With the public frame
available through Git LFS, run `python -m tools.export_inspection` to regenerate
its two previews and measurements. Check the published explanation and cover
against the resulting numbers. For a single-file viewer, add `--html review.html`.
The export checks the original image digest before processing any pixels.

The project adds the C901 complexity check to the default Ruff rules. Keep
measurement code independent of the camera and test station control paths
with mock inputs. The offline demo uses generated frames only.

## Packaging

Windows packaging runs only on request. To test a release candidate, run [CI](https://github.com/Sesame7/station-vision/actions/workflows/ci.yml) manually with **Build and verify the Windows x64 offline tuner** selected, or use `gh workflow run ci.yml --ref main -f build_tuner=true`. The ZIP is available in the run's artifacts for seven days. Publication remains a separate step. [Local build instructions (中文)](docs/portable-tuner.md)

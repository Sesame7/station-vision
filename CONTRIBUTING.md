# Contributing Guide

Issues and contributions are welcome in English or Chinese. Use the operator's
terms in the two Chinese interfaces. Keep changes focused on a single camera,
a single station and the tray inspection workflow.

## What We Welcome

- Reproducible issues with synthetic or cleared examples
- Improvements to capture, sample review or offline tuning
- Tests of compatibility with existing recipe keys and PLC slot numbering
- Simplifications that remove duplicate configuration or detection code

Keep the detector in `detect/tray.py` shared by the station, replay and tuner.
A change to a defect threshold needs a known expected result. An old station
verdict alone cannot establish ground truth. Keep private frame sets, field
packages and live configuration out of public reports and fixtures.

## Reporting Issues

Please use the issue templates when possible and include these details.

- A clear summary
- Steps to reproduce (for bugs)
- Expected vs actual behavior
- Environment details (OS, Python, version/commit)

Security vulnerabilities should be reported privately. See `SECURITY.md`.

## Development Setup

```bash
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# Linux/macOS
source .venv/bin/activate
pip install -r requirements.txt
```

## Local checks

Run the relevant checks and include the results in your PR. To match CI, install Ruff with `python -m pip install ruff==0.17.8`.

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

Normal pushes and pull requests skip the Windows package. To test a release candidate, run [CI](https://github.com/Sesame7/station-vision/actions/workflows/ci.yml) manually with **Build and verify the Windows x64 offline tuner** selected, or use `gh workflow run ci.yml --ref main -f build_tuner=true`. The ZIP is available in the run's artifacts for seven days. Publication remains a separate step. [Local build instructions (中文)](docs/portable-tuner.md)

## Pull Requests

- Keep PRs focused and small.
- Describe what changed and why.
- State what you checked offline and which behaviors still need a device.

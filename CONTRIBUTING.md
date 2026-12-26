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

Please use the issue templates when possible. Include:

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

## Optional Checks

If you can, please run one or more of the following and note the results in your PR:

- `ruff check .`
- `ruff format --check .`
- `python -m unittest discover -s tests -v`
- `node --test tests/test_file_selection.mjs` for browser file grouping with a recent Node.js installation
- `python -m compileall -q .`

The project adds the C901 complexity check to the default Ruff rules. Keep
measurement code independent of the camera and test station control paths
with mock inputs. The offline demo uses generated frames only.

## Pull Requests

- Keep PRs focused and small.
- Describe what changed and why.
- State what you checked offline and which behaviors still need a device.

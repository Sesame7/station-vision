# Station Vision deployment

The portable tuner runs by itself. The following instructions cover the **station** process on a test machine. The combined preview still needs equipment acceptance. For a local demonstration use `python -m station run --demo`. The repository's example configuration uses a mock camera but also enables Modbus and the HMI.

## Prepare a candidate

Keep the approved version and its matching configuration available for rollback. Existing installations can retain their `VisionRuntime` directory, service name and `main.py --config-dir` launcher. The examples below use those paths.

1. Extract the full station source into a separate version directory. Its root contains `main.py`, `station/` and `requirements.txt`. The Windows tuner ZIP contains only the offline tuner.
2. Keep the site configuration and output outside that directory. Set `runtime.save_dir` to an absolute, writable path such as `/opt/visionruntime/data` or `C:\VisionRuntime\data`.
3. Supply exactly one `main_*.yaml` or `main_*.yml` in the chosen config directory. Check `detect.recipe_dir`, `detect.default_recipe` and the sorted list of recipe filenames against PLC slot numbers. Keep drafts elsewhere.
4. Check the [camera adapter](camera.md), its SDK, frame size, BGR8 output, trigger source and [result mapping](output.md) for the target machine. Review listener addresses before using the [site configuration](config.md).

## Offline check

Use a virtual environment in the candidate directory with Python 3.12 or 3.13. Test on the intended machine before updating any startup command. A clean replay gives one OK and five NG results without using network triggers or a camera.

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m station replay
```

### Linux

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m station replay
```

For offline installation, prepare a wheel directory for the target platform and Python version in advance. Give pip `--no-index --find-links <wheel-directory>` when installing from it. Install the camera vendor's runtime separately when required by the adapter.

## Equipment check

The following commands enable whatever the site configuration specifies, including real I/O. Run one instance from the candidate root during commissioning. Avoid concurrent access by an existing service.

```powershell
.\.venv\Scripts\python.exe -m station run --config-dir C:\VisionRuntime\config
```

```sh
.venv/bin/python -m station run --config-dir /opt/visionruntime/config
```

- Verify actual exposure, part alignment, normal and rejected samples, trigger intervals and busy conditions.
- Exercise timeouts, a missing frame, recipe selection and failed switch recovery. Check the result bits and counters against the PLC. An invalid inspection region now raises a detection error.
- Export a sample locally, open it on a second PC and compare its verdict with the archived CSV. Check the original pixels and recipe, particularly if camera storage uses JPEG.
- Stop the process and confirm that the camera and ports can be reopened.

## Startup after acceptance

On Windows, configure the approved working directory and its interpreter in the existing startup task or shortcut. For example, if the accepted checkout is `C:\VisionRuntime\current`, use `C:\VisionRuntime\current\.venv\Scripts\python.exe` with arguments `-m station run --config-dir C:\VisionRuntime\config` and set **Start in** to `C:\VisionRuntime\current`. Use a local browser shortcut to the configured HMI address for sampling.

On Linux, an existing `visionruntime.service` may point to an accepted release through `/opt/visionruntime/current`. Replace `YOUR_USER` with the service account.

```ini
[Unit]
Description=Station Vision tray inspection
After=network.target

[Service]
Type=simple
User=YOUR_USER
WorkingDirectory=/opt/visionruntime/current
ExecStart=/opt/visionruntime/current/.venv/bin/python -m station run --config-dir /opt/visionruntime/config
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
```

After changing the unit, run `sudo systemctl daemon-reload`. Start the approved service with `sudo systemctl start visionruntime`, then check `systemctl status visionruntime`. For rollback, stop the candidate, restore both the previous release path and the corresponding configuration, then repeat the equipment checks.

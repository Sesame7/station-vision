"""Build an offline Windows tuner with a self-contained synthetic exercise."""

import argparse
import platform
import subprocess
import sys
import tempfile
from importlib.metadata import distribution
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from detect.tray import TrayDetector
from output.sampling import Sample
from station.bundle import pack_samples, parse_draft
from station.samples import CASES, EXAMPLE, sample_image

ROOT = Path(__file__).resolve().parents[1]
NAME = "StationVision-Tune"


def example_bundle() -> bytes:
    """Fixed synthetic frames only. Never scan a local data or config directory."""
    detector = TrayDetector(parse_draft(EXAMPLE.read_bytes()), generate_overlay=False)
    samples = []
    for seq, name in enumerate(CASES, 1):
        image = sample_image(name)
        verdict = detector.inspect(image)
        samples.append(
            Sample(
                key=name,
                seq=seq,
                utc=f"2000-01-01T00:00:{seq:02d}+00:00",
                verdict="OK" if verdict.ok else "NG",
                code=verdict.code,
                recipe=detector.params,
                source=image,
            )
        )
    return pack_samples(samples).getvalue()


def add_notices(archive: ZipFile) -> None:
    base = f"{NAME}/licenses"
    archive.write(ROOT / "LICENSE", f"{NAME}/LICENSE.txt")
    archive.write(ROOT / "NOTICE.md", f"{NAME}/NOTICE.md")
    archive.write(Path(sys.base_prefix) / "LICENSE.txt", f"{base}/Python/LICENSE.txt")
    versions = [f"Python {platform.python_version()}"]
    for name in (
        "aiohttp",
        "aiohappyeyeballs",
        "aiosignal",
        "attrs",
        "frozenlist",
        "idna",
        "multidict",
        "numpy",
        "opencv-python",
        "propcache",
        "pyinstaller",
        "PyYAML",
        "typing-extensions",
        "yarl",
    ):
        package = distribution(name)
        versions.append(f"{package.name} {package.version}")
        for item in package.files or []:
            if ".dist-info/" in str(item) and item.name.upper().startswith(
                ("LICENSE", "COPYING", "NOTICE")
            ):
                rel = str(item).split(".dist-info/", 1)[1].removeprefix("licenses/")
                archive.write(package.locate_file(item), f"{base}/{name}/{rel}")
    archive.writestr(f"{base}/versions.txt", "\n".join(versions) + "\n")


def build(target: Path, folder: Path) -> None:
    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onedir",
        "--console",
        "--noupx",
        "--log-level",
        "WARN",
        "--name",
        NAME,
        "--paths",
        str(ROOT),
        "--distpath",
        str(folder / "dist"),
        "--workpath",
        str(folder / "build"),
        "--specpath",
        str(folder / "spec"),
        "--add-data",
        f"{EXAMPLE}:station",
    ]
    for asset in sorted((ROOT / "station/web").iterdir()):
        if asset.suffix in {".html", ".js", ".css"}:
            args.extend(("--add-data", f"{asset}:station/web"))
    for module in ("tkinter", "pymodbus", "camera", "trigger", "output", "main"):
        args.extend(("--exclude-module", module))
    subprocess.run([*args, str(ROOT / "tools/tuner_windows.py")], cwd=ROOT, check=True)
    dist = folder / "dist" / NAME
    guide = (ROOT / "docs/tuning-quick-start.txt").read_text(encoding="utf-8")
    with ZipFile(target, "x", ZIP_DEFLATED, compresslevel=6) as archive:
        for file in sorted(dist.rglob("*")):
            # No video input. Omit the optional video decoder distributed by OpenCV.
            if file.is_file() and not file.name.startswith("opencv_videoio_ffmpeg"):
                archive.write(file, f"{NAME}/{file.relative_to(dist).as_posix()}")
        archive.writestr(
            f"{NAME}/使用说明.txt", guide.replace("\n", "\r\n").encode("utf-8-sig")
        )
        archive.writestr(f"{NAME}/合成样图调试包.zip", example_bundle())
        add_notices(archive)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path, help="New ZIP filename")
    args = parser.parse_args()
    if sys.platform != "win32" or platform.machine().lower() not in {"amd64", "x86_64"}:
        parser.error("Build on Windows x64")
    if args.target.exists() or args.target.suffix.lower() != ".zip":
        parser.error("Specify a new .zip file")
    with tempfile.TemporaryDirectory(prefix="station-tune-") as tmp:
        build(args.target, Path(tmp))

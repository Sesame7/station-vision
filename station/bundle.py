"""Portable sample sets. Only a tray recipe, images and their station verdicts."""

import csv
import io
import re
import zipfile

import yaml

from detect.recipe_manager import parse_recipe_yaml
from detect.tray_recipe import normalize_recipe

MIB = 1024 * 1024
MAX_IMAGE_BYTES = 48 * MIB
MAX_RECIPE_BYTES = 128 * 1024
MAX_BUNDLE_BYTES = 128 * MIB
MAX_SAMPLES = 6
MAX_INDEX_BYTES = 8 * MIB
IMAGE_NAME = re.compile(r"[0-9]{2}_[0-9]{5,18}\.(?:bmp|png|jpe?g|tiff?)")
COLUMNS = ("image", "id", "trigger_utc", "result", "result_code")
RESERVED = {"recipe.yaml", "records.csv"}


def parse_draft(data: bytes) -> dict:
    if len(data) > MAX_RECIPE_BYTES:
        raise ValueError("配方文件过大")
    return normalize_recipe(parse_recipe_yaml(data.decode("utf-8-sig")))


def pack_samples(samples) -> io.BytesIO:
    """Write a flat, ordinary ZIP. Nothing from the operating configuration is included."""
    if not 1 <= len(samples) <= MAX_SAMPLES:
        raise ValueError("请选择 1 到 6 张原图")
    params = samples[0].recipe
    recipe = yaml.safe_dump(params, sort_keys=False, allow_unicode=True).encode()
    parse_draft(recipe)
    buffer = io.BytesIO()
    index = io.StringIO(newline="")
    writer = csv.writer(index)
    writer.writerow(COLUMNS)
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("recipe.yaml", recipe)
        for i, sample in enumerate(samples, 1):
            if sample.recipe != params:
                raise ValueError("不能混用不同配方的样图")
            suffix, data = sample.read_image()
            name = f"{i:02d}_{sample.seq:05d}{suffix}"
            if not IMAGE_NAME.fullmatch(name) or not 0 < len(data) <= MAX_IMAGE_BYTES:
                raise ValueError("原图格式不支持或超过 48 MiB")
            if buffer.tell() + len(data) > MAX_BUNDLE_BYTES - MAX_RECIPE_BYTES:
                raise ValueError("调试包超过 128 MiB，请减少勾选的样图")
            archive.writestr(name, data)
            writer.writerow([name, sample.seq, sample.utc, sample.verdict, sample.code])
        archive.writestr("records.csv", index.getvalue().encode("utf-8-sig"))
    # Keep the stream for aiohttp's chunked writes, including large BMP sets.
    buffer.seek(0)
    return buffer


def _check_members(archive: zipfile.ZipFile) -> set[str]:
    items = archive.infolist()
    names = set(archive.namelist())
    if not 3 <= len(items) <= MAX_SAMPLES + 2 or len(names) != len(items):
        raise ValueError("调试包文件数量不符或含重名文件")
    if not RESERVED <= names or any(
        not IMAGE_NAME.fullmatch(n) for n in names - RESERVED
    ):
        raise ValueError("请选择工位导出的调试包，普通图片请用打开图片")
    if sum(item.file_size for item in items) > MAX_BUNDLE_BYTES:
        raise ValueError("调试包过大")
    for item in items:
        limit = MAX_RECIPE_BYTES if item.filename in RESERVED else MAX_IMAGE_BYTES
        if item.compress_type != zipfile.ZIP_STORED or item.flag_bits & 1:
            raise ValueError("请直接使用工位导出的原始 ZIP，无需重新压缩")
        if not 0 < item.file_size <= limit or item.file_size != item.compress_size:
            raise ValueError("调试包中的文件大小异常")
    return names - RESERVED


def unpack_samples(data: io.BytesIO) -> tuple[dict, list[tuple[dict, bytes]]]:
    """Read only whitelisted members in memory. Never extract an uploaded path."""
    try:
        with zipfile.ZipFile(data) as archive:
            names = _check_members(archive)
            recipe = parse_draft(archive.read("recipe.yaml"))
            rows = csv.DictReader(
                io.StringIO(archive.read("records.csv").decode("utf-8-sig"))
            )
            images = []
            if tuple(rows.fieldnames or ()) != COLUMNS:
                raise ValueError("调试包的判定表表头不匹配")
            for row in rows:
                name = row["image"]
                if name not in names or row["result"] not in {"OK", "NG"}:
                    raise ValueError("调试包的判定与原图不匹配")
                if not row["id"] or row["id"] != str(
                    int(name.split("_")[1].split(".")[0])
                ):
                    raise ValueError("调试包的触发编号与原图不匹配")
                names.remove(name)
                images.append((row, archive.read(name)))
            if names:
                raise ValueError("调试包有原图缺少判定记录")
            return recipe, images
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        NotImplementedError,
        csv.Error,
        EOFError,
    ) as exc:
        raise ValueError("调试包损坏或格式不符，请重新从工位导出") from exc


def legacy_verdicts(data: bytes) -> dict[str, str]:
    """Match older daily images by both UTC trigger time and sequence number."""
    if len(data) > MAX_INDEX_BYTES:
        raise ValueError("记录文件超过 8 MiB")
    rows = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
    if tuple(rows.fieldnames or ()) == COLUMNS:
        return {
            r["image"].split(".", 1)[0]: r["result"]
            for r in rows
            if IMAGE_NAME.fullmatch(r["image"] or "") and r["result"] in {"NG", "OK"}
        }
    if not {"id", "trigger_time", "result"} <= set(rows.fieldnames or ()):
        raise ValueError("记录文件缺少编号、时间或判定")
    found = {}
    for row in rows:
        time = row["trigger_time"] or ""
        seq = row["id"] or ""
        if not re.fullmatch(r"\d\d:\d\d:\d\d\.\d{3}Z", time) or not re.fullmatch(
            r"\d{1,18}", seq
        ):
            continue
        key = f"{time.replace(':', '-')}_{int(seq):05d}"
        result = row["result"]
        found[key] = (
            result
            if key not in found and result in {"OK", "NG", "TIMEOUT", "ERROR"}
            else None
        )
    return {name: verdict for name, verdict in found.items() if verdict}

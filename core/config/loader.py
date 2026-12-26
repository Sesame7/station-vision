"""YAML loader and section builders for runtime configuration."""

from __future__ import annotations

import glob
import importlib
import os
from dataclasses import fields, is_dataclass
from typing import Any

import yaml

from .schema import (
    CameraConfigBlock,
    CommConfigBlock,
    ConfigError,
    DetectConfigBlock,
    LoadedConfig,
    LoadedPaths,
    OutputConfigBlock,
    RuntimeConfig,
    TriggerConfigBlock,
)


def load_config(config_dir: str = "config") -> LoadedConfig:
    main_path = _find_main_config(config_dir)
    main_data = _read_yaml(main_path)
    imports = main_data.get("imports") or []
    _import_modules(imports, main_path)

    def section(name, cls):
        return _apply_settings(cls(), main_data.get(name), main_path, name)

    runtime = section("runtime", RuntimeConfig)
    camera = _build_camera_config(main_data.get("camera"), main_path)
    trigger = section("trigger", TriggerConfigBlock)
    comm = section("comm", CommConfigBlock)
    detect = section("detect", DetectConfigBlock)
    output = section("output", OutputConfigBlock)
    output.write_csv = bool(output.write_csv)

    if not detect.recipe_dir:
        raise ConfigError(f"detect.recipe_dir is required in {main_path}")
    if not detect.default_recipe:
        raise ConfigError(f"detect.default_recipe is required in {main_path}")
    recipe_dir = detect.recipe_dir
    if not os.path.isabs(recipe_dir):
        recipe_dir = os.path.join(config_dir, recipe_dir)
    if not os.path.isdir(recipe_dir):
        raise ConfigError(f"Detect recipe directory not found: {recipe_dir}")
    detect_path = os.path.join(recipe_dir, detect.default_recipe)
    if not os.path.isfile(detect_path):
        raise ConfigError(
            "detect.default_recipe not found under detect.recipe_dir: "
            f"{detect.default_recipe}"
        )
    if not _is_yaml_file(detect_path):
        raise ConfigError(f"detect.default_recipe must be .yaml/.yml: {detect_path}")
    recipe_files = _find_recipe_files(recipe_dir)
    if not recipe_files:
        raise ConfigError(
            f"No recipe .yaml/.yml found in detect.recipe_dir: {recipe_dir}"
        )
    return LoadedConfig(
        imports=imports,
        runtime=runtime,
        camera=camera,
        trigger=trigger,
        comm=comm,
        detect=detect,
        output=output,
        paths=LoadedPaths(
            main=main_path,
            detect=detect_path,
            recipe_dir=recipe_dir,
            default_recipe=detect.default_recipe,
            recipe_files=recipe_files,
        ),
    )


def _find_main_config(config_dir: str) -> str:
    patterns = [
        os.path.join(config_dir, "main_*.yaml"),
        os.path.join(config_dir, "main_*.yml"),
    ]
    candidates: list[str] = []
    for pattern in patterns:
        candidates.extend(glob.glob(pattern))
    if len(candidates) == 0:
        raise ConfigError(f"No main_*.yaml found under {config_dir}")
    if len(candidates) > 1:
        raise ConfigError(
            f"Expected exactly one main_*.yaml, found: {', '.join(candidates)}"
        )
    return candidates[0]


def _read_yaml(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"YAML root must be a mapping: {path}")
    return data


def _find_recipe_files(recipe_dir: str) -> list[str]:
    files = []
    for entry in sorted(os.listdir(recipe_dir)):
        path = os.path.join(recipe_dir, entry)
        if os.path.isfile(path) and _is_yaml_file(path):
            files.append(entry)
    return files


def _is_yaml_file(path: str) -> bool:
    lower = str(path).lower()
    return lower.endswith((".yaml", ".yml"))


def _apply_settings(obj, data: dict[str, Any] | None, main_path: str, section: str):
    """Use the schema's defaults and field names for nested YAML sections."""
    if data is None:
        return obj
    if not isinstance(data, dict):
        raise ConfigError(f"'{section}' must be a mapping in {main_path}")
    allowed = {field.name for field in fields(obj)}
    for name, value in data.items():
        if name not in allowed:
            raise ConfigError(f"Unknown field {section}.{name} in {main_path}")
        current = getattr(obj, name)
        if is_dataclass(current):
            _apply_settings(current, value, main_path, f"{section}.{name}")
        else:
            setattr(obj, name, value)
    return obj


def _build_camera_config(
    data: dict[str, Any] | None, main_path: str
) -> CameraConfigBlock:
    if data is None:
        return CameraConfigBlock()
    if not isinstance(data, dict):
        raise ConfigError(f"'camera' must be a mapping in {main_path}")

    cfg = CameraConfigBlock()
    if "type" in data:
        cfg.type = str(data.get("type") or cfg.type)
    selected_type = str(cfg.type or "").strip()
    for key, value in data.items():
        if key in {"type", "common"}:
            continue
        if isinstance(value, dict):
            continue
        raise ConfigError(
            f"camera.{key} must be nested under camera.common or camera.{selected_type} in {main_path}"
        )

    # The selected camera overrides common values, irrespective of YAML order.
    for name in ("common", selected_type):
        _apply_settings(cfg, data.get(name), main_path, f"camera.{name}")
    return cfg


def _import_modules(imports: Any, main_path: str):
    if imports is None:
        return
    if not isinstance(imports, list):
        raise ConfigError(f"'imports' must be a list in {main_path}")
    if not imports:
        return
    for path in imports:
        if not isinstance(path, str) or not path:
            raise ConfigError(f"Invalid import path {path!r} in {main_path}")
        importlib.import_module(path)


__all__ = ["load_config"]

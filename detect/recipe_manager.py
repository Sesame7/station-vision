from __future__ import annotations

import copy
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .base import create_detector

L = logging.getLogger("vision_runtime.recipe")


@dataclass(frozen=True, slots=True)
class _RecipeEntry:
    slot: int
    params: dict[str, Any] | None
    error: str = ""


class RecipeManager:
    """Load one fixed file-to-PLC mapping for the lifetime of the station."""

    def __init__(
        self,
        *,
        impl: str,
        recipe_dir: str,
        default_recipe: str,
        preview_enabled: bool,
        preview_max_edge: int,
        input_pixel_format: str,
    ):
        self.impl = impl
        self.preview_enabled = preview_enabled
        self.preview_max_edge = preview_max_edge
        self.input_pixel_format = input_pixel_format
        root = Path(recipe_dir).absolute()
        if not root.is_dir():
            raise ValueError(f"recipe_dir not found: {root}")

        # Sort by filename explicitly. Sorting Path objects on Windows folds case.
        self._names = sorted(
            path.name
            for path in root.iterdir()
            if path.name.lower().endswith((".yaml", ".yml")) and path.is_file()
        )
        if not self._names:
            raise ValueError(f"No recipe files found under: {root}")
        self._entries = {
            name: self._load(root / name, slot)
            for slot, name in enumerate(self._names, 1)
        }
        default = self._entries.get(default_recipe)
        if default is None:
            raise ValueError(
                f"default_recipe not found under recipe_dir: {default_recipe}"
            )
        if default.error:
            raise ValueError(
                f"default_recipe invalid: {default_recipe}; {default.error}"
            )
        self._active_recipe = default_recipe

    def _create(self, params: dict[str, Any]):
        return create_detector(
            self.impl,
            copy.deepcopy(params),
            generate_overlay=self.preview_enabled,
            input_pixel_format=self.input_pixel_format,
            preview_max_edge=self.preview_max_edge,
        )

    def _load(self, path: Path, slot: int) -> _RecipeEntry:
        try:
            params = parse_recipe_yaml(path.read_text(encoding="utf-8-sig"))
            self._create(params)  # Validate before the first trigger.
            return _RecipeEntry(slot, params)
        except (
            OSError,
            ValueError,
            TypeError,
            OverflowError,
            yaml.YAMLError,
            RecursionError,
        ) as exc:
            # An invalid recipe keeps its number, so later PLC slots cannot move.
            error = str(exc) or type(exc).__name__
            L.warning("Recipe invalid name=%s path=%s err=%s", path.name, path, error)
            return _RecipeEntry(slot, None, error)

    def _entry(self, name: str) -> _RecipeEntry:
        entry = self._entries.get(name)
        if entry is None:
            raise ValueError(f"recipe not found: {name}")
        return entry

    def _params(self, name: str) -> dict[str, Any]:
        params = self._entry(name).params
        if params is None:
            raise ValueError(f"recipe is invalid: {name}")
        return params

    def active_recipe(self) -> str:
        return self._active_recipe

    def set_active_recipe(self, recipe_name: str) -> None:
        self._params(recipe_name)
        self._active_recipe = recipe_name

    def list_slots(self) -> list[dict[str, Any]]:
        return [
            {
                "slot": entry.slot,
                "name": name,
                "valid": entry.params is not None,
                "error": entry.error,
            }
            for name, entry in self._entries.items()
        ]

    def recipe_count(self) -> int:
        return len(self._names)

    def recipe_name_at_slot(self, slot: int) -> str:
        try:
            idx = int(slot)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"recipe slot must be an integer: {slot!r}") from exc
        if not 1 <= idx <= len(self._names):
            raise ValueError(f"recipe slot out of range: {idx}")
        return self._names[idx - 1]

    def slot_of_recipe(self, recipe_name: str) -> int:
        return self._entry(recipe_name).slot

    def build_detector_for(self, recipe_name: str):
        return self._create(self._params(recipe_name))


class _RecipeLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep=deep)
        if len(mapping) != len(node.value):
            raise ValueError(
                f"Duplicate recipe key near line {node.start_mark.line + 1}"
            )
        return mapping


def parse_recipe_yaml(text: str) -> dict[str, Any]:
    """Read the same standalone YAML format from a station file or a draft."""
    data = yaml.load(text, Loader=_RecipeLoader)
    if not isinstance(data, dict):
        raise TypeError("recipe YAML root must be a mapping")
    return data


__all__ = ["RecipeManager", "parse_recipe_yaml"]

"""Configuration loading for branchsweep (.branchsweep.toml / pyproject.toml)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_PROTECTED_PATTERNS: tuple[str, ...] = (
    "main",
    "master",
    "develop",
    "dev",
    "staging",
    "production",
    "release/*",
)

DEFAULT_IGNORE_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "env",
        "__pycache__",
        ".tox",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "dist",
        "build",
        "target",
        ".idea",
        ".vscode",
    }
)


class ConfigError(ValueError):
    """Raised when a branchsweep configuration file is malformed."""


@dataclass(frozen=True, slots=True)
class BranchSweepConfig:
    """Resolved configuration for branchsweep."""

    base: str | None = None
    stale_days: int = 30
    protect: tuple[str, ...] = DEFAULT_PROTECTED_PATTERNS
    include_squash: bool = False
    include_gone: bool = False
    include_stale: bool = False
    workspace_depth: int = 3
    ignore_dirs: tuple[str, ...] = ()


def _parse_str_list(data: dict[str, Any], key: str, source: Path) -> tuple[str, ...] | None:
    if key not in data:
        return None
    val = data[key]
    if not isinstance(val, list) or not all(isinstance(item, str) for item in val):
        raise ConfigError(f"{source}: '{key}' must be a list of strings")
    return tuple(val)


def _parse_bool(data: dict[str, Any], key: str, default: bool, source: Path) -> bool:
    if key not in data:
        return default
    val = data[key]
    if not isinstance(val, bool):
        raise ConfigError(f"{source}: '{key}' must be a boolean")
    return val


def _parse_int(data: dict[str, Any], key: str, default: int, source: Path, minimum: int = 0) -> int:
    if key not in data:
        return default
    val = data[key]
    if isinstance(val, bool) or not isinstance(val, int) or val < minimum:
        raise ConfigError(f"{source}: '{key}' must be an integer >= {minimum}")
    return val


def _parse_optional_str(data: dict[str, Any], key: str, source: Path) -> str | None:
    if key not in data:
        return None
    val = data[key]
    if not isinstance(val, str) or not val.strip():
        raise ConfigError(f"{source}: '{key}' must be a non-empty string")
    return val.strip()


def _dedupe(items: tuple[str, ...]) -> tuple[str, ...]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return tuple(out)


def _load_raw_table(directory: Path) -> tuple[dict[str, Any], Path | None]:
    bs_toml = directory / ".branchsweep.toml"
    if bs_toml.is_file():
        try:
            raw = tomllib.loads(bs_toml.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"Invalid TOML in {bs_toml}: {exc}") from exc
        if isinstance(raw.get("branchsweep"), dict):
            return dict(raw["branchsweep"]), bs_toml
        return dict(raw), bs_toml

    pyproject = directory / "pyproject.toml"
    if pyproject.is_file():
        try:
            raw = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"Invalid TOML in {pyproject}: {exc}") from exc
        tool = raw.get("tool")
        if isinstance(tool, dict) and isinstance(tool.get("branchsweep"), dict):
            return dict(tool["branchsweep"]), pyproject

    return {}, None


def load_config(directory: Path) -> BranchSweepConfig:
    """Load branchsweep config from `.branchsweep.toml` or `pyproject.toml`."""
    data, source = _load_raw_table(directory)
    if source is None:
        return BranchSweepConfig()

    base = _parse_optional_str(data, "base", source)
    stale_days = _parse_int(data, "stale_days", 30, source, minimum=1)
    workspace_depth = _parse_int(data, "workspace_depth", 3, source, minimum=0)
    include_squash = _parse_bool(data, "include_squash", False, source)
    include_gone = _parse_bool(data, "include_gone", False, source)
    include_stale = _parse_bool(data, "include_stale", False, source)
    use_default_protect = _parse_bool(data, "default_protect", True, source)

    configured_protect = _parse_str_list(data, "protect", source) or ()
    if use_default_protect:
        protect = _dedupe(DEFAULT_PROTECTED_PATTERNS + configured_protect)
    else:
        protect = _dedupe(configured_protect)

    ignore_dirs = _parse_str_list(data, "ignore_dirs", source) or ()

    return BranchSweepConfig(
        base=base,
        stale_days=stale_days,
        protect=protect,
        include_squash=include_squash,
        include_gone=include_gone,
        include_stale=include_stale,
        workspace_depth=workspace_depth,
        ignore_dirs=ignore_dirs,
    )

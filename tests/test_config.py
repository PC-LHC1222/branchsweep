"""Tests for configuration loading (`branchsweep.config`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from branchsweep.config import DEFAULT_PROTECTED_PATTERNS, ConfigError, load_config


def test_load_default_config_when_no_files(tmp_path: Path) -> None:
    cfg = load_config(tmp_path)
    assert cfg.base is None
    assert cfg.stale_days == 30
    assert cfg.protect == DEFAULT_PROTECTED_PATTERNS
    assert cfg.include_squash is False
    assert cfg.include_gone is False
    assert cfg.include_stale is False
    assert cfg.workspace_depth == 3
    assert cfg.ignore_dirs == ()


def test_load_branchsweep_toml(tmp_path: Path) -> None:
    (tmp_path / ".branchsweep.toml").write_text(
        """
base = "develop"
stale_days = 45
protect = ["wip/*", "hotfix/*"]
include_squash = true
include_gone = true
workspace_depth = 2
ignore_dirs = ["vendor"]
""",
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg.base == "develop"
    assert cfg.stale_days == 45
    assert "main" in cfg.protect
    assert "wip/*" in cfg.protect
    assert "hotfix/*" in cfg.protect
    assert cfg.include_squash is True
    assert cfg.include_gone is True
    assert cfg.include_stale is False
    assert cfg.workspace_depth == 2
    assert cfg.ignore_dirs == ("vendor",)


def test_load_branchsweep_toml_replace_defaults(tmp_path: Path) -> None:
    (tmp_path / ".branchsweep.toml").write_text(
        """
[branchsweep]
default_protect = false
protect = ["custom/*"]
""",
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg.protect == ("custom/*",)


def test_load_pyproject_tool_branchsweep(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        """
[project]
name = "sample"

[tool.branchsweep]
stale_days = 14
protect = ["keep-*"]
""",
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg.stale_days == 14
    assert "keep-*" in cfg.protect
    assert "release/*" in cfg.protect


def test_branchsweep_toml_takes_precedence_over_pyproject(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        "[tool.branchsweep]\nstale_days = 99\n", encoding="utf-8"
    )
    (tmp_path / ".branchsweep.toml").write_text("stale_days = 7\n", encoding="utf-8")
    cfg = load_config(tmp_path)
    assert cfg.stale_days == 7


@pytest.mark.parametrize(
    "content",
    [
        "stale_days = 0\n",
        "stale_days = true\n",
        "protect = 'not-a-list'\n",
        "include_squash = 'yes'\n",
        "base = ''\n",
        "invalid toml = [\n",
    ],
)
def test_invalid_config_raises_config_error(tmp_path: Path, content: str) -> None:
    (tmp_path / ".branchsweep.toml").write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(tmp_path)

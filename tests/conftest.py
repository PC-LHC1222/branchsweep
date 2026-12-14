"""Shared real-Git test fixtures and helpers."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path


def git(
    args: Sequence[str],
    cwd: Path,
    *,
    env_extra: Mapping[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run a real git command inside a temporary test directory."""
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    env["GIT_TERMINAL_PROMPT"] = "0"
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    if check and proc.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed (rc={proc.returncode}): {proc.stderr.strip()}"
        )
    return proc


def init_repo(path: Path, *, default_branch: str = "main") -> Path:
    """Create a real Git repository with local user config and an initial commit."""
    path.mkdir(parents=True, exist_ok=True)
    git(["init", "-b", default_branch], cwd=path)
    git(["config", "user.name", "Test User"], cwd=path)
    git(["config", "user.email", "test@example.com"], cwd=path)
    commit_file(path, "README.md", "# Test Repo\n", "initial commit")
    return path


def commit_file(
    repo: Path,
    rel_path: str,
    content: str,
    message: str,
    *,
    commit_date: str | None = None,
) -> str:
    """Write a file, stage it, commit it, and return the short SHA."""
    target = repo / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    git(["add", rel_path], cwd=repo)
    env_extra: dict[str, str] = {}
    if commit_date is not None:
        env_extra["GIT_AUTHOR_DATE"] = commit_date
        env_extra["GIT_COMMITTER_DATE"] = commit_date
    git(["commit", "-m", message], cwd=repo, env_extra=env_extra or None)
    return git(["rev-parse", "--short", "HEAD"], cwd=repo).stdout.strip()


def init_bare_remote(path: Path) -> Path:
    """Create a bare Git remote repository."""
    path.mkdir(parents=True, exist_ok=True)
    git(["init", "--bare"], cwd=path)
    return path

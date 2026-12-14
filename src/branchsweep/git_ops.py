"""Typed Git plumbing wrapper using subprocess without shell=True."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from branchsweep.models import WorktreeHealth, WorktreeInfo

_FIELD_SEP = "\x1f"
_AHEAD_RE = re.compile(r"ahead\s+(\d+)")
_BEHIND_RE = re.compile(r"behind\s+(\d+)")


class GitError(RuntimeError):
    """Raised when a Git command fails or Git is unavailable."""

    def __init__(self, command: Sequence[str], returncode: int, stderr: str) -> None:
        self.command = tuple(command)
        self.returncode = returncode
        self.stderr = stderr.strip()
        cmd_str = " ".join(self.command)
        detail = self.stderr or f"exit status {returncode}"
        super().__init__(f"git command failed ({cmd_str}): {detail}")


@dataclass(frozen=True, slots=True)
class RawBranch:
    """Raw branch record parsed from `git for-each-ref`."""

    name: str
    commit_sha: str
    commit_date: datetime
    author: str
    upstream: str | None
    upstream_gone: bool
    upstream_ahead: int
    upstream_behind: int
    is_head: bool
    subject: str


def run_git(
    args: Sequence[str],
    cwd: Path,
    *,
    check: bool = True,
    extra_env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Execute a Git command cleanly across Windows, macOS, and Linux."""
    cmd = ["git", *args]
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    env["GIT_TERMINAL_PROMPT"] = "0"
    if extra_env:
        env.update(extra_env)

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            check=False,
        )
    except FileNotFoundError as exc:
        raise GitError(cmd, 127, "git executable not found in PATH") from exc
    except OSError as exc:
        raise GitError(cmd, 1, str(exc)) from exc

    if check and proc.returncode != 0:
        raise GitError(cmd, proc.returncode, proc.stderr)
    return proc


def get_repo_root(path: Path) -> Path:
    """Resolve the top-level Git repository directory containing `path`."""
    target = path.resolve()
    if not target.exists():
        raise GitError(["rev-parse", "--show-toplevel"], 1, f"path does not exist: {target}")
    cwd = target if target.is_dir() else target.parent
    proc = run_git(["rev-parse", "--show-toplevel"], cwd=cwd)
    return Path(proc.stdout.strip()).resolve()


def get_current_branch(repo_root: Path) -> str | None:
    """Return the currently checked-out branch name, or None if HEAD is detached."""
    proc = run_git(["symbolic-ref", "--short", "-q", "HEAD"], cwd=repo_root, check=False)
    if proc.returncode != 0:
        return None
    name = proc.stdout.strip()
    return name or None


def ref_exists(repo_root: Path, ref: str) -> bool:
    """Check whether a Git revision/reference resolves to a commit."""
    proc = run_git(
        ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], cwd=repo_root, check=False
    )
    return proc.returncode == 0


def local_branch_exists(repo_root: Path, branch: str) -> bool:
    """Check whether a local branch `refs/heads/<branch>` exists."""
    proc = run_git(
        ["show-ref", "--verify", "--quiet", f"refs/heads/{branch}"],
        cwd=repo_root,
        check=False,
    )
    return proc.returncode == 0


def detect_base_branch(repo_root: Path, override: str | None = None) -> str:
    """Auto-detect the repository's base branch, respecting an explicit override."""
    if override is not None:
        if not ref_exists(repo_root, override):
            raise GitError(
                ["rev-parse", "--verify", override],
                1,
                f"base branch or ref '{override}' does not exist",
            )
        return override

    # 1. Check origin/HEAD symbolic ref
    sym = run_git(
        ["symbolic-ref", "--short", "-q", "refs/remotes/origin/HEAD"], cwd=repo_root, check=False
    )
    if sym.returncode == 0:
        remote_ref = sym.stdout.strip()
        short_name = remote_ref.removeprefix("origin/")
        if short_name and local_branch_exists(repo_root, short_name):
            return short_name
        if remote_ref and ref_exists(repo_root, remote_ref):
            return remote_ref

    # 2. Common default branch names
    for candidate in ("main", "master"):
        if local_branch_exists(repo_root, candidate):
            return candidate

    # 3. Fallback to current branch
    current = get_current_branch(repo_root)
    if current and ref_exists(repo_root, current):
        return current

    # 4. Fallback to first available local branch
    branches = run_git(["for-each-ref", "--format=%(refname:short)", "refs/heads"], cwd=repo_root)
    for line in branches.stdout.splitlines():
        name = line.strip()
        if name:
            return name

    raise GitError(
        ["for-each-ref", "refs/heads"],
        1,
        "could not determine base branch (repository has no commits or branches)",
    )


def fetch_prune(repo_root: Path) -> None:
    """Run `git fetch --prune` to synchronize remote tracking refs."""
    run_git(["fetch", "--prune"], cwd=repo_root)


def get_merged_branches(repo_root: Path, base: str) -> set[str]:
    """Return local branch names whose tip is reachable from `base`."""
    proc = run_git(
        ["for-each-ref", f"--merged={base}", "--format=%(refname:short)", "refs/heads"],
        cwd=repo_root,
    )
    return {line.strip() for line in proc.stdout.splitlines() if line.strip()}


def is_squash_merged(repo_root: Path, base: str, branch: str) -> bool:
    """Detect whether `branch` was squash-and-merged into `base` using Git plumbing.

    Uses:
      1. `git merge-base <base> <branch>` to locate the fork point.
      2. `git commit-tree <branch>^{tree} -p <merge-base> -m _` to synthesize a
         dangling squashed commit representing the branch's cumulative diff.
      3. `git cherry <base> <dangling>` to check if the equivalent patch is
         already present in `<base>` (indicated by a `- <sha>` line).
    """
    mb_proc = run_git(["merge-base", base, branch], cwd=repo_root, check=False)
    if mb_proc.returncode != 0:
        return False
    merge_base = mb_proc.stdout.strip()
    if not merge_base:
        return False

    branch_sha = run_git(["rev-parse", f"refs/heads/{branch}"], cwd=repo_root).stdout.strip()
    if branch_sha == merge_base:
        return False

    branch_tree = run_git(
        ["rev-parse", f"refs/heads/{branch}^{{tree}}"], cwd=repo_root
    ).stdout.strip()
    mb_tree = run_git(["rev-parse", f"{merge_base}^{{tree}}"], cwd=repo_root).stdout.strip()
    if branch_tree == mb_tree:
        return False

    dangling_env = {
        "GIT_AUTHOR_NAME": "branchsweep",
        "GIT_AUTHOR_EMAIL": "branchsweep@local",
        "GIT_COMMITTER_NAME": "branchsweep",
        "GIT_COMMITTER_EMAIL": "branchsweep@local",
    }
    commit_proc = run_git(
        ["commit-tree", branch_tree, "-p", merge_base, "-m", "_"],
        cwd=repo_root,
        extra_env=dangling_env,
        check=False,
    )
    if commit_proc.returncode != 0:
        return False
    dangling_sha = commit_proc.stdout.strip()
    if not dangling_sha:
        return False

    cherry_proc = run_git(["cherry", base, dangling_sha], cwd=repo_root, check=False)
    if cherry_proc.returncode != 0:
        return False

    return any(line.startswith("- ") for line in cherry_proc.stdout.splitlines())


def get_ahead_behind(repo_root: Path, base: str, ref: str) -> tuple[int, int]:
    """Return `(ahead, behind)` commit counts of `ref` relative to `base`."""
    proc = run_git(
        ["rev-list", "--left-right", "--count", f"{base}...{ref}"], cwd=repo_root, check=False
    )
    if proc.returncode != 0:
        return (0, 0)
    parts = proc.stdout.strip().split()
    if len(parts) != 2:
        return (0, 0)
    try:
        behind = int(parts[0])
        ahead = int(parts[1])
    except ValueError:
        return (0, 0)
    return (ahead, behind)


def get_upstream_ahead_behind(repo_root: Path) -> tuple[int, int]:
    """Return `(ahead, behind)` of HEAD relative to its configured upstream `@{u}`."""
    return get_ahead_behind(repo_root, "@{u}", "HEAD")


def _parse_track_info(track: str) -> tuple[bool, int, int]:
    gone = "gone" in track
    ahead_match = _AHEAD_RE.search(track)
    behind_match = _BEHIND_RE.search(track)
    ahead = int(ahead_match.group(1)) if ahead_match else 0
    behind = int(behind_match.group(1)) if behind_match else 0
    return gone, ahead, behind


def list_local_branches(repo_root: Path) -> list[RawBranch]:
    """List all local branches under `refs/heads` with commit and tracking metadata."""
    fmt = "%1f".join(
        [
            "%(refname:short)",
            "%(objectname:short)",
            "%(committerdate:unix)",
            "%(authorname)",
            "%(upstream:short)",
            "%(upstream:track)",
            "%(HEAD)",
            "%(contents:subject)",
        ]
    )
    proc = run_git(
        ["for-each-ref", "--sort=-committerdate", f"--format={fmt}", "refs/heads"],
        cwd=repo_root,
    )

    branches: list[RawBranch] = []
    for line in proc.stdout.splitlines():
        if not line:
            continue
        parts = line.split(_FIELD_SEP, 7)
        if len(parts) < 8:
            continue
        name, sha, ts_str, author, upstream, track, head_marker, subject = parts
        try:
            commit_date = datetime.fromtimestamp(int(ts_str), tz=UTC)
        except ValueError:
            commit_date = datetime.now(tz=UTC)
        gone, up_ahead, up_behind = _parse_track_info(track)
        branches.append(
            RawBranch(
                name=name,
                commit_sha=sha,
                commit_date=commit_date,
                author=author,
                upstream=upstream or None,
                upstream_gone=gone,
                upstream_ahead=up_ahead,
                upstream_behind=up_behind,
                is_head=(head_marker == "*"),
                subject=subject,
            )
        )
    return branches


def delete_branch(repo_root: Path, branch: str, *, force: bool = False) -> None:
    """Delete a local Git branch using `-d` (safe) or `-D` (force)."""
    flag = "-D" if force else "-d"
    run_git(["branch", flag, "--", branch], cwd=repo_root)


def get_working_tree_counts(repo_root: Path) -> tuple[int, int]:
    """Return `(dirty_count, untracked_count)` for the working tree."""
    proc = run_git(["status", "--porcelain"], cwd=repo_root, check=False)
    if proc.returncode != 0:
        return (0, 0)
    dirty = 0
    untracked = 0
    for line in proc.stdout.splitlines():
        if not line:
            continue
        if line.startswith("??"):
            untracked += 1
        else:
            dirty += 1
    return (dirty, untracked)


def get_stash_count(repo_root: Path) -> int:
    """Return the number of entries in `git stash list`."""
    proc = run_git(["stash", "list"], cwd=repo_root, check=False)
    if proc.returncode != 0:
        return 0
    return sum(1 for line in proc.stdout.splitlines() if line.strip())


def _build_worktree_info(block: dict[str, str | bool | None]) -> WorktreeInfo:
    wt_path = str(block.get("worktree") or "")
    head_sha = str(block.get("HEAD") or "")[:12]
    branch_ref = block.get("branch")
    branch: str | None = None
    if isinstance(branch_ref, str) and branch_ref:
        branch = branch_ref.removeprefix("refs/heads/")
    is_bare = bool(block.get("bare", False))
    is_detached = bool(block.get("detached", False))
    is_locked = bool(block.get("locked", False))
    lock_reason = block.get("lock_reason")
    lock_reason_str = str(lock_reason) if isinstance(lock_reason, str) and lock_reason else None
    is_prunable = bool(block.get("prunable", False))
    prunable_reason = block.get("prunable_reason")
    prunable_reason_str = (
        str(prunable_reason) if isinstance(prunable_reason, str) and prunable_reason else None
    )

    path_obj = Path(wt_path)
    exists = path_obj.exists()
    dirty_count = 0
    if exists and not is_bare and not is_prunable:
        dirty, untracked = get_working_tree_counts(path_obj)
        dirty_count = dirty + untracked

    if is_prunable or not exists:
        health = WorktreeHealth.MISSING
    elif dirty_count > 0:
        health = WorktreeHealth.DIRTY
    elif is_detached:
        health = WorktreeHealth.DETACHED
    else:
        health = WorktreeHealth.OK

    return WorktreeInfo(
        path=wt_path,
        head_sha=head_sha,
        branch=branch,
        is_bare=is_bare,
        is_detached=is_detached,
        is_locked=is_locked,
        lock_reason=lock_reason_str,
        is_prunable=is_prunable,
        prunable_reason=prunable_reason_str,
        exists=exists,
        dirty_count=dirty_count,
        health=health,
    )


def list_worktrees(repo_root: Path) -> list[WorktreeInfo]:
    """List and inspect all worktrees via `git worktree list --porcelain`."""
    proc = run_git(["worktree", "list", "--porcelain"], cwd=repo_root)
    worktrees: list[WorktreeInfo] = []
    current: dict[str, str | bool | None] = {}

    for line in proc.stdout.splitlines():
        if not line.strip():
            if current:
                worktrees.append(_build_worktree_info(current))
                current = {}
            continue

        if line.startswith("worktree "):
            current["worktree"] = line[len("worktree ") :].strip()
        elif line.startswith("HEAD "):
            current["HEAD"] = line[len("HEAD ") :].strip()
        elif line.startswith("branch "):
            current["branch"] = line[len("branch ") :].strip()
        elif line == "bare":
            current["bare"] = True
        elif line == "detached":
            current["detached"] = True
        elif line == "locked":
            current["locked"] = True
        elif line.startswith("locked "):
            current["locked"] = True
            current["lock_reason"] = line[len("locked ") :].strip()
        elif line == "prunable":
            current["prunable"] = True
        elif line.startswith("prunable "):
            current["prunable"] = True
            current["prunable_reason"] = line[len("prunable ") :].strip()

    if current:
        worktrees.append(_build_worktree_info(current))

    return worktrees


def prune_worktrees(repo_root: Path, *, dry_run: bool = True) -> str:
    """Run `git worktree prune` (with `--dry-run` unless `dry_run=False`)."""
    args = ["worktree", "prune", "--verbose"]
    if dry_run:
        args.append("--dry-run")
    proc = run_git(args, cwd=repo_root)
    return proc.stdout + proc.stderr

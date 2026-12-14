"""Data models for branchsweep."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any


class BranchStatus(StrEnum):
    """Classification of a local Git branch."""

    PROTECTED = "protected"
    MERGED = "merged"
    SQUASH_MERGED = "squash-merged"
    GONE = "gone"
    STALE = "stale"
    ACTIVE = "active"


CLEANABLE_STATUSES: frozenset[BranchStatus] = frozenset(
    {
        BranchStatus.MERGED,
        BranchStatus.SQUASH_MERGED,
        BranchStatus.GONE,
        BranchStatus.STALE,
    }
)


class WorktreeHealth(StrEnum):
    """Health classification of a Git worktree."""

    OK = "ok"
    DIRTY = "dirty"
    MISSING = "missing"
    DETACHED = "detached"


@dataclass(frozen=True, slots=True)
class BranchInfo:
    """Detailed audit metadata for a single local branch."""

    name: str
    commit_sha: str
    commit_date: datetime
    author: str
    subject: str
    upstream: str | None
    upstream_gone: bool
    ahead: int
    behind: int
    is_head: bool
    worktree_path: str | None
    is_merged: bool
    is_squash_merged: bool
    status: BranchStatus
    age_days: int
    protected_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize branch info to a JSON-compatible dictionary."""
        return {
            "name": self.name,
            "commit_sha": self.commit_sha,
            "commit_date": self.commit_date.isoformat(),
            "author": self.author,
            "subject": self.subject,
            "upstream": self.upstream,
            "upstream_gone": self.upstream_gone,
            "ahead": self.ahead,
            "behind": self.behind,
            "is_head": self.is_head,
            "worktree_path": self.worktree_path,
            "is_merged": self.is_merged,
            "is_squash_merged": self.is_squash_merged,
            "status": str(self.status),
            "age_days": self.age_days,
            "protected_reason": self.protected_reason,
        }


@dataclass(frozen=True, slots=True)
class AuditReport:
    """Complete branch audit report for a repository."""

    repo_root: str
    base_branch: str
    current_branch: str | None
    stale_days: int
    branches: tuple[BranchInfo, ...]

    @property
    def cleanable_branches(self) -> tuple[BranchInfo, ...]:
        """Return branches classified as cleanable (merged, squash-merged, gone, or stale)."""
        return tuple(b for b in self.branches if b.status in CLEANABLE_STATUSES)

    @property
    def counts_by_status(self) -> dict[BranchStatus, int]:
        """Return counts keyed by BranchStatus."""
        counts: dict[BranchStatus, int] = dict.fromkeys(BranchStatus, 0)
        for branch in self.branches:
            counts[branch.status] += 1
        return counts

    def to_dict(self) -> dict[str, Any]:
        """Serialize audit report to a JSON-compatible dictionary."""
        return {
            "repo_root": self.repo_root,
            "base_branch": self.base_branch,
            "current_branch": self.current_branch,
            "stale_days": self.stale_days,
            "total_branches": len(self.branches),
            "cleanable_count": len(self.cleanable_branches),
            "counts": {str(k): v for k, v in self.counts_by_status.items()},
            "branches": [b.to_dict() for b in self.branches],
        }


@dataclass(frozen=True, slots=True)
class CleanAction:
    """Planned or executed deletion action for a single branch."""

    branch: str
    status: BranchStatus
    reason: str
    force_delete: bool
    deleted: bool
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize action to a JSON-compatible dictionary."""
        return {
            "branch": self.branch,
            "status": str(self.status),
            "reason": self.reason,
            "force_delete": self.force_delete,
            "deleted": self.deleted,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class CleanResult:
    """Result of a branch clean operation (dry-run or applied)."""

    repo_root: str
    base_branch: str
    dry_run: bool
    fetched_pruned: bool
    actions: tuple[CleanAction, ...]

    @property
    def deleted_count(self) -> int:
        """Number of branches actually deleted."""
        return sum(1 for a in self.actions if a.deleted)

    @property
    def failed_count(self) -> int:
        """Number of branches that failed to delete."""
        return sum(1 for a in self.actions if a.error is not None)

    def to_dict(self) -> dict[str, Any]:
        """Serialize clean result to a JSON-compatible dictionary."""
        return {
            "repo_root": self.repo_root,
            "base_branch": self.base_branch,
            "dry_run": self.dry_run,
            "fetched_pruned": self.fetched_pruned,
            "planned_count": len(self.actions),
            "deleted_count": self.deleted_count,
            "failed_count": self.failed_count,
            "actions": [a.to_dict() for a in self.actions],
        }


@dataclass(frozen=True, slots=True)
class WorktreeInfo:
    """Metadata and health status for a single Git worktree."""

    path: str
    head_sha: str
    branch: str | None
    is_bare: bool
    is_detached: bool
    is_locked: bool
    lock_reason: str | None
    is_prunable: bool
    prunable_reason: str | None
    exists: bool
    dirty_count: int
    health: WorktreeHealth

    def to_dict(self) -> dict[str, Any]:
        """Serialize worktree info to a JSON-compatible dictionary."""
        return {
            "path": self.path,
            "head_sha": self.head_sha,
            "branch": self.branch,
            "is_bare": self.is_bare,
            "is_detached": self.is_detached,
            "is_locked": self.is_locked,
            "lock_reason": self.lock_reason,
            "is_prunable": self.is_prunable,
            "prunable_reason": self.prunable_reason,
            "exists": self.exists,
            "dirty_count": self.dirty_count,
            "health": str(self.health),
        }


@dataclass(frozen=True, slots=True)
class WorktreeReport:
    """Health report for all worktrees belonging to a repository."""

    repo_root: str
    worktrees: tuple[WorktreeInfo, ...]
    prune_requested: bool
    dry_run: bool
    pruned_paths: tuple[str, ...] = ()

    @property
    def prunable_count(self) -> int:
        """Number of missing/prunable worktrees."""
        return sum(1 for wt in self.worktrees if wt.health is WorktreeHealth.MISSING)

    def to_dict(self) -> dict[str, Any]:
        """Serialize worktree report to a JSON-compatible dictionary."""
        return {
            "repo_root": self.repo_root,
            "total_worktrees": len(self.worktrees),
            "prunable_count": self.prunable_count,
            "prune_requested": self.prune_requested,
            "dry_run": self.dry_run,
            "pruned_paths": list(self.pruned_paths),
            "worktrees": [wt.to_dict() for wt in self.worktrees],
        }


@dataclass(frozen=True, slots=True)
class RepoSummary:
    """Health summary for a single Git repository inside a workspace."""

    path: str
    name: str
    branch: str | None
    detached: bool
    dirty_count: int
    untracked_count: int
    ahead: int
    behind: int
    stash_count: int
    total_branches: int
    cleanable_branches: int
    error: str | None = None

    @property
    def is_dirty(self) -> bool:
        """Whether the repository has modified or untracked files."""
        return self.dirty_count > 0 or self.untracked_count > 0

    def to_dict(self) -> dict[str, Any]:
        """Serialize repo summary to a JSON-compatible dictionary."""
        return {
            "path": self.path,
            "name": self.name,
            "branch": self.branch,
            "detached": self.detached,
            "dirty_count": self.dirty_count,
            "untracked_count": self.untracked_count,
            "is_dirty": self.is_dirty,
            "ahead": self.ahead,
            "behind": self.behind,
            "stash_count": self.stash_count,
            "total_branches": self.total_branches,
            "cleanable_branches": self.cleanable_branches,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class WorkspaceReport:
    """Multi-repository workspace health dashboard."""

    root: str
    depth: int
    dirty_only: bool
    repos: tuple[RepoSummary, ...]

    @property
    def dirty_repos_count(self) -> int:
        """Number of repositories with uncommitted changes."""
        return sum(1 for r in self.repos if r.is_dirty)

    @property
    def total_cleanable_branches(self) -> int:
        """Total cleanable branches across all scanned repositories."""
        return sum(r.cleanable_branches for r in self.repos)

    def to_dict(self) -> dict[str, Any]:
        """Serialize workspace report to a JSON-compatible dictionary."""
        return {
            "root": self.root,
            "depth": self.depth,
            "dirty_only": self.dirty_only,
            "total_repos": len(self.repos),
            "dirty_repos": self.dirty_repos_count,
            "total_cleanable_branches": self.total_cleanable_branches,
            "repos": [r.to_dict() for r in self.repos],
        }

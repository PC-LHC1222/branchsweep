"""Core branch hygiene engine, protection rules, worktree and workspace scanners."""

from __future__ import annotations

import fnmatch
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from branchsweep import git_ops
from branchsweep.config import DEFAULT_IGNORE_DIRS, load_config
from branchsweep.models import (
    AuditReport,
    BranchInfo,
    BranchStatus,
    CleanAction,
    CleanResult,
    RepoSummary,
    WorkspaceReport,
    WorktreeHealth,
    WorktreeReport,
)

_STATUS_SORT_ORDER: dict[BranchStatus, int] = {
    BranchStatus.MERGED: 0,
    BranchStatus.SQUASH_MERGED: 1,
    BranchStatus.GONE: 2,
    BranchStatus.STALE: 3,
    BranchStatus.ACTIVE: 4,
    BranchStatus.PROTECTED: 5,
}


def _dedupe_patterns(patterns: Sequence[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for pat in patterns:
        if pat and pat not in seen:
            seen.add(pat)
            result.append(pat)
    return tuple(result)


def get_protection_reason(
    branch: str,
    *,
    base: str,
    current_branch: str | None,
    active_worktree_branches: set[str],
    prunable_worktree_branches: set[str],
    patterns: Sequence[str],
) -> str | None:
    """Return a human-readable protection reason if `branch` is protected, else None."""
    base_short = base.removeprefix("origin/")
    if branch in (base, base_short):
        return "base branch"
    if current_branch is not None and branch == current_branch:
        return "checked out (HEAD)"
    if branch in active_worktree_branches:
        return "checked out in worktree"
    if branch in prunable_worktree_branches:
        return "linked to prunable worktree"
    for pattern in patterns:
        if fnmatch.fnmatchcase(branch, pattern):
            return f"matches '{pattern}'"
    return None


def audit_repository(
    path: Path,
    *,
    base: str | None = None,
    stale_days: int | None = None,
    extra_protect: Sequence[str] = (),
    now: datetime | None = None,
) -> AuditReport:
    """Audit all local branches in a Git repository and classify each branch."""
    repo_root = git_ops.get_repo_root(path)
    cfg = load_config(repo_root)

    resolved_base = git_ops.detect_base_branch(repo_root, override=base or cfg.base)
    resolved_stale_days = stale_days if stale_days is not None else cfg.stale_days
    patterns = _dedupe_patterns((*cfg.protect, *extra_protect))
    reference_now = now or datetime.now(tz=UTC)

    current_branch = git_ops.get_current_branch(repo_root)
    worktrees = git_ops.list_worktrees(repo_root)

    active_wt_branches: set[str] = set()
    prunable_wt_branches: set[str] = set()
    branch_to_wt_path: dict[str, str] = {}
    for wt in worktrees:
        if wt.branch is None:
            continue
        branch_to_wt_path[wt.branch] = wt.path
        if wt.health is WorktreeHealth.MISSING:
            prunable_wt_branches.add(wt.branch)
        elif wt.branch != current_branch:
            active_wt_branches.add(wt.branch)

    merged_branches = git_ops.get_merged_branches(repo_root, resolved_base)
    raw_branches = git_ops.list_local_branches(repo_root)

    audited: list[BranchInfo] = []
    for raw in raw_branches:
        age_seconds = (reference_now - raw.commit_date).total_seconds()
        age_days = max(0, int(age_seconds // 86400))

        if raw.name == resolved_base:
            ahead, behind = (0, 0)
        else:
            ahead, behind = git_ops.get_ahead_behind(repo_root, resolved_base, raw.name)

        protected_reason = get_protection_reason(
            raw.name,
            base=resolved_base,
            current_branch=current_branch,
            active_worktree_branches=active_wt_branches,
            prunable_worktree_branches=prunable_wt_branches,
            patterns=patterns,
        )

        is_merged = raw.name in merged_branches
        is_squash = False
        if protected_reason is None and not is_merged:
            is_squash = git_ops.is_squash_merged(repo_root, resolved_base, raw.name)

        if protected_reason is not None:
            status = BranchStatus.PROTECTED
        elif is_merged:
            status = BranchStatus.MERGED
        elif is_squash:
            status = BranchStatus.SQUASH_MERGED
        elif raw.upstream_gone:
            status = BranchStatus.GONE
        elif age_days >= resolved_stale_days:
            status = BranchStatus.STALE
        else:
            status = BranchStatus.ACTIVE

        audited.append(
            BranchInfo(
                name=raw.name,
                commit_sha=raw.commit_sha,
                commit_date=raw.commit_date,
                author=raw.author,
                subject=raw.subject,
                upstream=raw.upstream,
                upstream_gone=raw.upstream_gone,
                ahead=ahead,
                behind=behind,
                is_head=raw.is_head,
                worktree_path=branch_to_wt_path.get(raw.name),
                is_merged=is_merged,
                is_squash_merged=is_squash,
                status=status,
                age_days=age_days,
                protected_reason=protected_reason,
            )
        )

    audited.sort(key=lambda b: (_STATUS_SORT_ORDER[b.status], -b.age_days, b.name))

    return AuditReport(
        repo_root=str(repo_root),
        base_branch=resolved_base,
        current_branch=current_branch,
        stale_days=resolved_stale_days,
        branches=tuple(audited),
    )


def clean_repository(
    path: Path,
    *,
    base: str | None = None,
    stale_days: int | None = None,
    extra_protect: Sequence[str] = (),
    include_squash: bool = False,
    include_gone: bool = False,
    include_stale: bool = False,
    fetch_prune: bool = False,
    apply: bool = False,
    now: datetime | None = None,
) -> CleanResult:
    """Safely clean merged/squash-merged/gone/stale local branches (dry-run by default)."""
    repo_root = git_ops.get_repo_root(path)
    cfg = load_config(repo_root)

    fetched_pruned = False
    if fetch_prune:
        git_ops.fetch_prune(repo_root)
        fetched_pruned = True

    use_squash = include_squash or cfg.include_squash
    use_gone = include_gone or cfg.include_gone
    use_stale = include_stale or cfg.include_stale

    report = audit_repository(
        repo_root,
        base=base,
        stale_days=stale_days,
        extra_protect=extra_protect,
        now=now,
    )

    actions: list[CleanAction] = []
    for branch in report.branches:
        force_delete = False
        reason: str | None = None

        if branch.status is BranchStatus.MERGED:
            reason = f"merged into {report.base_branch}"
            force_delete = False
        elif branch.status is BranchStatus.SQUASH_MERGED and use_squash:
            reason = f"squash-merged into {report.base_branch}"
            force_delete = True
        elif branch.status is BranchStatus.GONE and use_gone:
            reason = "upstream branch is gone"
            force_delete = True
        elif branch.status is BranchStatus.STALE and use_stale:
            reason = f"stale ({branch.age_days}d >= {report.stale_days}d)"
            force_delete = True

        if reason is None:
            continue

        if not apply:
            actions.append(
                CleanAction(
                    branch=branch.name,
                    status=branch.status,
                    reason=reason,
                    force_delete=force_delete,
                    deleted=False,
                )
            )
            continue

        try:
            git_ops.delete_branch(repo_root, branch.name, force=force_delete)
        except git_ops.GitError as exc:
            actions.append(
                CleanAction(
                    branch=branch.name,
                    status=branch.status,
                    reason=reason,
                    force_delete=force_delete,
                    deleted=False,
                    error=str(exc),
                )
            )
        else:
            actions.append(
                CleanAction(
                    branch=branch.name,
                    status=branch.status,
                    reason=reason,
                    force_delete=force_delete,
                    deleted=True,
                )
            )

    return CleanResult(
        repo_root=report.repo_root,
        base_branch=report.base_branch,
        dry_run=not apply,
        fetched_pruned=fetched_pruned,
        actions=tuple(actions),
    )


def inspect_worktrees(
    path: Path,
    *,
    prune: bool = False,
    apply: bool = False,
) -> WorktreeReport:
    """Inspect all worktrees in a repository and optionally prune missing ones."""
    repo_root = git_ops.get_repo_root(path)
    worktrees = tuple(git_ops.list_worktrees(repo_root))
    prunable_paths = tuple(wt.path for wt in worktrees if wt.health is WorktreeHealth.MISSING)

    if prune and apply and prunable_paths:
        git_ops.prune_worktrees(repo_root, dry_run=False)
        return WorktreeReport(
            repo_root=str(repo_root),
            worktrees=worktrees,
            prune_requested=True,
            dry_run=False,
            pruned_paths=prunable_paths,
        )

    return WorktreeReport(
        repo_root=str(repo_root),
        worktrees=worktrees,
        prune_requested=prune,
        dry_run=not apply,
        pruned_paths=prunable_paths if prune else (),
    )


def discover_git_repos(
    root: Path,
    *,
    max_depth: int = 3,
    ignore_dirs: Sequence[str] = (),
) -> list[Path]:
    """Discover Git repositories under `root` up to `max_depth` directory levels."""
    resolved_root = root.resolve()
    if not resolved_root.exists() or not resolved_root.is_dir():
        raise git_ops.GitError(
            ["workspace", str(root)],
            1,
            f"workspace root does not exist or is not a directory: {resolved_root}",
        )

    skip = DEFAULT_IGNORE_DIRS | frozenset(ignore_dirs)
    found: list[Path] = []
    stack: list[tuple[Path, int]] = [(resolved_root, 0)]

    while stack:
        current, depth = stack.pop()
        if (current / ".git").exists():
            found.append(current)
            continue

        if depth >= max_depth:
            continue

        try:
            entries = sorted(current.iterdir(), key=lambda p: p.name.lower(), reverse=True)
        except OSError:
            continue

        for entry in entries:
            if not entry.is_dir() or entry.is_symlink():
                continue
            name = entry.name
            if name in skip or name.startswith("."):
                continue
            stack.append((entry, depth + 1))

    found.sort(key=lambda p: str(p).lower())
    return found


def _summarize_repo(
    repo_path: Path,
    *,
    stale_days: int | None,
    extra_protect: Sequence[str],
    now: datetime | None,
) -> RepoSummary:
    try:
        branch = git_ops.get_current_branch(repo_path)
        detached = branch is None
        dirty_count, untracked_count = git_ops.get_working_tree_counts(repo_path)
        ahead, behind = git_ops.get_upstream_ahead_behind(repo_path)
        stash_count = git_ops.get_stash_count(repo_path)
        audit = audit_repository(
            repo_path,
            stale_days=stale_days,
            extra_protect=extra_protect,
            now=now,
        )
        return RepoSummary(
            path=str(repo_path),
            name=repo_path.name,
            branch=branch,
            detached=detached,
            dirty_count=dirty_count,
            untracked_count=untracked_count,
            ahead=ahead,
            behind=behind,
            stash_count=stash_count,
            total_branches=len(audit.branches),
            cleanable_branches=len(audit.cleanable_branches),
        )
    except git_ops.GitError as exc:
        return RepoSummary(
            path=str(repo_path),
            name=repo_path.name,
            branch=None,
            detached=False,
            dirty_count=0,
            untracked_count=0,
            ahead=0,
            behind=0,
            stash_count=0,
            total_branches=0,
            cleanable_branches=0,
            error=str(exc),
        )


def scan_workspace(
    root: Path,
    *,
    depth: int | None = None,
    dirty_only: bool = False,
    stale_days: int | None = None,
    extra_protect: Sequence[str] = (),
    now: datetime | None = None,
) -> WorkspaceReport:
    """Scan a workspace directory for Git repositories and build a health dashboard."""
    resolved_root = root.resolve()
    cfg = load_config(resolved_root)
    resolved_depth = depth if depth is not None else cfg.workspace_depth

    repo_paths = discover_git_repos(
        resolved_root,
        max_depth=resolved_depth,
        ignore_dirs=cfg.ignore_dirs,
    )
    summaries = [
        _summarize_repo(
            repo_path,
            stale_days=stale_days,
            extra_protect=extra_protect,
            now=now,
        )
        for repo_path in repo_paths
    ]
    if dirty_only:
        summaries = [s for s in summaries if s.is_dirty]

    return WorkspaceReport(
        root=str(resolved_root),
        depth=resolved_depth,
        dirty_only=dirty_only,
        repos=tuple(summaries),
    )

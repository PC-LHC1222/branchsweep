"""Integration tests for branch hygiene engine (`branchsweep.engine`)."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path

from branchsweep import engine, git_ops
from branchsweep.models import BranchStatus, WorktreeHealth
from tests.conftest import commit_file, git, init_bare_remote, init_repo


def _build_rich_repo(tmp_path: Path) -> tuple[Path, Path]:
    """Create a repo with every branch classification plus a bare remote."""
    remote = init_bare_remote(tmp_path / "origin.git")
    repo = init_repo(tmp_path / "app")
    git(["remote", "add", "origin", str(remote)], cwd=repo)
    git(["push", "-u", "origin", "main"], cwd=repo)

    # 1. Protected pattern branch (release/1.0)
    git(["checkout", "-b", "release/1.0"], cwd=repo)
    commit_file(repo, "rel.txt", "v1.0\n", "release 1.0")
    git(["checkout", "main"], cwd=repo)

    # 2. Regularly merged branch
    git(["checkout", "-b", "feat/merged"], cwd=repo)
    commit_file(repo, "merged.txt", "done\n", "add merged feature")
    git(["checkout", "main"], cwd=repo)
    git(["merge", "--no-ff", "feat/merged", "-m", "merge feat/merged"], cwd=repo)

    # 3. Squash-merged branch
    git(["checkout", "-b", "feat/squashed"], cwd=repo)
    commit_file(repo, "sq1.txt", "part 1\n", "squash part 1")
    commit_file(repo, "sq2.txt", "part 2\n", "squash part 2")
    git(["checkout", "main"], cwd=repo)
    git(["merge", "--squash", "feat/squashed"], cwd=repo)
    git(["commit", "-m", "feat: squashed feature (#10)"], cwd=repo)

    # 4. Gone upstream branch
    git(["checkout", "-b", "feat/gone"], cwd=repo)
    commit_file(repo, "gone.txt", "wip\n", "gone branch commit")
    git(["push", "-u", "origin", "feat/gone"], cwd=repo)
    git(["push", "origin", "--delete", "feat/gone"], cwd=repo)
    git(["checkout", "main"], cwd=repo)
    git_ops.fetch_prune(repo)

    # 5. Stale unmerged branch (old commit timestamp in 2020)
    git(["checkout", "-b", "feat/stale"], cwd=repo)
    commit_file(
        repo,
        "stale.txt",
        "old\n",
        "very old commit",
        commit_date="2020-01-01T00:00:00Z",
    )
    git(["checkout", "main"], cwd=repo)

    # 6. Active unmerged branch (recent)
    git(["checkout", "-b", "feat/active"], cwd=repo)
    commit_file(repo, "active.txt", "fresh\n", "active work")
    git(["checkout", "main"], cwd=repo)

    return repo, remote


def test_audit_classifies_all_branch_statuses(tmp_path: Path) -> None:
    repo, _ = _build_rich_repo(tmp_path)
    report = engine.audit_repository(repo, stale_days=30, extra_protect=("wip/*",))

    by_name = {b.name: b for b in report.branches}
    assert by_name["main"].status is BranchStatus.PROTECTED
    assert by_name["release/1.0"].status is BranchStatus.PROTECTED
    assert by_name["feat/merged"].status is BranchStatus.MERGED
    assert by_name["feat/squashed"].status is BranchStatus.SQUASH_MERGED
    assert by_name["feat/gone"].status is BranchStatus.GONE
    assert by_name["feat/stale"].status is BranchStatus.STALE
    assert by_name["feat/active"].status is BranchStatus.ACTIVE

    cleanable_names = {b.name for b in report.cleanable_branches}
    assert cleanable_names == {"feat/merged", "feat/squashed", "feat/gone", "feat/stale"}


def test_audit_protects_worktree_branch_and_custom_globs(tmp_path: Path) -> None:
    repo = init_repo(tmp_path / "wt_protect")
    wt_dir = tmp_path / "wt_linked"
    git(["worktree", "add", "-b", "feat/in-wt", str(wt_dir)], cwd=repo)

    git(["checkout", "-b", "custom/keep"], cwd=repo)
    git(["checkout", "main"], cwd=repo)

    report = engine.audit_repository(repo, extra_protect=("custom/*",))
    by_name = {b.name: b for b in report.branches}
    assert by_name["feat/in-wt"].status is BranchStatus.PROTECTED
    assert by_name["feat/in-wt"].protected_reason == "checked out in worktree"
    assert by_name["custom/keep"].status is BranchStatus.PROTECTED
    assert by_name["custom/keep"].protected_reason == "matches 'custom/*'"


def test_clean_dry_run_vs_apply_safety(tmp_path: Path) -> None:
    repo, _ = _build_rich_repo(tmp_path)

    # Dry-run by default: deletes nothing
    dry = engine.clean_repository(
        repo,
        include_squash=True,
        include_gone=True,
        include_stale=True,
        apply=False,
    )
    assert dry.dry_run is True
    assert dry.deleted_count == 0
    assert {a.branch for a in dry.actions} == {
        "feat/merged",
        "feat/squashed",
        "feat/gone",
        "feat/stale",
    }
    remaining_before = {b.name for b in git_ops.list_local_branches(repo)}
    assert "feat/merged" in remaining_before
    assert "feat/squashed" in remaining_before

    # Apply without --include-*: deletes ONLY regular merged branch
    applied_merged = engine.clean_repository(repo, apply=True)
    assert applied_merged.dry_run is False
    assert applied_merged.deleted_count == 1
    assert [a.branch for a in applied_merged.actions] == ["feat/merged"]
    assert applied_merged.actions[0].force_delete is False

    # Apply with --include-squash and --include-gone (and protect feat/stale)
    applied_more = engine.clean_repository(
        repo,
        include_squash=True,
        include_gone=True,
        include_stale=True,
        extra_protect=("feat/stale",),
        apply=True,
    )
    assert {a.branch for a in applied_more.actions} == {"feat/squashed", "feat/gone"}
    assert applied_more.deleted_count == 2
    assert applied_more.failed_count == 0

    remaining_after = {b.name for b in git_ops.list_local_branches(repo)}
    assert remaining_after == {"main", "release/1.0", "feat/stale", "feat/active"}


def test_clean_fetch_prune_flag(tmp_path: Path) -> None:
    remote = init_bare_remote(tmp_path / "origin.git")
    repo = init_repo(tmp_path / "repo")
    git(["remote", "add", "origin", str(remote)], cwd=repo)
    git(["push", "-u", "origin", "main"], cwd=repo)

    git(["checkout", "-b", "feat/temp"], cwd=repo)
    commit_file(repo, "temp.txt", "1\n", "temp")
    git(["push", "-u", "origin", "feat/temp"], cwd=repo)
    git(["checkout", "main"], cwd=repo)

    # Delete on remote directly without local fetch --prune
    git(["branch", "-D", "feat/temp"], cwd=remote)

    result = engine.clean_repository(
        repo,
        include_gone=True,
        fetch_prune=True,
        apply=True,
    )
    assert result.fetched_pruned is True
    assert [a.branch for a in result.actions] == ["feat/temp"]
    assert result.deleted_count == 1


def test_inspect_worktrees_prune_dry_run_and_apply(tmp_path: Path) -> None:
    repo = init_repo(tmp_path / "wt_repo")
    wt_temp = tmp_path / "wt_temp"
    git(["worktree", "add", "-b", "feat/wt", str(wt_temp)], cwd=repo)
    shutil.rmtree(wt_temp)

    dry_report = engine.inspect_worktrees(repo, prune=True, apply=False)
    assert dry_report.prune_requested is True
    assert dry_report.dry_run is True
    assert dry_report.prunable_count == 1
    assert len(dry_report.pruned_paths) == 1

    applied = engine.inspect_worktrees(repo, prune=True, apply=True)
    assert applied.dry_run is False
    assert len(applied.pruned_paths) == 1

    after = engine.inspect_worktrees(repo)
    assert after.prunable_count == 0
    assert len(after.worktrees) == 1
    assert after.worktrees[0].health is WorktreeHealth.OK


def test_scan_workspace_multi_repo_dashboard(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()

    # Clean repo with 1 merged branch
    repo_a = init_repo(ws / "alpha")
    git(["checkout", "-b", "feat/done"], cwd=repo_a)
    commit_file(repo_a, "done.txt", "ok\n", "done")
    git(["checkout", "main"], cwd=repo_a)
    git(["merge", "--no-ff", "feat/done", "-m", "merge done"], cwd=repo_a)

    # Dirty repo with modified file, untracked file, and a stash
    repo_b = init_repo(ws / "nested" / "beta")
    (repo_b / "README.md").write_text("# Stashed\n", encoding="utf-8")
    git(["stash", "push", "-m", "wip"], cwd=repo_b)
    (repo_b / "README.md").write_text("# Modified\n", encoding="utf-8")
    (repo_b / "new.txt").write_text("untracked\n", encoding="utf-8")

    # Ignored directory containing a repo that must be skipped
    init_repo(ws / "node_modules" / "ignored_pkg")

    # Too-deep repo beyond depth=2
    init_repo(ws / "lvl1" / "lvl2" / "lvl3" / "deep_repo")

    report = engine.scan_workspace(ws, depth=2, now=datetime.now(tz=UTC))
    by_name = {r.name: r for r in report.repos}
    assert set(by_name.keys()) == {"alpha", "beta"}

    assert by_name["alpha"].is_dirty is False
    assert by_name["alpha"].cleanable_branches == 1
    assert by_name["beta"].is_dirty is True
    assert by_name["beta"].dirty_count == 1
    assert by_name["beta"].untracked_count == 1
    assert by_name["beta"].stash_count == 1

    dirty_only = engine.scan_workspace(ws, depth=2, dirty_only=True)
    assert [r.name for r in dirty_only.repos] == ["beta"]

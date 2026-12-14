"""Integration tests for Git plumbing wrapper (`branchsweep.git_ops`)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from branchsweep import git_ops
from branchsweep.models import WorktreeHealth
from tests.conftest import commit_file, git, init_bare_remote, init_repo


def test_get_repo_root_from_subdirectory(tmp_path: Path) -> None:
    repo = init_repo(tmp_path / "demo")
    sub = repo / "src" / "pkg"
    sub.mkdir(parents=True)

    assert git_ops.get_repo_root(sub) == repo.resolve()
    assert git_ops.get_repo_root(repo / "README.md") == repo.resolve()


def test_get_repo_root_errors_for_non_repo_and_missing(tmp_path: Path) -> None:
    plain_dir = tmp_path / "not_a_repo"
    plain_dir.mkdir()
    with pytest.raises(git_ops.GitError):
        git_ops.get_repo_root(plain_dir)

    with pytest.raises(git_ops.GitError, match="does not exist"):
        git_ops.get_repo_root(tmp_path / "missing")


def test_detect_base_branch_main_master_origin_head_and_override(tmp_path: Path) -> None:
    # Default main
    repo_main = init_repo(tmp_path / "repo_main", default_branch="main")
    assert git_ops.detect_base_branch(repo_main) == "main"

    # Default master
    repo_master = init_repo(tmp_path / "repo_master", default_branch="master")
    assert git_ops.detect_base_branch(repo_master) == "master"

    # Explicit override + invalid override
    git(["checkout", "-b", "trunk"], cwd=repo_main)
    assert git_ops.detect_base_branch(repo_main, override="trunk") == "trunk"
    with pytest.raises(git_ops.GitError, match="does not exist"):
        git_ops.detect_base_branch(repo_main, override="nonexistent")

    # origin/HEAD symbolic ref
    remote = init_bare_remote(tmp_path / "origin.git")
    git(["remote", "add", "origin", str(remote)], cwd=repo_main)
    git(["push", "-u", "origin", "trunk"], cwd=repo_main)
    git(["symbolic-ref", "HEAD", "refs/heads/trunk"], cwd=remote)
    git(["remote", "set-head", "origin", "-a"], cwd=repo_main)
    assert git_ops.detect_base_branch(repo_main) == "trunk"


def test_true_squash_and_merge_detection(tmp_path: Path) -> None:
    repo = init_repo(tmp_path / "squash_repo")

    # Multi-commit feature branch that will be squash-merged
    git(["checkout", "-b", "feat/squash"], cwd=repo)
    commit_file(repo, "alpha.txt", "line 1\n", "feat: add alpha")
    commit_file(repo, "beta.txt", "line 2\n", "feat: add beta")

    # Divergent unmerged branch
    git(["checkout", "main"], cwd=repo)
    git(["checkout", "-b", "feat/unmerged"], cwd=repo)
    commit_file(repo, "gamma.txt", "unmerged\n", "feat: add gamma")

    # Empty commit branch (no tree changes)
    git(["checkout", "main"], cwd=repo)
    git(["checkout", "-b", "feat/empty"], cwd=repo)
    git(["commit", "--allow-empty", "-m", "empty commit"], cwd=repo)

    # Regular merged branch
    git(["checkout", "main"], cwd=repo)
    git(["checkout", "-b", "feat/merged"], cwd=repo)
    commit_file(repo, "delta.txt", "merged\n", "feat: add delta")
    git(["checkout", "main"], cwd=repo)
    git(["merge", "--no-ff", "feat/merged", "-m", "merge feat/merged"], cwd=repo)

    # Squash-merge feat/squash into main
    git(["merge", "--squash", "feat/squash"], cwd=repo)
    git(["commit", "-m", "feat: squash alpha and beta (#42)"], cwd=repo)

    # Plain git branch --merged misses feat/squash, but is_squash_merged catches it!
    merged = git_ops.get_merged_branches(repo, "main")
    assert "feat/merged" in merged
    assert "feat/squash" not in merged

    assert git_ops.is_squash_merged(repo, "main", "feat/squash") is True
    assert git_ops.is_squash_merged(repo, "main", "feat/unmerged") is False
    assert git_ops.is_squash_merged(repo, "main", "feat/empty") is False
    assert git_ops.is_squash_merged(repo, "main", "feat/merged") is False


def test_gone_upstream_branch_detection(tmp_path: Path) -> None:
    remote = init_bare_remote(tmp_path / "remote.git")
    repo = init_repo(tmp_path / "local")
    git(["remote", "add", "origin", str(remote)], cwd=repo)
    git(["push", "-u", "origin", "main"], cwd=repo)

    git(["checkout", "-b", "feat/remote-deleted"], cwd=repo)
    commit_file(repo, "x.txt", "hello\n", "add x")
    git(["push", "-u", "origin", "feat/remote-deleted"], cwd=repo)

    # Delete the branch on the remote and fetch --prune
    git(["push", "origin", "--delete", "feat/remote-deleted"], cwd=repo)
    git(["checkout", "main"], cwd=repo)
    git_ops.fetch_prune(repo)

    branches = {b.name: b for b in git_ops.list_local_branches(repo)}
    assert branches["feat/remote-deleted"].upstream_gone is True
    assert branches["feat/remote-deleted"].upstream == "origin/feat/remote-deleted"
    assert branches["main"].upstream_gone is False


def test_worktrees_ok_dirty_detached_and_missing(tmp_path: Path) -> None:
    repo = init_repo(tmp_path / "wt_main")
    wt_dirty = tmp_path / "wt_dirty"
    wt_detached = tmp_path / "wt_detached"
    wt_missing = tmp_path / "wt_missing"

    git(["worktree", "add", "-b", "feat/wt-dirty", str(wt_dirty)], cwd=repo)
    (wt_dirty / "untracked.txt").write_text("dirty\n", encoding="utf-8")

    git(["worktree", "add", "--detach", str(wt_detached)], cwd=repo)
    git(["worktree", "add", "-b", "feat/wt-gone", str(wt_missing)], cwd=repo)

    # Remove the worktree directory behind Git's back
    shutil.rmtree(wt_missing)

    wts = git_ops.list_worktrees(repo)
    by_name = {Path(wt.path).name: wt for wt in wts}

    assert by_name["wt_main"].health is WorktreeHealth.OK
    assert by_name["wt_dirty"].health is WorktreeHealth.DIRTY
    assert by_name["wt_dirty"].dirty_count == 1
    assert by_name["wt_detached"].health is WorktreeHealth.DETACHED
    assert by_name["wt_detached"].is_detached is True
    assert by_name["wt_missing"].health is WorktreeHealth.MISSING

    # Prune dry-run does not remove registration
    git_ops.prune_worktrees(repo, dry_run=True)
    assert len(git_ops.list_worktrees(repo)) == 4

    # Prune applied removes missing registration
    git_ops.prune_worktrees(repo, dry_run=False)
    remaining = {Path(wt.path).name for wt in git_ops.list_worktrees(repo)}
    assert "wt_missing" not in remaining
    assert remaining == {"wt_main", "wt_dirty", "wt_detached"}

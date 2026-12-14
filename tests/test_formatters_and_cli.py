"""Tests for output formatters and CLI subcommands (`formatters.py`, `cli.py`)."""

from __future__ import annotations

import json
import shutil
from io import StringIO
from pathlib import Path

import pytest

from branchsweep import __version__, cli, engine, formatters
from tests.conftest import commit_file, git, init_repo


def test_should_use_color_and_unicode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("FORCE_COLOR", raising=False)

    fake_stream = StringIO()
    assert formatters.should_use_color(no_color=False, stream=fake_stream) is False

    monkeypatch.setenv("FORCE_COLOR", "1")
    assert formatters.should_use_color(no_color=False, stream=fake_stream) is True
    assert formatters.should_use_color(no_color=True, stream=fake_stream) is False

    monkeypatch.setenv("NO_COLOR", "1")
    assert formatters.should_use_color(no_color=False, stream=fake_stream) is False

    class AsciiStream:
        encoding = "cp1252"

    class Utf8Stream:
        encoding = "utf-8"

    assert formatters.should_use_unicode(stream=AsciiStream()) is False  # type: ignore[arg-type]
    assert formatters.should_use_unicode(stream=Utf8Stream()) is True  # type: ignore[arg-type]


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["--version"])
    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert __version__ in captured.out


def test_cli_audit_formats_and_fail_on_cleanable(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = init_repo(tmp_path / "cli_audit")

    # Clean repo -> exit 0 even with --fail-on-cleanable
    rc_clean = cli.main(["audit", str(repo), "--fail-on-cleanable", "--no-color"])
    assert rc_clean == 0
    out_clean = capsys.readouterr().out
    assert "Branch Audit" in out_clean

    # Add a merged branch -> exit 1 with --fail-on-cleanable
    git(["checkout", "-b", "feat/merged"], cwd=repo)
    commit_file(repo, "f.txt", "1\n", "add f")
    git(["checkout", "main"], cwd=repo)
    git(["merge", "--no-ff", "feat/merged", "-m", "merge feat/merged"], cwd=repo)

    rc_dirty = cli.main(["audit", str(repo), "--format", "json", "--fail-on-cleanable"])
    assert rc_dirty == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["cleanable_count"] == 1
    assert payload["counts"]["merged"] == 1

    rc_md = cli.main(["audit", str(repo), "--format", "markdown"])
    assert rc_md == 0
    md_out = capsys.readouterr().out
    assert "| Branch | Status |" in md_out
    assert "`feat/merged`" in md_out


def test_cli_clean_dry_run_and_apply(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = init_repo(tmp_path / "cli_clean")
    git(["checkout", "-b", "feat/sq"], cwd=repo)
    commit_file(repo, "sq.txt", "squash\n", "add sq")
    git(["checkout", "main"], cwd=repo)
    git(["merge", "--squash", "feat/sq"], cwd=repo)
    git(["commit", "-m", "squash feat/sq"], cwd=repo)

    rc_dry = cli.main(["clean", str(repo), "--include-squash", "--no-color"])
    assert rc_dry == 0
    dry_out = capsys.readouterr().out
    assert "DRY RUN" in dry_out
    assert "feat/sq" in dry_out

    rc_apply = cli.main(["clean", str(repo), "--include-squash", "--apply", "--format", "json"])
    assert rc_apply == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["dry_run"] is False
    assert payload["deleted_count"] == 1


def test_cli_worktrees_and_workspace(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ws = tmp_path / "ws"
    repo = init_repo(ws / "svc-a")
    wt = tmp_path / "wt-prune"
    git(["worktree", "add", "-b", "feat/wt-x", str(wt)], cwd=repo)
    shutil.rmtree(wt)

    rc_wt = cli.main(["worktrees", str(repo), "--prune", "--apply", "--format", "json"])
    assert rc_wt == 0
    wt_json = json.loads(capsys.readouterr().out)
    assert wt_json["prunable_count"] == 1
    assert len(wt_json["pruned_paths"]) == 1

    rc_ws_term = cli.main(["workspace", str(ws), "--depth", "2", "--no-color"])
    assert rc_ws_term == 0
    assert "svc-a" in capsys.readouterr().out

    rc_ws_md = cli.main(["workspace", str(ws), "--format", "markdown"])
    assert rc_ws_md == 0
    assert "| Repository | Branch |" in capsys.readouterr().out

    rc_ws_json = cli.main(["workspace", str(ws), "--format", "json"])
    assert rc_ws_json == 0
    ws_json = json.loads(capsys.readouterr().out)
    assert ws_json["total_repos"] == 1


def test_ascii_fallback_and_ansi_formatting(tmp_path: Path) -> None:
    repo = init_repo(tmp_path / "fmt_repo")
    git(["checkout", "-b", "feat/ahead"], cwd=repo)
    commit_file(repo, "a.txt", "a\n", "ahead commit")
    git(["checkout", "main"], cwd=repo)

    report = engine.audit_repository(repo)
    ascii_out = formatters.format_audit(report, fmt="terminal", use_color=False, use_unicode=False)
    assert "\033[" not in ascii_out
    assert "─" not in ascii_out
    assert "+1" in ascii_out

    color_out = formatters.format_audit(report, fmt="terminal", use_color=True, use_unicode=True)
    assert "\033[" in color_out
    assert "↑1" in color_out


def test_cli_returns_exit_2_on_git_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    plain = tmp_path / "plain_dir"
    plain.mkdir()
    rc = cli.main(["audit", str(plain)])
    assert rc == 2
    assert "branchsweep: error:" in capsys.readouterr().err


def test_cli_invalid_numeric_flags_and_module_entrypoint(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc_stale:
        cli.main(["audit", str(tmp_path), "--stale-days", "0"])
    assert exc_stale.value.code == 2

    with pytest.raises(SystemExit) as exc_depth:
        cli.main(["workspace", str(tmp_path), "--depth", "-1"])
    assert exc_depth.value.code == 2

    # Run `python -m branchsweep --version`
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, "-m", "branchsweep", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert __version__ in proc.stdout


def test_terminal_formatters_cover_worktrees_clean_and_workspace_states(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "ws_fmt"
    repo = init_repo(ws / "dirty-repo")
    (repo / "README.md").write_text("# changed\n", encoding="utf-8")
    (repo / "extra.txt").write_text("untracked\n", encoding="utf-8")

    # Worktrees terminal output: normal + dirty + detached + missing + prune dry-run + applied
    wt_det = tmp_path / "wt_det"
    wt_miss = tmp_path / "wt_miss"
    git(["worktree", "add", "--detach", str(wt_det)], cwd=repo)
    git(["worktree", "add", "-b", "feat/wt-miss", str(wt_miss)], cwd=repo)
    shutil.rmtree(wt_miss)

    wt_plain = engine.inspect_worktrees(repo)
    plain_txt = formatters.format_worktrees(wt_plain, fmt="terminal", use_color=True)
    assert "dirty" in plain_txt
    assert "detached" in plain_txt
    assert "missing" in plain_txt

    wt_dry = engine.inspect_worktrees(repo, prune=True, apply=False)
    dry_txt = formatters.format_worktrees(wt_dry, fmt="terminal", use_color=False)
    assert "DRY RUN" in dry_txt

    wt_applied = engine.inspect_worktrees(repo, prune=True, apply=True)
    applied_txt = formatters.format_worktrees(wt_applied, fmt="terminal", use_color=False)
    assert "Pruned 1 stale worktree" in applied_txt

    wt_none = engine.inspect_worktrees(repo, prune=True, apply=False)
    none_txt = formatters.format_worktrees(wt_none, fmt="terminal", use_color=False)
    assert "No prunable worktrees found." in none_txt

    # Clean terminal output: applied deletes feat/wt-miss (now unlinked), then nothing left to clean
    clean_applied = engine.clean_repository(repo, apply=True)
    applied_clean_txt = formatters.format_clean(clean_applied, fmt="terminal", use_color=True)
    assert "DELETED" in applied_clean_txt
    assert "feat/wt-miss" in applied_clean_txt

    clean_empty = engine.clean_repository(repo, apply=False)
    assert "Nothing to clean" in formatters.format_clean(clean_empty, fmt="terminal")

    # Workspace terminal & empty output
    ws_report = engine.scan_workspace(ws, depth=2)
    ws_txt = formatters.format_workspace(ws_report, fmt="terminal", use_color=True)
    assert "dirty-repo" in ws_txt
    assert "modified" in ws_txt

    empty_dir = tmp_path / "empty_ws"
    empty_dir.mkdir()
    empty_ws = engine.scan_workspace(empty_dir, depth=1)
    assert "No matching Git repositories found." in formatters.format_workspace(
        empty_ws, fmt="terminal"
    )

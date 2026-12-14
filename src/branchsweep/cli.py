"""Command-line interface for branchsweep."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from branchsweep import __version__, engine, formatters
from branchsweep.config import ConfigError
from branchsweep.git_ops import GitError


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid integer value: {value!r}") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError("value must be >= 1")
    return parsed


def _non_negative_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid integer value: {value!r}") from exc
    if parsed < 0:
        raise argparse.ArgumentTypeError("value must be >= 0")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argument parser for branchsweep."""
    parser = argparse.ArgumentParser(
        prog="branchsweep",
        description=(
            "Zero-dependency CLI for Git branch hygiene, squash-merge detection, "
            "worktree cleanup, and multi-repository workspace health dashboards."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # audit
    audit_p = subparsers.add_parser(
        "audit",
        help="Audit local branches (merged, squash-merged, gone, stale, active, protected).",
    )
    audit_p.add_argument("path", nargs="?", default=".", help="Path inside a Git repo (default: .)")
    audit_p.add_argument("--base", default=None, help="Override base branch (default: auto-detect)")
    audit_p.add_argument(
        "--stale-days",
        type=_positive_int,
        default=None,
        help="Days without commits before marking a branch stale (default: 30)",
    )
    audit_p.add_argument(
        "--protect",
        action="append",
        default=[],
        metavar="GLOB",
        help="Additional branch protection glob pattern (repeatable)",
    )
    audit_p.add_argument(
        "--format",
        choices=("terminal", "json", "markdown"),
        default="terminal",
        help="Output format (default: terminal)",
    )
    audit_p.add_argument("--no-color", action="store_true", help="Disable ANSI colors")
    audit_p.add_argument(
        "--fail-on-cleanable",
        action="store_true",
        help="Exit with code 1 if any cleanable branches are found",
    )

    # clean
    clean_p = subparsers.add_parser(
        "clean",
        help="Clean merged/squash-merged/gone/stale branches (dry-run by default; pass --apply).",
    )
    clean_p.add_argument("path", nargs="?", default=".", help="Path inside a Git repo (default: .)")
    clean_p.add_argument("--base", default=None, help="Override base branch (default: auto-detect)")
    clean_p.add_argument(
        "--apply",
        action="store_true",
        help="Actually delete matched branches (without this flag, runs in dry-run mode)",
    )
    clean_p.add_argument(
        "--include-squash",
        action="store_true",
        help="Include branches detected as squash-merged into base",
    )
    clean_p.add_argument(
        "--include-gone",
        action="store_true",
        help="Include branches whose upstream tracking branch is [gone]",
    )
    clean_p.add_argument(
        "--include-stale",
        action="store_true",
        help="Include stale branches older than --stale-days",
    )
    clean_p.add_argument(
        "--stale-days",
        type=_positive_int,
        default=None,
        help="Days without commits before marking a branch stale (default: 30)",
    )
    clean_p.add_argument(
        "--protect",
        action="append",
        default=[],
        metavar="GLOB",
        help="Additional branch protection glob pattern (repeatable)",
    )
    clean_p.add_argument(
        "--fetch-prune",
        action="store_true",
        help="Run `git fetch --prune` before evaluating branches",
    )
    clean_p.add_argument(
        "--format",
        choices=("terminal", "json"),
        default="terminal",
        help="Output format (default: terminal)",
    )
    clean_p.add_argument("--no-color", action="store_true", help="Disable ANSI colors")

    # worktrees
    wt_p = subparsers.add_parser(
        "worktrees",
        help="List Git worktrees with health status and optionally prune missing ones.",
    )
    wt_p.add_argument("path", nargs="?", default=".", help="Path inside a Git repo (default: .)")
    wt_p.add_argument(
        "--prune",
        action="store_true",
        help="Prune missing/prunable worktrees (dry-run unless --apply is also passed)",
    )
    wt_p.add_argument(
        "--apply",
        action="store_true",
        help="Apply worktree pruning when used with --prune",
    )
    wt_p.add_argument(
        "--format",
        choices=("terminal", "json"),
        default="terminal",
        help="Output format (default: terminal)",
    )
    wt_p.add_argument("--no-color", action="store_true", help="Disable ANSI colors")

    # workspace
    ws_p = subparsers.add_parser(
        "workspace",
        help="Scan a directory tree of Git repositories for a workspace health dashboard.",
    )
    ws_p.add_argument(
        "root",
        nargs="?",
        default=".",
        help="Root directory to scan for Git repos (default: .)",
    )
    ws_p.add_argument(
        "--depth",
        type=_non_negative_int,
        default=None,
        help="Maximum directory depth to scan (default: 3)",
    )
    ws_p.add_argument(
        "--dirty-only",
        action="store_true",
        help="Only display repositories with uncommitted or untracked changes",
    )
    ws_p.add_argument(
        "--stale-days",
        type=_positive_int,
        default=None,
        help="Stale threshold in days when counting cleanable branches",
    )
    ws_p.add_argument(
        "--protect",
        action="append",
        default=[],
        metavar="GLOB",
        help="Additional branch protection glob pattern (repeatable)",
    )
    ws_p.add_argument(
        "--format",
        choices=("terminal", "json", "markdown"),
        default="terminal",
        help="Output format (default: terminal)",
    )
    ws_p.add_argument("--no-color", action="store_true", help="Disable ANSI colors")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the branchsweep CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)

    use_color = formatters.should_use_color(no_color=bool(getattr(args, "no_color", False)))
    use_unicode = formatters.should_use_unicode()

    try:
        if args.command == "audit":
            report = engine.audit_repository(
                Path(args.path),
                base=args.base,
                stale_days=args.stale_days,
                extra_protect=args.protect,
            )
            print(
                formatters.format_audit(
                    report,
                    fmt=args.format,
                    use_color=use_color,
                    use_unicode=use_unicode,
                )
            )
            if args.fail_on_cleanable and report.cleanable_branches:
                return 1
            return 0

        if args.command == "clean":
            result = engine.clean_repository(
                Path(args.path),
                base=args.base,
                stale_days=args.stale_days,
                extra_protect=args.protect,
                include_squash=args.include_squash,
                include_gone=args.include_gone,
                include_stale=args.include_stale,
                fetch_prune=args.fetch_prune,
                apply=args.apply,
            )
            print(
                formatters.format_clean(
                    result,
                    fmt=args.format,
                    use_color=use_color,
                    use_unicode=use_unicode,
                )
            )
            return 1 if result.failed_count > 0 else 0

        if args.command == "worktrees":
            wt_report = engine.inspect_worktrees(
                Path(args.path),
                prune=args.prune,
                apply=args.apply,
            )
            print(
                formatters.format_worktrees(
                    wt_report,
                    fmt=args.format,
                    use_color=use_color,
                    use_unicode=use_unicode,
                )
            )
            return 0

        if args.command == "workspace":
            ws_report = engine.scan_workspace(
                Path(args.root),
                depth=args.depth,
                dirty_only=args.dirty_only,
                stale_days=args.stale_days,
                extra_protect=args.protect,
            )
            print(
                formatters.format_workspace(
                    ws_report,
                    fmt=args.format,
                    use_color=use_color,
                    use_unicode=use_unicode,
                )
            )
            return 0

    except (GitError, ConfigError) as exc:
        print(f"branchsweep: error: {exc}", file=sys.stderr)
        return 2

    return 0

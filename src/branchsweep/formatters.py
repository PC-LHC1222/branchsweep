"""Terminal, JSON, and Markdown formatters with NO_COLOR and ASCII fallback support."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from typing import TextIO

from branchsweep.models import (
    AuditReport,
    BranchStatus,
    CleanResult,
    WorkspaceReport,
    WorktreeHealth,
    WorktreeReport,
)

# ANSI escape codes
_RESET = "\033[0m"
_BOLD = "\033[1m"
_DIM = "\033[2m"
_RED = "\033[31m"
_GREEN = "\033[32m"
_YELLOW = "\033[33m"
_BLUE = "\033[34m"
_MAGENTA = "\033[35m"
_CYAN = "\033[36m"

_STATUS_COLOR: dict[BranchStatus, str] = {
    BranchStatus.MERGED: _GREEN,
    BranchStatus.SQUASH_MERGED: _CYAN,
    BranchStatus.GONE: _RED,
    BranchStatus.STALE: _YELLOW,
    BranchStatus.ACTIVE: _BLUE,
    BranchStatus.PROTECTED: _MAGENTA,
}

_WORKTREE_COLOR: dict[WorktreeHealth, str] = {
    WorktreeHealth.OK: _GREEN,
    WorktreeHealth.DIRTY: _YELLOW,
    WorktreeHealth.MISSING: _RED,
    WorktreeHealth.DETACHED: _CYAN,
}


def should_use_color(*, no_color: bool = False, stream: TextIO | None = None) -> bool:
    """Determine whether ANSI color codes should be emitted."""
    if no_color or os.environ.get("NO_COLOR") is not None:
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    target = stream if stream is not None else sys.stdout
    return hasattr(target, "isatty") and bool(target.isatty())


def should_use_unicode(*, stream: TextIO | None = None) -> bool:
    """Determine whether the output stream supports UTF-8 glyphs cleanly."""
    target = stream if stream is not None else sys.stdout
    encoding = (getattr(target, "encoding", None) or "").lower()
    return "utf" in encoding


def _style(text: str, code: str, *, use_color: bool) -> str:
    if not use_color:
        return text
    return f"{code}{text}{_RESET}"


def _render_table(
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    *,
    use_unicode: bool,
    cell_styles: Sequence[Sequence[str | None]] | None = None,
    use_color: bool = False,
) -> list[str]:
    widths = [len(h) for h in headers]
    for row in rows:
        for idx, cell in enumerate(row):
            widths[idx] = max(widths[idx], len(cell))

    sep_char = "─" if use_unicode else "-"
    header_line = "  ".join(h.ljust(widths[i]) for i, h in enumerate(headers))
    divider_line = "  ".join(sep_char * widths[i] for i in range(len(headers)))

    lines = [
        _style(header_line, _BOLD, use_color=use_color),
        _style(divider_line, _DIM, use_color=use_color),
    ]
    for row_idx, row in enumerate(rows):
        styled_cells: list[str] = []
        for col_idx, cell in enumerate(row):
            padded = cell.ljust(widths[col_idx])
            style_code = (
                cell_styles[row_idx][col_idx]
                if cell_styles is not None and col_idx < len(cell_styles[row_idx])
                else None
            )
            if style_code:
                styled_cells.append(_style(padded, style_code, use_color=use_color))
            else:
                styled_cells.append(padded)
        lines.append("  ".join(styled_cells))
    return lines


def _escape_md(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def _format_ahead_behind(ahead: int, behind: int, *, use_unicode: bool) -> str:
    up = "↑" if use_unicode else "+"
    down = "↓" if use_unicode else "-"
    if ahead == 0 and behind == 0:
        return "0"
    parts: list[str] = []
    if ahead:
        parts.append(f"{up}{ahead}")
    if behind:
        parts.append(f"{down}{behind}")
    return " ".join(parts)


def format_audit(
    report: AuditReport,
    *,
    fmt: str = "terminal",
    use_color: bool = False,
    use_unicode: bool = True,
) -> str:
    """Format an AuditReport as terminal, json, or markdown."""
    if fmt == "json":
        return json.dumps(report.to_dict(), indent=2)

    if fmt == "markdown":
        lines = [
            f"## Branch Audit — `{report.repo_root}`",
            "",
            f"- **Base branch:** `{report.base_branch}`",
            f"- **Current branch:** `{report.current_branch or '(detached)'}`",
            f"- **Total branches:** {len(report.branches)} | **Cleanable:** {len(report.cleanable_branches)}",
            "",
            "| Branch | Status | Age | Ahead/Behind | Upstream | Last Commit |",
            "| --- | --- | ---: | --- | --- | --- |",
        ]
        for b in report.branches:
            ab = f"+{b.ahead}/-{b.behind}" if (b.ahead or b.behind) else "0"
            upstream = b.upstream or "-"
            if b.upstream_gone:
                upstream = f"{upstream} [gone]"
            note = b.subject
            if b.protected_reason:
                note = f"{b.subject} ({b.protected_reason})"
            lines.append(
                f"| `{_escape_md(b.name)}` | `{b.status}` | {b.age_days}d | {ab} | "
                f"{_escape_md(upstream)} | {_escape_md(note)} |"
            )
        return "\n".join(lines)

    # Terminal output
    bullet = "•" if use_unicode else "*"
    lines = [
        _style("Branch Audit", _BOLD, use_color=use_color) + f" {bullet} {report.repo_root}",
        _style(
            f"Base: {report.base_branch} | Current: {report.current_branch or '(detached)'} | Stale threshold: {report.stale_days}d",
            _DIM,
            use_color=use_color,
        ),
        "",
    ]

    if not report.branches:
        lines.append("No local branches found.")
        return "\n".join(lines)

    headers = ["BRANCH", "STATUS", "AGE", "VS BASE", "UPSTREAM", "NOTE"]
    rows: list[list[str]] = []
    styles: list[list[str | None]] = []

    for b in report.branches:
        prefix = "* " if b.is_head else "  "
        upstream = b.upstream or "-"
        if b.upstream_gone:
            upstream = f"{upstream} [gone]"
        note = b.protected_reason if b.protected_reason else b.subject
        if len(note) > 48:
            note = note[:45] + "..."
        rows.append(
            [
                f"{prefix}{b.name}",
                str(b.status),
                f"{b.age_days}d",
                _format_ahead_behind(b.ahead, b.behind, use_unicode=use_unicode),
                upstream,
                note,
            ]
        )
        styles.append(
            [
                _BOLD if b.is_head else None,
                _STATUS_COLOR[b.status],
                None,
                None,
                _RED if b.upstream_gone else None,
                _DIM if b.protected_reason else None,
            ]
        )

    lines.extend(
        _render_table(
            headers, rows, use_unicode=use_unicode, cell_styles=styles, use_color=use_color
        )
    )
    counts = report.counts_by_status
    summary_parts = [f"{counts[st]} {st}" for st in BranchStatus if counts[st] > 0]
    lines.append("")
    lines.append(
        f"Summary: {len(report.branches)} total ({', '.join(summary_parts)}) | "
        f"{len(report.cleanable_branches)} cleanable"
    )
    return "\n".join(lines)


def format_clean(
    result: CleanResult,
    *,
    fmt: str = "terminal",
    use_color: bool = False,
    use_unicode: bool = True,
) -> str:
    """Format a CleanResult as terminal or json."""
    if fmt == "json":
        return json.dumps(result.to_dict(), indent=2)

    mode_label = "DRY RUN (no branches deleted)" if result.dry_run else "APPLIED"
    mode_style = _YELLOW if result.dry_run else _GREEN
    bullet = "•" if use_unicode else "*"
    lines = [
        _style("Branch Clean", _BOLD, use_color=use_color)
        + f" {bullet} "
        + _style(mode_label, mode_style, use_color=use_color),
        _style(f"Repo: {result.repo_root} | Base: {result.base_branch}", _DIM, use_color=use_color),
    ]
    if result.fetched_pruned:
        lines.append(_style("Ran `git fetch --prune` before scanning.", _DIM, use_color=use_color))
    lines.append("")

    if not result.actions:
        lines.append("Nothing to clean. All matching branches are already tidy.")
        return "\n".join(lines)

    headers = ["ACTION", "BRANCH", "STATUS", "FLAG", "REASON"]
    rows: list[list[str]] = []
    styles: list[list[str | None]] = []

    for act in result.actions:
        if result.dry_run:
            verb = "WOULD DELETE"
            verb_style = _YELLOW
        elif act.deleted:
            verb = "DELETED"
            verb_style = _GREEN
        else:
            verb = "FAILED"
            verb_style = _RED

        reason_text = act.error if act.error else act.reason
        rows.append(
            [
                verb,
                act.branch,
                str(act.status),
                "-D" if act.force_delete else "-d",
                reason_text,
            ]
        )
        styles.append(
            [
                verb_style,
                _BOLD,
                _STATUS_COLOR[act.status],
                _DIM,
                _RED if act.error else None,
            ]
        )

    lines.extend(
        _render_table(
            headers, rows, use_unicode=use_unicode, cell_styles=styles, use_color=use_color
        )
    )
    lines.append("")
    if result.dry_run:
        lines.append(
            f"{len(result.actions)} branch(es) matched. Re-run with --apply to delete them."
        )
    else:
        lines.append(
            f"Deleted {result.deleted_count} of {len(result.actions)} branch(es)"
            + (f" ({result.failed_count} failed)." if result.failed_count else ".")
        )
    return "\n".join(lines)


def format_worktrees(
    report: WorktreeReport,
    *,
    fmt: str = "terminal",
    use_color: bool = False,
    use_unicode: bool = True,
) -> str:
    """Format a WorktreeReport as terminal or json."""
    if fmt == "json":
        return json.dumps(report.to_dict(), indent=2)

    bullet = "•" if use_unicode else "*"
    lines = [
        _style("Worktrees", _BOLD, use_color=use_color) + f" {bullet} {report.repo_root}",
        "",
    ]

    if not report.worktrees:
        lines.append("No worktrees found.")
        return "\n".join(lines)

    headers = ["PATH", "BRANCH", "HEAD", "HEALTH", "DETAILS"]
    rows: list[list[str]] = []
    styles: list[list[str | None]] = []

    for wt in report.worktrees:
        branch_label = wt.branch or ("(bare)" if wt.is_bare else "(detached)")
        details: list[str] = []
        if wt.dirty_count > 0:
            details.append(f"{wt.dirty_count} dirty")
        if wt.is_locked:
            details.append(f"locked ({wt.lock_reason})" if wt.lock_reason else "locked")
        if wt.is_prunable:
            details.append(wt.prunable_reason or "prunable")
        elif not wt.exists:
            details.append("path missing")
        if wt.is_detached and wt.health is not WorktreeHealth.DETACHED:
            details.append("detached")

        rows.append(
            [
                wt.path,
                branch_label,
                wt.head_sha or "-",
                str(wt.health),
                ", ".join(details) if details else "-",
            ]
        )
        styles.append(
            [
                None,
                _BOLD if wt.branch else _DIM,
                _DIM,
                _WORKTREE_COLOR[wt.health],
                None,
            ]
        )

    lines.extend(
        _render_table(
            headers, rows, use_unicode=use_unicode, cell_styles=styles, use_color=use_color
        )
    )
    lines.append("")
    if report.prune_requested:
        if not report.pruned_paths:
            lines.append("No prunable worktrees found.")
        elif report.dry_run:
            lines.append(
                f"DRY RUN: {len(report.pruned_paths)} prunable worktree(s) would be pruned. Re-run with --prune --apply."
            )
        else:
            lines.append(f"Pruned {len(report.pruned_paths)} stale worktree registration(s).")
    else:
        lines.append(
            f"Summary: {len(report.worktrees)} worktree(s), {report.prunable_count} missing/prunable"
        )
    return "\n".join(lines)


def format_workspace(
    report: WorkspaceReport,
    *,
    fmt: str = "terminal",
    use_color: bool = False,
    use_unicode: bool = True,
) -> str:
    """Format a WorkspaceReport as terminal, json, or markdown."""
    if fmt == "json":
        return json.dumps(report.to_dict(), indent=2)

    if fmt == "markdown":
        lines = [
            f"## Workspace Health — `{report.root}`",
            "",
            f"- **Repositories scanned:** {len(report.repos)} (depth <= {report.depth})",
            f"- **Dirty repositories:** {report.dirty_repos_count}",
            f"- **Total cleanable branches:** {report.total_cleanable_branches}",
            "",
            "| Repository | Branch | Dirty | Untracked | Sync | Stashes | Cleanable |",
            "| --- | --- | ---: | ---: | --- | ---: | ---: |",
        ]
        for r in report.repos:
            branch = "(error)" if r.error else (r.branch or "(detached)")
            sync = f"+{r.ahead}/-{r.behind}" if (r.ahead or r.behind) else "0"
            lines.append(
                f"| `{_escape_md(r.name)}` | `{_escape_md(branch)}` | {r.dirty_count} | "
                f"{r.untracked_count} | {sync} | {r.stash_count} | {r.cleanable_branches}/{r.total_branches} |"
            )
        return "\n".join(lines)

    bullet = "•" if use_unicode else "*"
    lines = [
        _style("Workspace Dashboard", _BOLD, use_color=use_color) + f" {bullet} {report.root}",
        _style(
            f"Depth: {report.depth} | Filter: {'dirty only' if report.dirty_only else 'all repos'}",
            _DIM,
            use_color=use_color,
        ),
        "",
    ]

    if not report.repos:
        lines.append("No matching Git repositories found.")
        return "\n".join(lines)

    headers = ["REPOSITORY", "BRANCH", "WORKING TREE", "SYNC", "STASH", "CLEANABLE"]
    rows: list[list[str]] = []
    styles: list[list[str | None]] = []

    for r in report.repos:
        if r.error:
            rows.append([r.name, "(error)", r.error[:40], "-", "-", "-"])
            styles.append([_BOLD, _RED, _RED, _DIM, _DIM, _DIM])
            continue

        branch = r.branch or "(detached)"
        if r.is_dirty:
            wt_parts: list[str] = []
            if r.dirty_count:
                wt_parts.append(f"{r.dirty_count} modified")
            if r.untracked_count:
                wt_parts.append(f"{r.untracked_count} untracked")
            wt_text = ", ".join(wt_parts)
            wt_style = _YELLOW
        else:
            wt_text = "clean"
            wt_style = _GREEN

        sync_text = _format_ahead_behind(r.ahead, r.behind, use_unicode=use_unicode)
        cleanable_text = f"{r.cleanable_branches}/{r.total_branches}"

        rows.append(
            [
                r.name,
                branch,
                wt_text,
                sync_text,
                str(r.stash_count),
                cleanable_text,
            ]
        )
        styles.append(
            [
                _BOLD,
                _CYAN if r.detached else None,
                wt_style,
                _CYAN if (r.ahead or r.behind) else _DIM,
                _YELLOW if r.stash_count else _DIM,
                _YELLOW if r.cleanable_branches else _GREEN,
            ]
        )

    lines.extend(
        _render_table(
            headers, rows, use_unicode=use_unicode, cell_styles=styles, use_color=use_color
        )
    )
    lines.append("")
    lines.append(
        f"Summary: {len(report.repos)} repo(s) | {report.dirty_repos_count} dirty | "
        f"{report.total_cleanable_branches} cleanable branch(es)"
    )
    return "\n".join(lines)

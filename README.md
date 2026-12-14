# branchsweep

[![CI](https://github.com/PC-LHC1222/branchsweep/actions/workflows/ci.yml/badge.svg)](https://github.com/PC-LHC1222/branchsweep/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0-brightgreen.svg)](#installation)

**English** | [简体中文](README.zh-CN.md)

A zero-runtime-dependency Python 3.11+ CLI for **Git branch hygiene**, **true Squash-and-Merge detection**, **worktree cleanup**, and **multi-repository workspace health dashboards**.

## Why `branchsweep`?

Plain `git branch --merged` fails on modern GitHub/GitLab repositories that use **Squash and Merge** — every squashed PR leaves a local branch behind that Git considers "unmerged". `branchsweep` uses native Git plumbing (`merge-base`, `commit-tree`, `cherry`) to accurately detect squash-merged branches, combines them with `[gone]` upstream tracking detection and staleness checks, and protects critical branches automatically.

## Features

- **True Squash-and-Merge Detection**: Identifies local branches whose cumulative diff has already been squash-merged into `main`/`master` via `git merge-base` + `git commit-tree` + `git cherry`.
- **Safe by Default**: `branchsweep clean` and `worktrees --prune` run in **dry-run** mode by default — pass `--apply` to execute deletions.
- **Built-in Branch Protection**: Never touches `main`, `master`, `develop`, `dev`, `staging`, `production`, `release/*`, the base branch, `HEAD`, or any branch checked out in a worktree — plus custom `--protect <glob>` and `.branchsweep.toml` / `pyproject.toml` rules.
- **Worktree Health & Pruning**: Detects `ok`, `dirty`, `detached`, and `missing` (prunable) Git worktrees and prunes stale registrations safely.
- **Multi-Repo Workspace Dashboard**: Scans a workspace root up to `--depth N` and reports branch, dirty/untracked files, upstream ahead/behind sync, stashes, and cleanable branch counts per repo.
- **CI & Scripting Ready**: Supports `--format terminal|json|markdown`, `--fail-on-cleanable`, `NO_COLOR`, TTY auto-detection, and automatic ASCII fallback on non-UTF-8 Windows consoles.
- **Zero Runtime Dependencies**: Pure Python 3.11+ standard library (`subprocess`, `tomllib`, `argparse`, `fnmatch`, `dataclasses`).

## Installation

```bash
pip install branchsweep
```

Or install from source for local development:

```bash
git clone https://github.com/PC-LHC1222/branchsweep.git
cd branchsweep
pip install -e ".[dev]"
```

## Quick Start

### 1. Audit local branches

```bash
branchsweep audit
branchsweep audit /path/to/repo --base main --stale-days 30
branchsweep audit --format markdown
branchsweep audit --format json --fail-on-cleanable
```

Branch statuses:
- `protected` — base branch, `HEAD`, checked out in a worktree, or matched by a protection glob
- `merged` — tip is directly reachable from the base branch
- `squash-merged` — changes were squash-merged into the base branch
- `gone` — configured upstream tracking branch was deleted on the remote (`[gone]`)
- `stale` — no commits for at least `--stale-days` days (default: `30`)
- `active` — active unmerged branch within the staleness window

### 2. Safely clean branches (dry-run by default)

```bash
# Preview merged branches that would be deleted
branchsweep clean

# Preview merged + squash-merged + [gone] branches (fetching remote deletions first)
branchsweep clean --fetch-prune --include-squash --include-gone

# Actually delete matched branches
branchsweep clean --fetch-prune --include-squash --include-gone --apply

# Protect extra branch patterns
branchsweep clean --include-stale --protect "wip/*" --protect "hotfix/*" --apply
```

### 3. Inspect and prune Git worktrees

```bash
branchsweep worktrees
branchsweep worktrees --prune          # Dry-run preview of prunable worktrees
branchsweep worktrees --prune --apply  # Prune missing worktree registrations
```

### 4. Multi-repository workspace dashboard

```bash
branchsweep workspace ~/projects
branchsweep workspace ~/projects --depth 3 --dirty-only
branchsweep workspace ~/projects --format markdown
branchsweep workspace ~/projects --format json
```

## Configuration

Place a `.branchsweep.toml` file in your repository (or workspace) root, or add a `[tool.branchsweep]` section to `pyproject.toml`:

```toml
# .branchsweep.toml
base = "main"
stale_days = 45
protect = ["wip/*", "experiment/*"]
default_protect = true
include_squash = true
include_gone = true
include_stale = false
workspace_depth = 3
ignore_dirs = ["vendor", "third_party"]
```

Or in `pyproject.toml`:

```toml
[tool.branchsweep]
stale_days = 45
protect = ["wip/*"]
```

## Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | Success (or no cleanable branches when `--fail-on-cleanable` is used) |
| `1` | Cleanable branches found with `audit --fail-on-cleanable`, or one or more deletions failed during `clean --apply` |
| `2` | Git error, invalid path, or malformed configuration file |

## Development

```bash
ruff check src tests
ruff format --check src tests
mypy src
pytest --cov=branchsweep --cov-report=term-missing
```

## License

MIT License — see [LICENSE](LICENSE) for details.

# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-14

### Added
- Initial release of `branchsweep` zero-dependency CLI for Python 3.11+.
- `branchsweep audit`: local branch classification (`protected`, `merged`, `squash-merged`, `gone`, `stale`, `active`) with `--base`, `--stale-days`, `--protect`, `--format terminal|json|markdown`, `--no-color`, and `--fail-on-cleanable`.
- True Squash-and-Merge detection via Git plumbing (`merge-base`, `commit-tree`, `cherry`).
- `branchsweep clean`: dry-run-by-default safe branch cleanup with `--apply`, `--include-squash`, `--include-gone`, `--include-stale`, `--fetch-prune`, and protection rules.
- `branchsweep worktrees`: worktree health inspection (`ok`, `dirty`, `detached`, `missing`) and dry-run/applied `--prune`.
- `branchsweep workspace`: multi-repository health dashboard with `--depth`, `--dirty-only`, and `terminal`/`json`/`markdown` output.
- Configuration support via `.branchsweep.toml` and `[tool.branchsweep]` in `pyproject.toml`.
- Cross-platform Windows/macOS/Linux UTF-8 Git execution, `NO_COLOR`, TTY detection, and ASCII console fallback.

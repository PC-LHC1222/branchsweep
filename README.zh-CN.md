# branchsweep

[![CI](https://github.com/PC-LHC1222/branchsweep/actions/workflows/ci.yml/badge.svg)](https://github.com/PC-LHC1222/branchsweep/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0-brightgreen.svg)](#安装)

[English](README.md) | **简体中文**

零第三方运行时依赖的 Python 3.11+ 命令行工具，用于 **Git 分支治理**、**精准 Squash-and-Merge 合并检测**、**Worktree 清理** 以及 **多仓库工作区健康仪表盘**。

## 为什么选择 `branchsweep`？

在使用 GitHub / GitLab **Squash and Merge** 工作流的仓库中，普通的 `git branch --merged` 无法识别已被压缩合并的本地分支，导致本地残余分支越积越多。`branchsweep` 使用原生 Git 底层命令（`merge-base`、`commit-tree`、`cherry`）精准检测被 Squash 合并的分支，并结合 `[gone]` 远端消失分支检测、过期分支检测与自动保护规则，让分支清理既彻底又安全。

## 核心特性

- **精准 Squash-and-Merge 检测**：通过 `git merge-base` + `git commit-tree` + `git cherry` 检测已被 Squash 合并进主干的本地分支。
- **默认安全（Dry-Run）**：`branchsweep clean` 与 `worktrees --prune` 默认仅预览，不执行删除；只有显式传入 `--apply` 时才会执行。
- **内置分支保护**：默认保护 `main`、`master`、`develop`、`dev`、`staging`、`production`、`release/*`、基准分支、当前 `HEAD` 及任意活跃 worktree 检出的分支，同时支持 `--protect <glob>` 与配置文件自定义。
- **Worktree 健康检查与清理**：检测 `ok`、`dirty`、`detached`、`missing`（可清理）状态的 worktree，并支持安全清理失效记录。
- **多仓库工作区仪表盘**：按 `--depth N` 扫描工作区下所有 Git 仓库，汇总分支、脏文件/未跟踪文件数、远端领先/落后提交、stash 数量及可清理分支数。
- **友好适配 CI 与 Windows 终端**：支持 `terminal` / `json` / `markdown` 输出、`--fail-on-cleanable`、`NO_COLOR`、TTY 检测以及非 UTF-8 控制台的 ASCII 回退渲染。
- **零运行时依赖**：完全基于 Python 3.11+ 标准库构建。

## 安装

```bash
pip install branchsweep
```

本地开发安装：

```bash
git clone https://github.com/PC-LHC1222/branchsweep.git
cd branchsweep
pip install -e ".[dev]"
```

## 快速上手

### 1. 审计本地分支

```bash
branchsweep audit
branchsweep audit /path/to/repo --base main --stale-days 30
branchsweep audit --format markdown
branchsweep audit --format json --fail-on-cleanable
```

### 2. 安全清理分支（默认 Dry-Run）

```bash
# 预览已合并分支
branchsweep clean

# 先执行 git fetch --prune，再预览已合并 + Squash 合并 + 远端已删除分支
branchsweep clean --fetch-prune --include-squash --include-gone

# 确认后真正执行删除
branchsweep clean --fetch-prune --include-squash --include-gone --apply
```

### 3. 检查并清理 Worktree

```bash
branchsweep worktrees
branchsweep worktrees --prune          # 仅预览可清理项
branchsweep worktrees --prune --apply  # 执行清理
```

### 4. 多仓库工作区健康仪表盘

```bash
branchsweep workspace ~/projects
branchsweep workspace ~/projects --depth 3 --dirty-only
branchsweep workspace ~/projects --format markdown
```

## 配置文件

支持仓库或工作区根目录的 `.branchsweep.toml`，或 `pyproject.toml` 中的 `[tool.branchsweep]`：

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

## 开源协议

MIT License — 详见 [LICENSE](LICENSE)。

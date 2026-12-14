# Contributing to branchsweep

Thank you for your interest in contributing to `branchsweep`!

## Development Setup

Requirements:
- Python 3.11 or newer
- Git 2.25 or newer

```bash
git clone https://github.com/PC-LHC1222/branchsweep.git
cd branchsweep
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows PowerShell:
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

## Code Quality Checks

Before opening a pull request, please make sure all checks pass cleanly:

```bash
ruff check src tests
ruff format --check src tests
mypy src
pytest --cov=branchsweep --cov-report=term-missing
```

## Guidelines

- Keep runtime dependencies at **zero** (Python 3.11+ standard library only).
- Never use `shell=True` in `subprocess` calls.
- Write real-Git integration tests in `tests/` using `tmp_path`, always configuring local `user.name` and `user.email` inside test repositories so CI environments without global Git config pass reliably.
- Follow conventional commit messages (e.g., `feat:`, `fix:`, `docs:`, `test:`, `refactor:`).

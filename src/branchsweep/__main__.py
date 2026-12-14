"""Module entry point for `python -m branchsweep`."""

from __future__ import annotations

import sys

from branchsweep.cli import main

if __name__ == "__main__":
    sys.exit(main())

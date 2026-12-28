"""Module entry point for `python -m agents_vs_zombies`."""

from __future__ import annotations

import sys

from agents_vs_zombies.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

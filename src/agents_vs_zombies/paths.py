"""Repository path resolution helpers."""

from __future__ import annotations

from pathlib import Path


def _hits_worktree_boundary(current: Path) -> bool:
    # A `.git` file (not a directory) marks a git worktree checkout. Such a
    # checkout is an independent repository root, so the upward walk must stop
    # there instead of matching files from the enclosing primary checkout.
    return (current / ".git").is_file()


def find_repo_root(start: Path | None = None) -> Path:
    """Locate repository root by searching upward for pyproject.toml."""
    candidates: list[Path] = []
    if start is not None:
        candidates.append(start.resolve())
    else:
        candidates.append(Path.cwd().resolve())
        candidates.append(Path(__file__).resolve().parent)

    for base in candidates:
        for current in (base, *base.parents):
            if (current / "pyproject.toml").is_file():
                return current
            if _hits_worktree_boundary(current):
                break

    raise FileNotFoundError(
        f"Cannot locate pyproject.toml from {candidates[0]}"
    )

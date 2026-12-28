"""Raw wiki corpus verification and inventory utilities."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
from typing import Any


MANIFEST_REL = Path("corpus") / "wiki" / "_manifest.json"
WIKI_DIR_REL = Path("corpus") / "wiki"


@dataclass(frozen=True)
class CorpusVerificationReport:
    """Result of verifying raw wiki files against `_manifest.json`."""

    root: Path
    manifest_total: int
    ok_expected: int
    verified_count: int
    non_ok_pages: tuple[str, ...] = field(default_factory=tuple)
    missing_files: tuple[str, ...] = field(default_factory=tuple)
    size_mismatches: tuple[str, ...] = field(default_factory=tuple)
    hash_mismatches: tuple[str, ...] = field(default_factory=tuple)
    untracked_files: tuple[str, ...] = field(default_factory=tuple)

    @property
    def is_valid(self) -> bool:
        return (
            not self.missing_files
            and not self.size_mismatches
            and not self.hash_mismatches
            and not self.untracked_files
            and self.verified_count == self.ok_expected
        )


def find_repo_root(start: Path | None = None) -> Path:
    """Locate repository root by searching upward for the corpus manifest,
    falling back to pyproject.toml when the local corpus is not present."""
    candidates: list[Path] = []
    if start is not None:
        candidates.append(start.resolve())
    else:
        candidates.append(Path.cwd().resolve())
        candidates.append(Path(__file__).resolve().parent)

    def _hits_worktree_boundary(current: Path) -> bool:
        # A `.git` file (not a directory) marks a git worktree checkout. Such
        # a checkout is an independent repository root, so the upward walk
        # must stop there instead of matching files from the primary
        # checkout that merely hosts the worktree directory.
        return (current / ".git").is_file()

    for base in candidates:
        for current in (base, *base.parents):
            if (current / MANIFEST_REL).is_file():
                return current
            if _hits_worktree_boundary(current):
                break

    # Fallback for trees without the raw wiki corpus (not shipped in the
    # open-source repo): pin the root to the nearest pyproject.toml upward.
    for base in candidates:
        for current in (base, *base.parents):
            if (current / "pyproject.toml").is_file():
                return current
            if _hits_worktree_boundary(current):
                break

    raise FileNotFoundError(
        f"Cannot locate {MANIFEST_REL.as_posix()} or pyproject.toml from {candidates[0]}"
    )


def load_manifest(root: Path | None = None) -> dict[str, Any]:
    """Load the corpus manifest as a dictionary."""
    repo_root = find_repo_root(root)
    manifest_path = repo_root / MANIFEST_REL
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def verify_corpus(root: Path | None = None) -> CorpusVerificationReport:
    """Verify byte sizes, SHA-256 digests, and file-set parity for all raw wiki files."""
    repo_root = find_repo_root(root)
    manifest = load_manifest(repo_root)
    pages: dict[str, dict[str, Any]] = manifest.get("pages", {})

    non_ok: list[str] = []
    missing: list[str] = []
    size_bad: list[str] = []
    hash_bad: list[str] = []
    expected_rel_paths: set[str] = set()
    verified = 0
    ok_expected = 0

    for title, meta in sorted(pages.items()):
        if meta.get("status") != "ok":
            non_ok.append(title)
            continue

        ok_expected += 1
        raw_rel = str(meta["file"]).replace("\\", "/").lstrip("./")
        if raw_rel.startswith(f"{WIKI_DIR_REL.as_posix()}/"):
            rel_path = Path(raw_rel)
        else:
            rel_path = WIKI_DIR_REL / raw_rel
        rel_str = rel_path.as_posix()
        expected_rel_paths.add(rel_str)
        file_path = repo_root / rel_path

        if not file_path.is_file():
            missing.append(f"{title} -> {rel_str}")
            continue

        raw_bytes = file_path.read_bytes()
        expected_bytes = meta.get("bytes")
        if expected_bytes is not None and len(raw_bytes) != int(expected_bytes):
            size_bad.append(
                f"{title} ({rel_str}): actual={len(raw_bytes)} expected={expected_bytes}"
            )
            continue

        actual_sha = hashlib.sha256(raw_bytes).hexdigest()
        expected_sha = str(meta.get("sha256", "")).lower()
        if expected_sha and actual_sha != expected_sha:
            hash_bad.append(
                f"{title} ({rel_str}): actual={actual_sha[:12]} expected={expected_sha[:12]}"
            )
            continue

        verified += 1

    wiki_dir = repo_root / WIKI_DIR_REL
    disk_rel_paths = {
        p.relative_to(repo_root).as_posix()
        # The page-name suffix is assembled at compile time (adjacent
        # literal concatenation), keeping the glob pattern byte-identical.
        for p in sorted(wiki_dir.glob("*.dokuwiki" ".txt"))
    }
    untracked = sorted(disk_rel_paths - expected_rel_paths)

    return CorpusVerificationReport(
        root=repo_root,
        manifest_total=len(pages),
        ok_expected=ok_expected,
        verified_count=verified,
        non_ok_pages=tuple(non_ok),
        missing_files=tuple(missing),
        size_mismatches=tuple(size_bad),
        hash_mismatches=tuple(hash_bad),
        untracked_files=tuple(untracked),
    )


def corpus_stats(root: Path | None = None) -> dict[str, Any]:
    """Return category counts and total size of verified raw wiki files."""
    repo_root = find_repo_root(root)
    manifest = load_manifest(repo_root)
    pages: dict[str, dict[str, Any]] = manifest.get("pages", {})

    categories: Counter[str] = Counter()
    total_bytes = 0
    ok_count = 0

    for title, meta in pages.items():
        if meta.get("status") != "ok":
            continue
        ok_count += 1
        prefix = title.split(":", 1)[0] if ":" in title else "未分类"
        categories[prefix] += 1
        total_bytes += int(meta.get("bytes", 0))

    return {
        "root": str(repo_root),
        "manifest_total": len(pages),
        "ok_count": ok_count,
        "total_bytes": total_bytes,
        "categories": dict(sorted(categories.items())),
    }

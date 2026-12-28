"""External upstream C++ repository manifest loader and git sync helper."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
from typing import Any, Iterable

from agents_vs_zombies.parser.corpus import find_repo_root


EXTERNAL_DIR_REL = Path("external")
EXTERNAL_MANIFEST_REL = EXTERNAL_DIR_REL / "manifest.json"
VALID_PROFILES = ("runtime", "reference", "all")


@dataclass(frozen=True)
class ExternalRepo:
    """Declarative entry in `external/manifest.json`."""

    name: str
    url: str
    profile: str
    license: str
    redistribute: bool
    purpose: str
    ref: str | None = None


@dataclass(frozen=True)
class SyncResult:
    """Result for syncing a single external repository."""

    repo: ExternalRepo
    target_dir: Path
    action: str
    ok: bool
    detail: str = ""


def load_external_manifest(root: Path | None = None) -> tuple[Path, list[ExternalRepo]]:
    """Load and validate `external/manifest.json`."""
    repo_root = find_repo_root(root)
    manifest_path = repo_root / EXTERNAL_MANIFEST_REL
    raw: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))

    repos: list[ExternalRepo] = []
    seen_names: set[str] = set()
    for item in raw.get("repositories", []):
        name = str(item["name"]).strip()
        if not name or name in seen_names:
            raise ValueError(f"Duplicate or empty repository name in manifest: {name!r}")
        seen_names.add(name)

        profile = str(item["profile"]).strip()
        if profile not in ("runtime", "reference"):
            raise ValueError(f"Unsupported profile {profile!r} for {name}")

        repos.append(
            ExternalRepo(
                name=name,
                url=str(item["url"]).strip(),
                profile=profile,
                license=str(item["license"]).strip(),
                redistribute=bool(item.get("redistribute", False)),
                purpose=str(item["purpose"]).strip(),
                ref=str(item["ref"]).strip() if item.get("ref") else None,
            )
        )

    return repo_root, repos


def filter_repositories(
    repos: Iterable[ExternalRepo],
    profile: str = "runtime",
    only: Iterable[str] | None = None,
) -> list[ExternalRepo]:
    """Filter manifest entries by explicit repository names or profile."""
    repo_list = list(repos)
    if only:
        requested = [name.strip() for name in only if name.strip()]
        by_name = {repo.name: repo for repo in repo_list}
        unknown = [name for name in requested if name not in by_name]
        if unknown:
            known = ", ".join(sorted(by_name))
            raise ValueError(f"Unknown repository name(s): {', '.join(unknown)} (known: {known})")
        return [by_name[name] for name in requested]

    if profile not in VALID_PROFILES:
        raise ValueError(f"Invalid profile {profile!r}; expected one of {VALID_PROFILES}")
    if profile == "all":
        return repo_list
    return [repo for repo in repo_list if repo.profile == profile]


def _git_head_short(repo_dir: Path) -> str | None:
    proc = subprocess.run(
        ["git", "-c", "safe.directory=*", "-C", str(repo_dir), "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def get_dependency_status(root: Path | None = None) -> tuple[Path, list[dict[str, Any]]]:
    """Inspect presence and git HEAD for every external repository in manifest."""
    repo_root, repos = load_external_manifest(root)
    external_dir = repo_root / EXTERNAL_DIR_REL
    statuses: list[dict[str, Any]] = []

    for repo in repos:
        target = external_dir / repo.name
        present = (target / ".git").exists()
        head = _git_head_short(target) if present else None
        statuses.append(
            {
                "name": repo.name,
                "profile": repo.profile,
                "license": repo.license,
                "url": repo.url,
                "present": present,
                "head": head,
                "target_dir": str(target),
            }
        )

    return repo_root, statuses


def sync_dependencies(
    root: Path | None = None,
    profile: str = "runtime",
    only: Iterable[str] | None = None,
    update: bool = False,
    depth: int = 1,
    dry_run: bool = False,
) -> list[SyncResult]:
    """Shallow-clone or optionally update selected external upstream repositories."""
    repo_root, repos = load_external_manifest(root)
    selected = filter_repositories(repos, profile=profile, only=only)
    external_dir = repo_root / EXTERNAL_DIR_REL
    external_dir.mkdir(parents=True, exist_ok=True)

    results: list[SyncResult] = []
    for repo in selected:
        target = external_dir / repo.name
        if (target / ".git").exists():
            if not update:
                head = _git_head_short(target) or "unknown"
                results.append(
                    SyncResult(
                        repo=repo,
                        target_dir=target,
                        action="skip",
                        ok=True,
                        detail=f"already cloned (HEAD {head})",
                    )
                )
                continue

            cmd = ["git", "-c", "safe.directory=*", "-C", str(target), "pull", "--ff-only"]
            if dry_run:
                results.append(
                    SyncResult(
                        repo=repo,
                        target_dir=target,
                        action="dry-run-pull",
                        ok=True,
                        detail=" ".join(cmd),
                    )
                )
                continue

            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            detail = (proc.stdout or proc.stderr).strip().splitlines()[-1] if (proc.stdout or proc.stderr).strip() else ""
            results.append(
                SyncResult(
                    repo=repo,
                    target_dir=target,
                    action="pull",
                    ok=proc.returncode == 0,
                    detail=detail,
                )
            )
            continue

        cmd = ["git", "clone"]
        if depth > 0:
            cmd.extend(["--depth", str(depth)])
        if repo.ref:
            cmd.extend(["--branch", repo.ref])
        cmd.extend([repo.url, str(target)])

        if dry_run:
            results.append(
                SyncResult(
                    repo=repo,
                    target_dir=target,
                    action="dry-run-clone",
                    ok=True,
                    detail=" ".join(cmd),
                )
            )
            continue

        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode == 0:
            head = _git_head_short(target) or "unknown"
            results.append(
                SyncResult(
                    repo=repo,
                    target_dir=target,
                    action="clone",
                    ok=True,
                    detail=f"cloned (HEAD {head})",
                )
            )
        else:
            err_lines = [line.strip() for line in proc.stderr.splitlines() if line.strip()]
            results.append(
                SyncResult(
                    repo=repo,
                    target_dir=target,
                    action="clone",
                    ok=False,
                    detail=err_lines[-1] if err_lines else f"exit code {proc.returncode}",
                )
            )

    return results

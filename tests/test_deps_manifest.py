"""Offline unit tests for external dependency manifest and CLI dry-run."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from agents_vs_zombies.cli import main as cli_main  # noqa: E402
from agents_vs_zombies.deps import filter_repositories, load_external_manifest  # noqa: E402


class TestExternalDepsManifest(unittest.TestCase):
    def test_manifest_contains_expected_repos_and_no_redistribution(self) -> None:
        root, repos = load_external_manifest(REPO_ROOT)
        self.assertEqual(root, REPO_ROOT)
        names = [r.name for r in repos]
        self.assertEqual(
            names,
            [
                "AsmVsZombies",
                "pvztoolkit",
                "AvZScript",
                "PlantsVsZombies-decompilation",
            ],
        )
        for repo in repos:
            self.assertFalse(repo.redistribute)
            self.assertTrue(repo.url.startswith("https://github.com/"))

    def test_profile_and_only_filtering(self) -> None:
        _, repos = load_external_manifest(REPO_ROOT)
        runtime_names = [r.name for r in filter_repositories(repos, profile="runtime")]
        self.assertEqual(runtime_names, ["AsmVsZombies", "pvztoolkit"])

        ref_names = [r.name for r in filter_repositories(repos, profile="reference")]
        self.assertEqual(ref_names, ["AvZScript", "PlantsVsZombies-decompilation"])

        all_names = [r.name for r in filter_repositories(repos, profile="all")]
        self.assertEqual(len(all_names), 4)

        only_names = [r.name for r in filter_repositories(repos, only=["pvztoolkit"])]
        self.assertEqual(only_names, ["pvztoolkit"])

        with self.assertRaises(ValueError):
            filter_repositories(repos, only=["nonexistent"])

    def test_cli_deps_status_and_dry_run(self) -> None:
        self.assertEqual(cli_main(["deps", "status", "--root", str(REPO_ROOT)]), 0)
        self.assertEqual(
            cli_main(["deps", "sync", "--profile", "all", "--dry-run", "--root", str(REPO_ROOT)]),
            0,
        )


if __name__ == "__main__":
    unittest.main()

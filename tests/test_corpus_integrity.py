"""Offline integrity tests for migrated raw wiki corpus and CLI entry points."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from agents_vs_zombies.cli import main as cli_main  # noqa: E402
from agents_vs_zombies.parser.corpus import corpus_stats, verify_corpus  # noqa: E402


class TestCorpusIntegrity(unittest.TestCase):
    def setUp(self) -> None:
        if not (REPO_ROOT / "corpus" / "wiki" / "_manifest.json").is_file():
            self.skipTest("local raw wiki corpus not present")

    def test_raw_wiki_manifest_and_hashes(self) -> None:
        report = verify_corpus(REPO_ROOT)
        self.assertTrue(
            report.is_valid,
            msg=(
                f"missing={report.missing_files}, "
                f"size_mismatches={report.size_mismatches}, "
                f"hash_mismatches={report.hash_mismatches}, "
                f"untracked={report.untracked_files}"
            ),
        )
        self.assertEqual(report.ok_expected, 123)
        self.assertEqual(report.verified_count, 123)

    def test_corpus_categories(self) -> None:
        stats = corpus_stats(REPO_ROOT)
        self.assertEqual(stats["ok_count"], 123)
        self.assertEqual(stats["categories"].get("技术"), 7)
        self.assertEqual(stats["categories"].get("攻略"), 27)
        self.assertEqual(stats["categories"].get("阵型"), 89)

    def test_cli_verify_and_stats(self) -> None:
        self.assertEqual(cli_main(["corpus", "verify", "--root", str(REPO_ROOT)]), 0)
        self.assertEqual(cli_main(["corpus", "stats", "--root", str(REPO_ROOT)]), 0)


if __name__ == "__main__":
    unittest.main()

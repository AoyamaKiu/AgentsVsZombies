"""Offline checks for analytical HP chunks and wave-scoped output."""
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from agents_vs_zombies.cli import main
from agents_vs_zombies.compiler import (
    AnalyticalChunk, WavePlan, build_analytical_chunks, check_plan, format_chunks_zh,
    format_report, format_summary_zh,
)


def example(name):
    path = ROOT / "examples" / f"{name}.pvzt"
    return check_plan(WavePlan.from_pvzt(path.read_text(encoding="utf-8")))


REAR = """lineup: 0,2a 2 2 1 0,2a 2 4 1 0,2f 1 5 1 0
len: 800
zombies: giga,digger
w1~2
PP 280 @ 22 8.8
P 460 @ 2 7
"""

AIR = """lineup: 0,2a 2 2 1 0,2a 2 4 1 0,2f 1 5 1 0
len: 601
zombies: giga,digger
w1
PP 450 @ 22 8.8
w2 zombies none
P 25 @ 2 6
"""

CYCLE = """lineup: 0,2f 1 5 1 0,2f 6 5 1 0
len: 750
w1~20 cycle
I* 100 @ 1 1
PP 550 @ 25 8.8
---
I* 100 @ 1 2
PP 550 @ 25 8.8
"""


class ChunkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pe10 = example("pe10")
        cls.pe24 = example("pe24")
        cls.cycle = check_plan(WavePlan.from_pvzt(CYCLE))
        cls.rear = check_plan(WavePlan.from_pvzt(REAR))
        cls.air = check_plan(WavePlan.from_pvzt(AIR))

    def test_partition_and_order(self):
        for report in (self.pe10, self.pe24, self.cycle, self.rear, self.air):
            for wave in report.waves:
                n = wave["wave"]
                for snap in wave["snapshots"]:
                    expected = Counter(
                        (int(row), name.split("_")[0], n - p.get("from_wave", n), tuple(p["x"]))
                        for row, enemies in snap["rows"].items() for name, p in enemies.items())
                    expected.update((g["row"], g["name"], n - g["from_wave"], tuple(g["x"]))
                                    for g in snap["carry"])
                    for enabled in (False, True):
                        chunks, hidden = build_analytical_chunks(report, wave, snap, filter_rear=enabled)
                        self.assertTrue(all(isinstance(c, AnalyticalChunk) for c in chunks))
                        members = [m for c in chunks for m in c.members]
                        self.assertEqual(len(members) + len(hidden), expected.total())
                        self.assertEqual(Counter((m.row, m.name, m.age, m.x) for m in members + hidden),
                                         expected)
                        if not enabled:
                            self.assertFalse(hidden)
                        keys = [(c.rows[0], c.x_left, -c.hp_max) for c in chunks]
                        self.assertEqual(keys, sorted(keys))

    def test_size_encoding_and_schema(self):
        for report in (self.pe10, self.pe24, self.cycle):
            original = report.to_json()
            detail = format_report(report)
            compact = format_chunks_zh(report)
            scoped = format_chunks_zh(report, {9, 19, 20})
            self.assertLess(len(compact), len(detail) * .4)
            self.assertLess(len(scoped), len(compact))
            for text in (compact, scoped, detail, format_summary_zh(report)):
                self.assertEqual(text.encode("gbk").decode("gbk"), text)
                self.assertNotIn(str(ROOT), text)
                self.assertNotRegex(text, r"[A-Za-z]:[\\/]|[\U00010000-\U0010ffff]")
            self.assertEqual(report.to_json(), original)
            self.assertEqual(set(report.to_dict()), {
                "scene", "cob_count", "duration_cs", "repeat", "winter_rows", "sun_start",
                "sun_spent", "cob_reuse_margin", "errors", "warnings", "advisories", "waves",
                "cob_timeline", "card_ledger", "transition_cs", "sun_balance",
            })

    def test_wave_profiles_and_digest(self):
        text = format_chunks_zh(self.pe10)
        self.assertIn("### w1~8,11~18（同构 16 波，len 750 cs）", text)
        self.assertIn("w2~9,12~19+550 SMASH_LINE w(k-1)→wk", text)
        self.assertIn("w-1 @w2~8,12~18", text)
        self.assertIn("触砸炮线", text)
        self.assertIn("+275 cs @w6+550", text)
        self.assertIn("收尾余 0~6000 HP", text)
        self.assertIn("已滤: 后场全覆 digger(r1,2,5,6)", text)
        for group in ("r1,2", "r3,4", "r5,6"):
            self.assertIn(f"| {group} |", text)
        first = format_chunks_zh(self.pe10, {1})
        self.assertNotIn("w-1", first)
        self.assertNotIn("#### +750 cs end", first)
        self.assertIn("#### +750 cs end", format_chunks_zh(self.pe10, {2}))
        text = format_chunks_zh(self.pe24)
        self.assertIn("### w1~7%3,11~17%3", text)
        self.assertIn("### w2~8%3,12%3", text)
        self.assertIn("### w3,6,13,16", text)
        self.assertIn("破土 rise=", text)
        self.assertIn("高空 h=", text)
        self.assertIn("coffee 6 次/1 槽", text)
        self.assertEqual(text.count("- coffee "), 1)
        self.assertIn("### w3~8,11~18", format_chunks_zh(self.cycle))

    def test_hp_and_special_cohorts(self):
        wave = self.pe24.waves[3]
        chunks, _ = build_analytical_chunks(self.pe24, wave, wave["snapshots"][0])
        lane = [c for c in chunks if 1 in c.rows]
        self.assertTrue(any({m.name for m in c.members} == {"dancing", "pole", "digger"}
                            and (c.hp_min, c.hp_max) == (370, 500) for c in lane))
        for name, hp in (("garg", 3000), ("giga", 6000)):
            chunk, = [c for c in lane if any(m.name == name and not m.carry for m in c.members)]
            self.assertEqual((chunk.hp_min, chunk.hp_max), (hp, hp))
            self.assertTrue(all(m.name == name and not m.carry for m in chunk.members))
        carry, = [c for c in lane if c.members[0].carry]
        self.assertEqual((carry.hp_min, carry.hp_max), (600, 4200))
        self.assertTrue(all(m.carry for m in carry.members))
        rising, = [c for c in lane if c.members[0].rise_px > 0]
        self.assertTrue(all(m.name == "backup" for m in rising.members))
        self.assertNotIn("#2 miss", next(line for line in format_chunks_zh(self.pe24, {4}).splitlines()
                                         if "| r1,2 | giga | w-1" in line))

    def test_spatial_boundary_and_blast_status(self):
        # Synthetic intervals exercise the diagnostic gap policy independently of movement.
        wave = self.pe10.waves[0]
        for gap, status, count in [(120, "full", 1), (121, "full", 2), (120, "miss", 2)]:
            row = {"pole": dict(x=[1, 10], col=[0, 1]),
                   "dancing": dict(x=[10+gap, 200], col=[2, 3])}
            checks = [dict(row=1, name="pole", status="full"), dict(row=1, name="dancing", status=status)]
            snap = dict(t=1, events=["cob"], rows={"1": row}, carry=[],
                        coverage=[dict(op="cob", row=1, col=1, checks=checks)])
            chunks, _ = build_analytical_chunks(self.pe10, wave, snap)
            self.assertEqual(len(chunks), count)

    def test_rear_filter_and_air_exception(self):
        self.assertEqual(set(self.rear.rear_covered[1]), {"digger", "imp"})
        wave = self.rear.waves[0]
        _, air, end = wave["snapshots"]
        chunks, hidden = build_analytical_chunks(self.rear, wave, air)
        self.assertEqual({m.name for m in hidden}, {"digger"})
        self.assertTrue(any(m.name == "imp" and m.row == 1 and m.altitude > 0
                            for c in chunks for m in c.members))
        chunks, hidden = build_analytical_chunks(self.rear, wave, end)
        self.assertEqual([(m.row, m.name) for m in hidden if m.name == "imp"], [(1, "imp")])
        self.assertTrue(any(m.row == 2 and m.name == "imp" for c in chunks for m in c.members))
        self.assertIn("imp(r1)，共 5 条", format_chunks_zh(self.rear))
        text = format_chunks_zh(self.air, {2})
        self.assertIn("| imp | w-1 |", text)
        self.assertIn("高空 h=", text)
        self.assertIn("| giga | w-1 | 2400 |", text)


class CliTests(unittest.TestCase):
    def run_cli(self, *args, path=ROOT / "examples" / "pe10.pvzt", expected=0):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            self.assertEqual(main(["check-plan", str(path), *args]), expected, err.getvalue())
        return out.getvalue().rstrip("\n")

    def test_selectors(self):
        report = example("pe10")
        self.assertIn("--chunks --waves <selector>", self.run_cli())
        for selector, waves in [("9,19,20", {9, 19, 20}), ("w9,19", {9, 19}),
                                ("w4~8", set(range(4, 9))), ("4-8", set(range(4, 9))),
                                ("1%4", {1, 5, 9, 13, 17}),
                                ("1~8,11~18", set(range(1, 9)) | set(range(11, 19)))]:
            expected = format_chunks_zh(report, waves)
            self.assertEqual(self.run_cli("--waves", selector), expected)
            self.assertEqual(self.run_cli("--chunks", "--waves", selector), expected)
        detail = self.run_cli("--detail", "--waves", "2")
        self.assertIn("w2 start=750", detail)
        self.assertIn("w1 r1 giga x=", detail)
        self.assertIn("HP=4200..6000", detail)
        self.assertNotIn("w1 start=", detail)
        self.assertNotIn("w1 (", detail)
        self.assertNotIn("w10 cherry", detail)
        self.assertNotIn("FLAG_SHIFT", detail)
        self.assertEqual(self.run_cli("--detail"), format_report(report))
        self.assertEqual(json.loads(self.run_cli("--json", "--waves", "2")), json.loads(report.to_json()))

    def test_invalid_and_unfiltered(self):
        for selector in ("", "w", "1%0", "1,,2", "8-4", "0", "21", "1,1", "3~x"):
            self.assertEqual(self.run_cli("--waves", selector, expected=2), "")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "两波.pvzt"
            path.write_text(REAR + "# omitted-comment\n", encoding="utf-8")
            self.run_cli("--waves", "3", path=path, expected=2)
            compact = self.run_cli("--chunks", path=path, expected=1)
            self.assertIn("已滤", compact)
            full = self.run_cli("--waves", "1", "--no-filter", path=path, expected=1)
            self.assertNotIn("已滤", full)
            self.assertIn("| digger |", full)
            self.assertNotIn("omitted-comment", full)
            self.assertNotIn(path.name, full)

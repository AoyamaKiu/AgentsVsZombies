"""Atomic CLI results must agree with the analytical plan checker."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agents_vs_zombies.cli import main
from agents_vs_zombies.compiler import WavePlan, check_plan, physics as p
from agents_vs_zombies.compiler.ir import ENEMIES


class CalcCase(unittest.TestCase):
    def calc(self, command, *, error=False, text=False):
        args = ["calc", *command.split()]
        if not text:
            args.insert(2, "--json")
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                status = main(args)
            except SystemExit as exc:
                status = exc.code
        self.assertEqual(status, 2 if error else 0, (command, err.getvalue()))
        for stream in (out, err):
            self.assertFalse(any(ord(ch) >= 0x1F000 for ch in stream.getvalue()))
            self.assertNotIn("dev" + "_notes", stream.getvalue())
            self.assertNotRegex(stream.getvalue(), r"(?i)\b[a-z]:[\\/]|/(?:home|users|mnt|tmp)/")
        if error:
            self.assertTrue(err.getvalue())
            self.assertFalse(out.getvalue())
            return err.getvalue()
        self.assertFalse(err.getvalue())
        return out.getvalue() if text else json.loads(out.getvalue())


class ChunkTests(CalcCase):
    def samples(self, command):
        return self.calc("hp-chunk " + command)["samples"]

    def test_positions(self):
        for name in (*ENEMIES, "backup"):
            for flag in (False, True):
                result = self.samples(name + " 550.5" + (" --flag" if flag else ""))[0]
                x = p.position(name, 10 if flag else 1, 550.5)
                self.assertEqual(result["x"], list(map(int, x)))
                self.assertEqual(result["col"], [round(v / 80, 3) for v in x])
                self.assertNotIn("status", result)
                self.assertNotIn("remaining_hp", result)
        self.assertEqual(self.samples("红眼 550"), self.samples("giga 550"))
        self.assertEqual(self.samples("冰车 550"), self.samples("zomboni 550"))
        self.assertEqual(self.samples("白眼 550"), self.samples("garg 550"))

    def test_freeze_windows(self):
        times = [0, 199, 200, 550, 600, 900, 2600]
        rows = self.samples("giga 0 199 200 550 600 900 2600 --snow --ice 200 600")
        self.assertEqual([r["t"] for r in rows], times)
        for t, row in zip(times, rows, strict=True):
            hits = tuple(hit for hit in (200, 600) if hit <= t)
            self.assertEqual(row["W_fast"], p.walk_time(t, True, hits, False))
            self.assertEqual(row["W_slow"], p.walk_time(t, True, hits, True))
            self.assertEqual(row["x"], list(map(int, p.position("giga", 1, t, True, hits))))
        self.assertEqual(rows[1]["state_slow"], "slowed")
        self.assertEqual(rows[2]["state_fast"], "frozen")
        self.assertEqual(rows[3]["state_fast"], "slowed")
        self.assertEqual(rows[3]["state_slow"], "frozen")
        self.assertEqual(rows[4]["state_fast"], "frozen")
        self.assertEqual(rows[-1]["state_fast"], "normal")
        self.assertEqual(self.samples("--ice 600 200 --snow giga 550"), [rows[3]])
        self.assertEqual(self.samples("--snow --ice 200 600 -- giga 550"), [rows[3]])
        self.assertEqual(self.samples("giga 550 --ice 200 --snow --ice 600"), [rows[3]])

    def test_immune_and_rising(self):
        for name in ("zomboni", "digger"):
            self.assertEqual(self.samples(name + " 550 --snow --ice 200"), self.samples(name + " 550"))
        early, rising, late = self.samples("backup 200 430.5 550 --aim 8")
        self.assertIsNone(early["rise_px"])
        self.assertIsNone(early["margin_px"])
        self.assertEqual(early["status"], "miss")
        self.assertIsInstance(rising["rise_px"], int)
        self.assertIsInstance(rising["margin_px"], int)
        self.assertEqual(late["rise_px"], 0)

    def test_match_check_plan(self):
        statuses = set()
        for scene, code in (("PE", "2"), ("RE", "4")):
            for aim in (2, 8.2, 9):
                plan = WavePlan.from_pvzt(f"""lineup: {code},2f 1 1 0 0
len: 2500
zombies: giga football
w10
P 550 @ 2 {aim}
P 900 @ 2 {aim}
P 1700 @ 2 {aim}""")
                snapshots = check_plan(plan).waves[0]["snapshots"]
                for name in ("giga", "football"):
                    rows = self.samples(f"{name} 550 900 1700 --flag --scene {scene} --aim {aim}")
                    for row in rows:
                        snap = next(s for s in snapshots if s["t"] == row["t"])
                        point = snap["rows"]["2"][name]
                        self.assertEqual((row["x"], row["col"]), (point["x"], point["col"]))
                        checks = snap["coverage"][0]["checks"]
                        status = next(c["status"] for c in checks if c["row"] == 2 and c["name"] == name)
                        self.assertEqual(row["status"], status)
                        self.assertEqual(row["margin_px"] >= 0, status == "full")
                        statuses.add(status)
        self.assertEqual(statuses, {"full", "partial", "miss"})

    def test_margin_and_text(self):
        partial, full = self.samples("giga 550 900 --aim 8.2")
        self.assertEqual(partial["margin_px"], -12)
        self.assertEqual(full["margin_px"], 27)
        text = self.calc("hp-chunk giga 550 900 --aim 8.2 --ash 2", text=True)
        for term in ("partial", "full", "-12 px", "+27 px", "2400", "投鬼", "W_fast", "W_slow"):
            self.assertIn(term, text)

    def test_throw(self):
        for name, half in (("giga", 3000), ("garg", 1500)):
            self.assertFalse(self.samples(f"{name} 550 --dmg {half}")[0]["can_throw"])
            early, mixed, late = self.samples(f"{name} 550 1700 5000 --dmg {half+1}")
            self.assertEqual(early["remaining_hp"], half - 1)
            self.assertTrue(early["all_in_throw_range"])
            self.assertTrue(mixed["can_throw"])
            self.assertFalse(mixed["all_in_throw_range"])
            self.assertFalse(late["can_throw"])
            self.assertFalse(self.samples(f"{name} 550 --ash 4")[0]["can_throw"])
        self.assertEqual(self.samples("giga 550 --ash 1 --dmg 200")[0]["remaining_hp"], 4000)
        self.assertEqual(self.samples("football 550 --dmg 100")[0]["remaining_hp"], 1570)
        self.assertEqual(self.samples("garg 550 --ash 2")[0]["remaining_hp"], 0)

    def test_errors(self):
        for cmd in ("imp 1", "unknown 550", "sunflower 550", "giga -1", "giga nan", "giga inf",
                    "giga", "giga 1 --ice -5", "giga 1 --ash -1", "giga 1 --dmg -1",
                    "giga 1 --scene zz", "giga 1 --aim 10", "giga 1 --aim nan"):
            self.calc("hp-chunk " + cmd, error=True)


class CobTests(CalcCase):
    def test_flat(self):
        for scene in ("de", "NE", "PE", "fe"):
            row = self.calc(f"cob --scene {scene} --fire -10")
            self.assertEqual(row["hit"], 363)
            self.assertEqual(row["empty_lane_delay_cs"], 3)
        self.assertIn("+3 cs", self.calc("cob --scene DE --hit 550", text=True))

    def test_pool(self):
        for scene in ("pe", "FE"):
            for row in (3, 4):
                cmd = f"cob --scene {scene} --row {row}"
                result = self.calc(cmd + " --fire 172")
                self.assertEqual(result["hit"], 550)
                self.assertEqual(result["empty_lane_delay_cs"], 0)
                self.assertEqual(self.calc(cmd + " --hit 550"), result)

    def test_roof(self):
        for scene in ("RE", "me"):
            for tail in (1, 5, 8):
                cmd = f"cob --scene {scene} --tail {tail} --aim 6.25"
                row = self.calc(cmd + " --hit 550")
                self.assertEqual(row["flight_cs"], p.flight_cs(scene.upper(), 1, 6.25, tail))
                self.assertEqual(row["reserve_at"], 163)
                self.assertEqual(self.calc(cmd + f" --fire {row['fire']}"), row)
        self.assertIn("387 cs", self.calc("cob --scene RE --tail 5 --hit 550", text=True))

    def test_invalid_args(self):
        for args in ("--scene PE", "--fire 100", "--scene ME --fire 1",
                     "--scene XX --fire 1", "--scene DE --row 6 --hit 50",
                     "--scene PE --row 0 --hit 1", "--scene PE --fire 1 --hit 2",
                     "--scene RE --tail 9 --fire 10", "--scene RE --tail 1 --aim 0 --hit 1"):
            self.calc("cob " + args, error=True)

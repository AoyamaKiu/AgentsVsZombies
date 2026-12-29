"""Offline conservation, syntax and CLI coverage for effect-time tracks."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from agents_vs_zombies.cli import main
from agents_vs_zombies.compiler import WavePlan, check_plan, dump_pvzt, parse_pvzt

EXAMPLES = ROOT / "examples"
HEADER = "lineup: 0\nlen: 750\n"


class TrackTests(unittest.TestCase):
    def round_trip(self, text):
        plan = parse_pvzt(text)
        track = dump_pvzt(plan)
        self.assertEqual(WavePlan.from_pvzt(track), plan)
        self.assertEqual(dump_pvzt(parse_pvzt(track)), track)
        self.assertEqual(WavePlan.from_dict(plan.to_dict()), plan)
        self.assertEqual(WavePlan.from_text(json.dumps(plan.to_dict())), plan)
        return plan

    def test_examples(self):
        for name in ("pe10", "pe24"):
            with self.subTest(name=name):
                raw = (EXAMPLES / f"{name}.json").read_text(encoding="utf-8")
                track = (EXAMPLES / f"{name}.pvzt").read_text(encoding="utf-8")
                original = WavePlan.from_text(" \n" + raw)
                converted = self.round_trip(track)
                self.assertEqual(original, converted)
                self.assertEqual(check_plan(original).to_dict(), check_plan(converted).to_dict())
                self.assertEqual(dump_pvzt(original), track)
                self.assertLess(len(track), len(raw) / 2)
                self.assertEqual(track.count("len:"), 1)
        self.assertIn("w1~8,11~18\n", (EXAMPLES / "pe10.pvzt").read_text(encoding="utf-8"))
        self.assertIn("%3", track)
        self.assertIn("PP 295 @ 2525 8.8", track)

    def test_headers_and_punctuation(self):
        plan = self.round_trip("""＃ 注释
scene： PE
lineup： 0，2f 1 5 1 0
wavelength: 7.506s
game_speed: 2.5
slots: puff=2，ice=2 coffee=3
sun: 0
zombies: none
repeat: true
timing: effect
rhythm: P6
dialect: standard
cards: ice
protect: 12
W1～2， 3
PP 100 ＠ 25 8.8 ＆ I*； A +10 2 7 ＃ 同刻存冰
""")
        self.assertEqual(plan.lineup.scene, "PE")
        self.assertEqual(plan.game_speed, 2.5)
        self.assertEqual(plan.slots, {"puff": 2, "ice": 2, "coffee": 3})
        self.assertEqual(plan.sun, 0)
        self.assertTrue(plan.repeat)
        self.assertEqual(len(plan.waves), 3)
        wave = plan.waves[-1]
        self.assertEqual((wave.wavelength, wave.zombies), (751, ()))
        self.assertEqual([o.t for o in wave.ops], [100, 100, 100, 110])
        self.assertTrue(wave.ops[2].stored)

    def test_strides_and_fragments(self):
        plan = self.round_trip(HEADER + """w1%4
I 1
w2~20%4
I 2
w3-20%4
I 3
w4%4
I 4
""")
        self.assertEqual([w.ops[0].t for w in plan.waves], [1, 2, 3, 4] * 5)
        self.assertIn("w1%4\n", dump_pvzt(plan))
        plan = self.round_trip(HEADER + "w1~8,11~18\nI 1\nw9-10\n")
        self.assertEqual([w.wave for w in plan.waves if not w.ops], [9, 10])

    def test_cycle_steps(self):
        plan = self.round_trip(HEADER + """zombies: pole, giga garg
repeat: false
w4~8 cycle len 800 zombies football
P 50 2 9
---
I 10; I +5
step len 9s zombies []
I* 20
w9
""")
        self.assertFalse(plan.repeat)
        self.assertEqual([w.wavelength for w in plan.waves], [800, 800, 900, 800, 800, 750])
        self.assertEqual([[o.t for o in w.ops] for w in plan.waves], [[50], [10, 15], [20], [50], [10, 15], []])
        self.assertEqual(plan.waves[0].zombies, ("football",))
        self.assertEqual(plan.waves[2].zombies, ())
        self.assertEqual(plan.waves[-1].zombies, ("pole", "giga", "garg"))

    def test_shots_and_cleanup(self):
        wave, = self.round_trip(HEADER + """w1
P 1 1 8 & PP 2525 8 & D 2 @ 3 8 & DD @ 25 9
B +1 4 9; BB +1 16 8; S +1 2 9; SS +1 1256 8.6
E 10 5 9 & EE @ 25 8.5
E[ADIGGER_ZOMBIE] 12 1 9 & EE[digger, imp] 25 8
""").waves
        self.assertEqual([o.row for o in wave.ops if o.op == "cob"],
                         [1, 2, 5, 2, 5, 3, 2, 5, 4, 1, 6, 2, 1, 2, 5, 6])
        self.assertEqual([o.t for o in wave.ops[:9]], [1] * 5 + [2] * 3 + [3])
        self.assertTrue(all(o.op == "ending_cleanup" for o in wave.ops[-6:]))
        self.assertEqual(wave.ops[-3].targets, ("ADIGGER_ZOMBIE",))
        self.assertEqual(wave.ops[-1].targets, ("digger", "imp"))

    def test_ice_coral_and_ash(self):
        wave, = self.round_trip(HEADER + """w1
I 0 & I & I* & I 1 2 8 & I* 3 9
CORAL 2 & CORAL:cob @ 4 7.5875 & CORAL* 3 8
A 3 1 9; N +1 2 9; J +1 3 9; A' +1 4 9
""").waves
        self.assertEqual([o.stored for o in wave.ops[:5]], [False, False, True, False, True])
        self.assertEqual([o.card for o in wave.ops[5:8]], ["ice", "cob", "ice"])
        self.assertEqual(wave.ops[6].col, 7.5875)
        self.assertTrue(wave.ops[7].stored)
        self.assertEqual([o.op for o in wave.ops[-4:]], ["cherry", "doom", "jalapeno", "jalapeno"])

    def test_fodder_windows_and_shovels(self):
        wave, = self.round_trip(HEADER + """w1
C 500~620 25 8 & W! @ 6 8; C! +10 5 9
c +10 1 8; C:tall_nut! 530~640 1 7; W 540 1 9
X 650 5 9; X:tall_nut +1 1 7; SHOVEL:pot +1 1 9; SHOVEL +1 2 8
C:sun_shroom 700 1 8 & C:lily 3 7 & C:pot 2 9 & C:tall_nut 6 9
""").waves
        self.assertEqual([o.t for o in wave.ops[:5]], [500, 500, 500, 510, 520])
        self.assertEqual([o.card for o in wave.ops[:7]], ["puff", "puff", "squash", "puff",
                                                           "puff", "tall_nut", "squash"])
        self.assertEqual([o.passive for o in wave.ops[:7]], [True, True, False, False, True, False, True])
        self.assertEqual([(o.t, o.card, o.row, o.col) for o in wave.ops if o.op == "shovel"],
                         [(620, "puff", 2, 8), (620, "puff", 5, 8), (640, "tall_nut", 1, 7),
                          (650, "puff", 5, 9), (651, "tall_nut", 1, 7), (652, "pot", 1, 9),
                          (653, "puff", 2, 8)])

    def test_line_errors(self):
        for body, line in [
            ("timing: operation\nw1", 3), ("unknown: abc\nw1", 3), ("len: 2\nw1", 3),
            ("slots: puff=0\nw1", 3), ("speed: nan\nw1", 3), ("scene: DE\nw1", 3),
            ("w1\nPP 100 2 8", 4), ("w1\nEE 100 @ 1 8", 4), ("w1\nP 1 7 9\nI 1", 4),
            ("w1\n# comment\nA 1 2 8.5\nw2", 5), ("w1\nP 1 2 10", 4),
            ("w1\nw1\nI 2", 4), ("w1~3 cycle", 3), ("w1~3 cycle\n---", 4),
            ("w1\nstep", 4), ("w1~2 cycle\nI 0\n---\nI +1", 6), ("w1\nI +1", 4),
            ("w1\nI 10; P 25 8", 4), ("w1\nI 10 &", 4), ("w1\nP 1~2 2 9", 4),
            ("w1\nC 5~2 2 9", 4), ("w1\nC:typo 1 2 9", 4), ("w1\nI 751", 4),
            ("w1%0", 3), ("w21", 3), ("w3~1", 3), ("w1,3", 3),
        ]:
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, f"line {line}:"):
                parse_pvzt(HEADER + body)


class PlanCliTests(unittest.TestCase):
    def invoke(self, *args, status=0):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            self.assertEqual(main(list(map(str, args))), status, err.getvalue())
        if status == 2:
            self.assertEqual(out.getvalue(), "")
        return out.getvalue(), err.getvalue()

    def test_check_and_convert(self):
        src = EXAMPLES / "pe10.json"
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "计划" / "双炮.PVZT"
            self.invoke("plan", "convert", src, "--output", dst)
            self.assertEqual(dst.read_text(encoding="utf-8"),
                             (EXAMPLES / "pe10.pvzt").read_text(encoding="utf-8"))
            self.assertEqual(self.invoke("check-plan", src, "--json"),
                             self.invoke("check-plan", dst, "--json"))
            raw, _ = self.invoke("plan", "convert", dst)
            self.assertEqual(WavePlan.from_json(raw), WavePlan.from_json(src.read_text(encoding="utf-8")))
            before = dst.read_bytes()
            _, err = self.invoke("plan", "convert", dst, "--output", dst, status=2)
            self.assertIn("overwrite", err)
            self.assertEqual(dst.read_bytes(), before)

    def test_detection_and_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "计划"
            path.write_text("lineup: invalid\nw1 len 500\nI 100\n", encoding="utf-8-sig")
            args = ["plan", "convert", path, "--lineup", "2"]
            raw, _ = self.invoke(*args)
            self.assertEqual(json.loads(raw)["scene"], "DE")
            track, _ = self.invoke(*args, "--to", "pvzt")
            path.write_text(" \n" + raw, encoding="utf-8")
            self.assertEqual(self.invoke("plan", "convert", path)[0], track)
            wrong = path.with_suffix(".json")
            wrong.write_text(track, encoding="utf-8")
            self.invoke("check-plan", wrong, status=2)
            self.invoke("plan", "convert", wrong, status=2)

    def test_conservation_before_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "existing.pvzt"
            dst.write_text("keep", encoding="utf-8")
            with patch("agents_vs_zombies.compiler.dump_pvzt", return_value=HEADER + "w1"):
                args = ["plan", "convert", EXAMPLES / "pe24.json", "--to", "pvzt"]
                _, err = self.invoke(*args, "--output", dst, status=2)
                self.assertIn("round-trip", err)
                self.assertEqual(dst.read_text(encoding="utf-8"), "keep")
                self.invoke(*args, status=2)

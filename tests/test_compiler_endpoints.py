"""Offline pressure, coverage, conservation and calibration regressions."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from agents_vs_zombies.cli import main
from agents_vs_zombies.compiler import WavePlan, check_plan, dump_pvzt, format_report, format_summary_zh
from agents_vs_zombies.compiler import physics as p

ONE = "0,2f 1 5 1 0"


def plan(track, lineup=ONE):
    return WavePlan.from_pvzt(f"lineup: {lineup}\n" + track)


def codes(items):
    return {a["code"] for a in items}


class BoundTests(unittest.TestCase):
    def test_explicit_bounds_and_temp_stock(self):
        source = plan("""len: 1200
len_min: 7s
temp_ice: 2
w1~3 cycle len_max 1800
I* 300
step len_min 601 len_max 2000
I* 301
""")
        self.assertEqual(source.temp_ice, 2)
        self.assertEqual([(w.len_min, w.len_max) for w in source.waves],
                         [(700, 1800), (601, 2000), (700, 1800)])
        self.assertEqual(WavePlan.from_json(json.dumps(source.to_dict())), source)
        self.assertEqual(WavePlan.from_pvzt(dump_pvzt(source)), source)
        self.assertEqual(check_plan(source).waves[1]["max_len"], 2000)
        for field in ("len_min 1201", "len_max 1199", "len_min 0", "len_max 1500 len_max 1600"):
            with self.assertRaises(ValueError):
                plan(f"len: 1200\nw1 {field}")
        for value in (True, -1, 0.5):
            with self.assertRaises(ValueError):
                WavePlan.from_dict(dict(source.to_dict(), temp_ice=value))

    def test_refresh_clock(self):
        source = plan("len: 4500\nzombies: garg,giga\nw9~20\nP 350 @ 2 9\nP 1200 @ 2 9")
        light, garg, heavy = [check_plan(source, pressure=x) for x in ("00", "0G", "GG")]
        for i in (0, 10):
            self.assertEqual([r.waves[i]["min_len"] for r in (light, garg, heavy)],
                             [1346, 2145, 4500])
            self.assertEqual(light.waves[i]["max_len"], 5245)
        self.assertEqual(light.waves[1]["min_len"], 601)
        self.assertEqual(heavy.waves[1]["min_len"], 1400)
        self.assertEqual(light.waves[-1]["max_len"], 5500)
        self.assertFalse(light.waves[-1]["ending"])
        self.assertEqual({e["name"] for e in garg.waves[-1]["ending"]}, {"garg"})
        self.assertEqual(check_plan(source, pressure="nominal").waves[0]["max_len"], 4500)
        with self.assertRaises(ValueError):
            check_plan(source, pressure="bad")

    def test_final_wave_nonpositive_trigger(self):
        for t in (-50, 0):
            with self.subTest(t=t):
                r = check_plan(plan(f"len: 1200\nzombies: none\nw20\nP {t} @ 2 9"))
                self.assertEqual(r.waves[0]["min_len"], 1)

    def test_resource_recheck(self):
        source = plan("""len: 1800
w1,4
P 350 @ 2 9
I 400
w2~3
""")
        for profile in ("auto", "0G", "00"):
            r = check_plan(source, pressure=profile)
            self.assertFalse(r.errors)
            self.assertEqual((r.waves[0]["min_len"], r.waves[0]["max_len"]), (601, 3099))
            if profile != "0G":
                self.assertEqual(r.pessimistic_cob_margin_cs, 3*601-p.COB_CD)
                self.assertIn("EARLY_REFRESH_COB_CD", codes(r.warnings))
            self.assertEqual(r.cob_reuse_margin, 5400-p.COB_CD)
            ice = [e for e in r.card_ledger if e["card"] == "ice"][-1]
            self.assertEqual(ice["margin_cs"], 400)
            self.assertLess(ice["pessimistic_margin_cs"], 0)
            self.assertIn("EARLY_REFRESH_CARD_CD", codes(r.warnings))
        with_bursts = plan("len: 1800\nw1~4\nP 350 @ 2 9",
                            "0,2f 1 1 1 0,2f 2 1 1 0,2f 5 1 1 0")
        for profile in ("0G", "00"):
            report = check_plan(with_bursts, pressure=profile)
            self.assertEqual(report.pessimistic_cob_margin_cs, 3*601-p.COB_CD)
            self.assertIn("EARLY_REFRESH_COB_CD", codes(report.warnings))
        self.assertFalse(codes(check_plan(source, pressure="nominal").warnings)
                         & {"EARLY_REFRESH_COB_CD", "EARLY_REFRESH_CARD_CD"})

    def test_coffee_and_refill(self):
        r = check_plan(plan("temp_ice: 1\nlen: 3000\nw1~3\nI* 350"), pressure="00")
        self.assertFalse(r.errors)
        self.assertNotIn("STORED_ICE_DEFICIT", codes(r.warnings))
        self.assertIn("EARLY_REFRESH_STORED_ICE_DEFICIT", codes(r.warnings))
        self.assertEqual(r.card_ledger[1]["pessimistic_margin_cs"], 601-750)
        self.assertEqual(r.card_ledger[1]["card"], "coffee")

    def test_extended_front(self):
        r = check_plan(plan("len: 700\nzombies: giga\nw1 len_max 1100"))
        self.assertIn("LATE_REFRESH_SMASH_LINE", codes(r.warnings))
        self.assertNotIn("SMASH_LINE", codes(r.warnings))
        self.assertLess(r.waves[0]["right_front"][0]["margin_px"], 0)
        self.assertEqual(len(r.waves[0]["snapshots"]), 1)


    def test_long_clock_accumulates_across_waves(self):
        r = check_plan(plan("len: 400\nzombies: giga\nw1 len_max 600\nw2 len_max 400 zombies none"))
        danger, = [a for a in r.warnings if a["code"] == "LATE_REFRESH_SMASH_LINE"]
        self.assertEqual((danger["wave"], danger["from_wave"]), (2, 1))
        self.assertNotIn("SMASH_LINE", codes(r.warnings))


class WindowTests(unittest.TestCase):
    def test_bilateral_predicate_edges_and_jitter(self):
        def probe(t, jitter):
            return check_plan(plan(f"len: 1200\nzombies: pole\nw1\nP {t} @ 2 9"), jitter_cs=jitter)

        report = probe(400, 2)
        self.assertNotIn("FRAGILE_TIMING", codes(report.warnings))
        w, = report.timing_windows
        self.assertEqual(w["flight_cs"], [373, 376])
        self.assertEqual(w["impact_cs"], [400, 403])
        self.assertEqual(w["left_margin_cs"], 400-w["t_min"])
        self.assertEqual(w["right_margin_cs"], w["t_max"]-400)
        for t, shifted in ((w["t_min"], [False, True]), (w["t_max"], [True, False])):
            edge = probe(t, 1)
            self.assertIn("FRAGILE_TIMING", codes(edge.warnings))
            self.assertEqual(edge.timing_windows[0]["jitter_safe"], shifted)
            self.assertNotIn("FRAGILE_TIMING", codes(probe(t, 0).warnings))
        self.assertIn("ACTIVATION_DELAY", codes(probe(w["t_max"]+1, 0).warnings))
        self.assertIn("安全窗", format_summary_zh(report))
        self.assertIn("左右余量", format_report(report))
        self.assertEqual(json.loads(report.to_json())["waves"][0]["windows"][0]["t_min"], w["t_min"])

    def test_roof_water_and_activation(self):
        roof = plan("len: 1800\nrepeat: true\nzombies: none\nw1\nP 400 @ 2 8",
                    "4,2f 1 1 1 0,2f 2 8 1 0")
        win, = check_plan(roof).timing_windows
        self.assertEqual(win["flight_cs"], [359, 373])
        self.assertEqual(win["impact_cs"], [400, 400])
        r = check_plan(plan("len: 900\nzombies: none\nw20\nCORAL 198\nP 300 @ 3 8\nA 500 @ 1 9"),
                       jitter_cs=1)
        ice, water, cherry = r.timing_windows
        self.assertEqual(ice["activation_cs"], [298, 299])
        self.assertEqual(ice["right_margin_cs"], 0)
        self.assertEqual(ice["jitter_safe"], [True, False])
        self.assertEqual(cherry["activation_cs"], [100, 100])
        self.assertEqual(water["flight_cs"], [378, 378])

    def test_ice_shift_preserves_next_blast(self):
        r = check_plan(plan("len: 1200\nzombies: pole\nw1\nI 500\nP 550 @ 2 9"), jitter_cs=2)
        ice, blast = r.timing_windows
        self.assertEqual(ice["right_margin_cs"], 1)
        self.assertEqual(ice["jitter_safe"], [True, False])
        self.assertTrue(all(blast["jitter_safe"]))

    def test_ice_after_carry_breach_keeps_fresh_deadline(self):
        def probe(t):
            return check_plan(plan(f"len: 1200\nzombies: giga\nw1\nw2\nI {t}"), jitter_cs=2)

        r = probe(20)
        self.assertTrue(any(a["code"] == "SMASH_LINE" and a["from_wave"] == 1
                            for a in r.warnings))
        ice, = r.timing_windows
        self.assertNotEqual(ice["status"], "outside")
        self.assertEqual(ice["jitter_safe"], [True, True])
        # Only the fresh giant should set the deadline, including coffee delay.
        fresh = check_plan(plan("len: 1200\nzombies: giga\nw2\nI 20"))
        limit = fresh.timing_windows[0]["t_max"]
        self.assertLess(limit, 1200 - 1)
        self.assertEqual(ice["t_max"], limit)
        self.assertIn("FRAGILE_TIMING", codes(probe(limit).warnings))
        self.assertIn("ACTIVATION_DELAY", codes(probe(limit + 1).warnings))

    def test_negative_ice_deadline_on_carry(self):
        # The same giant reaches the line before the next wave begins.
        source = plan("len: 1200\nzombies: giga\nw1 len 950\nw2 zombies none\nI -50")
        r = check_plan(source, jitter_cs=2)
        ice, = r.timing_windows
        self.assertEqual((ice["t_min"], ice["t_max"]), (-52, -49))
        self.assertEqual(ice["jitter_safe"], [True, False])
        self.assertIn("FRAGILE_TIMING", codes(r.warnings))

    def test_prewave_effects_round_trip_and_spawn_boundary(self):
        source = plan("len: 1200\nzombies: giga\nw20\nI -80\nP -50 @ 2 9")
        self.assertEqual(WavePlan.from_json(json.dumps(source.to_dict())), source)
        self.assertEqual(WavePlan.from_pvzt(dump_pvzt(source)), source)
        r = check_plan(source, jitter_cs=2)
        self.assertEqual([win["t"] for win in r.timing_windows], [-80, -50])
        for win in r.timing_windows:
            self.assertLessEqual(win["t_min"], win["t"] - 2)
            self.assertGreaterEqual(win["t_max"], win["t"] + 2)
            self.assertEqual(win["jitter_safe"], [True, True])
        wave, = r.waves
        self.assertEqual(wave["min_len"], 1)
        self.assertTrue(all(not any(s["rows"].values()) for s in wave["snapshots"][:2]))
        self.assertTrue(all(e["damage"] == 0 for e in wave["ending"]))
        self.assertEqual(wave["snapshots"][-1]["rows"]["1"]["giga"]["x"],
                         list(map(int, p.position("giga", 20, 1200))))

    def test_imp_interval(self):
        r = check_plan(plan("len: 1000\nzombies: giga\nw1\nPP 280 @ 22 8.8\nP 561 @ 2 3.5"))
        win = r.timing_windows[-1]
        self.assertEqual(win["full_targets"], 2)
        self.assertGreater(win["t_min"], 460)
        self.assertLess(win["t_max"], 1000)
        self.assertEqual(len(r.timing_windows), 3)

    def test_cd_jitter(self):
        for length, action, resource in ((3478, "P 300 @ 1 9", "cob"), (753, "C 300 @ 1 8", "puff")):
            source = plan(f"len: {length}\nzombies: none\nw1~2\n{action}")
            r = check_plan(source, pressure="nominal", jitter_cs=2)
            fragile, = [a for a in r.warnings if a["code"] == "FRAGILE_TIMING"]
            self.assertEqual((fragile["resource"], fragile["margin_cs"], fragile["safe_jitter_cs"]),
                             (resource, 3, 1))
            self.assertFalse(r.errors)
            for bad in (-1, 1.5, True):
                with self.assertRaises(ValueError):
                    check_plan(source, jitter_cs=bad)

    def test_cli_and_convert(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)/"计划.pvzt"
            src.write_text("lineup: 0\nlen: 900\ntemp_ice: 2\nw1 len_min 700\nI* 0", encoding="utf-8")
            args = ["check-plan", str(src), "--pressure", "00", "--json", "--jitter-cs"]
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(main([*args, "2"]), 0)
            data = json.loads(out.getvalue())
            self.assertIn("FRAGILE_TIMING", codes(data["warnings"]))
            self.assertEqual(data["waves"][0]["min_len"], 700)
            with redirect_stderr(StringIO()):
                self.assertEqual(main([*args, "-1"]), 2)
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(main(["plan", "convert", str(src)]), 0)
            self.assertEqual(WavePlan.from_json(out.getvalue()).temp_ice, 2)


class CalibrationTests(unittest.TestCase):
    def test_wrap_exact_threshold(self):
        def run(length):
            return check_plan(plan(f"len: 750\nzombies: none\nw1\nP 0 @ 2 9\nw2~19\nw20 len {length}\nP 700 @ 2 9"))
        r = run(750)
        self.assertEqual(codes(r.errors), {"COB_CD_WRAP"})
        self.assertEqual(r.min_w20_len_cs, 700 + p.COB_CD - 599)
        self.assertEqual(run(r.min_w20_len_cs).cob_reuse_margin, 0)
        self.assertEqual(run(r.min_w20_len_cs-1).cob_reuse_margin, -1)
        intra = check_plan(plan("len: 750\nzombies: none\nw1~2\nP 100 @ 1 8"))
        self.assertEqual(codes(intra.errors), {"COB_CD"})

    def test_natural_damage_and_reach(self):
        track = "len: 4500\nzombies: giga\nw9\nP 400 @ 2 9\nP 600 @ 2 9\nP 800 @ 2 9"
        r = check_plan(plan(track, "2,2c 1 1 1 0,2c 2 1 1 0,2f 1 4 1 0,2f 2 4 1 0,2f 3 4 1 0"))
        first, _, third = r.waves[0]["ending"][:3]
        self.assertGreaterEqual(first["sustained_damage"], 600)
        self.assertGreater(first["natural_damage"], 0)
        self.assertLess(third["sustained_damage"], 600)
        self.assertEqual({a["row"] for a in r.errors if a["code"] == "ENDING_DAMAGE"}, {3, 4, 5})
        bare = check_plan(plan(track))
        self.assertEqual(bare.waves[0]["ending"][0]["remaining_after_output"], 600)
        self.assertIn("ENDING_DAMAGE", codes(bare.errors))

    def test_gloom_sustained_only_at_reachable_front(self):
        track = "len: 4500\nzombies: giga\nw9"
        near = check_plan(plan(track, "2,2a 1 5 1 0"))
        far = check_plan(plan(track, "2,2a 1 1 1 0,2f 1 5 1 0"))
        self.assertGreater(near.waves[0]["ending"][0]["sustained_damage"], 0)
        self.assertEqual(far.waves[0]["ending"][0]["sustained_damage"], 0)

    def test_temporary_stock_and_final_guard(self):
        def run(count, waves):
            return check_plan(plan(f"len: 800\nzombies: none\ntemp_ice: {count}\nw1~{waves}\nI* 100"))
        self.assertNotIn("STORED_ICE_DEFICIT", codes(run(2, 2).warnings))
        self.assertIn("STORED_ICE_DEFICIT", codes(run(2, 13).warnings))
        track = "len: 1000\nzombies: giga\nw20\n"
        self.assertIn("W20_MANUAL_ENDING", codes(check_plan(plan(track)).warnings))
        self.assertNotIn("W20_MANUAL_ENDING", codes(check_plan(plan(track+"E 500 @ 2 9")).warnings))

"""Offline M2a regression tests. No game, third-party packages or local assets."""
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
from agents_vs_zombies.compiler import PlanOp, WavePlan, check_plan, format_report
from agents_vs_zombies.compiler import physics as p


def example(name):
    return json.loads((ROOT / "examples" / f"{name}.json").read_text(encoding="utf-8"))


PE10 = example("pe10")["lineup"]
PE6 = "LI43NMQIXdAPTcTUsA6dzRTF4WTqlxVTXApN5GI0ed7cGVREFsFJ0DZQDJ9kx5VSlVFUGfBFkVY="
ONE = "0,2f 1 5 1 0"


def plan(ops, waves=1, length=750, lineup=PE10, **extra):
    return WavePlan.from_dict(dict(lineup=lineup, wavelength=length,
                                   waves=[dict(waves=waves, ops=ops)], **extra))


def codes(alerts):
    return {a["code"] for a in alerts}


class GeometryTests(unittest.TestCase):
    def test_asymmetry(self):
        for a, b, normal, giga in [(2, 1, 107, 108), (5, 6, 114, 115), (2, 2, 115, 115)]:
            self.assertEqual(p.horizontal_radius("PE", a, b), normal)
            self.assertEqual(p.horizontal_radius("FE", a, b, "giga"), giga)
        self.assertEqual(p.horizontal_radius("DE", 2, 1), 100)
        self.assertEqual(p.horizontal_radius("NE", 1, 2), 111)
        self.assertEqual(p.horizontal_radius("RE", 2, 1, x=400, col=9), 107)
        self.assertLess(p.horizontal_radius("ME", 2, 1, x=400, col=2), 107)

    def test_rising(self):
        self.assertEqual(p.backup_rise(500, True), 60)
        self.assertEqual(p.backup_rise(550, True), 0)
        self.assertIsNone(p.backup_rise(295, True))
        self.assertEqual(p.horizontal_radius("PE", 5, 6, rise=60), 87)
        for depth in (100, 110, 115, 200):
            self.assertEqual(p.horizontal_radius("PE", 5, 6, rise=depth), 0)
        self.assertEqual(p.horizontal_radius("PE", 2, 1, rise=114), 107)
        self.assertEqual(p.horizontal_radius("PE", 2, 1, rise=115), 0)

    def test_rect_boundary(self):
        op = PlanOp("cob", 500, 2, 8.5, "cob")
        self.assertEqual(p.blast_center(8.5)[0], 673)
        # 673 + 107 - 36 = 744 is the last covered mX.
        for x, expected in [((743, 744), "full"), ((744, 745), "partial"), ((745, 746), "miss")]:
            self.assertEqual(p.coverage("PE", op, 1, "pole", x), expected)

    def test_imp_vertical_tangent(self):
        cherry = PlanOp("cherry", 460, 5, 7, "cherry")
        # Blast y = 40, default bottom = 85. The next row adds 85 px.
        for row, height in [(5, 160), (6, 245)]:
            for h, expected in [(height, "full"), (height + .01, "miss")]:
                self.assertEqual(p.coverage("PE", cherry, row, "imp", (520, 520),
                                            altitude=h), expected)
        # At x=840 the longest flight has vZ=4, and gravity acts first.
        self.assertAlmostEqual(p.imp_position((840, 840), 1)[1], 91.95)

    def test_ice_animation_clock(self):
        self.assertEqual(p.throw_time(0, False, ()), 105)
        self.assertEqual(p.throw_time(0, True, ()), 210)
        self.assertEqual(p.throw_time(100, False, (0,)), 399 + 210)
        self.assertEqual(p.throw_time(100, False, (150,)), 150 + 399 + 110)
        self.assertEqual(p.throw_time(1899, False, (0,)), 1999 + 55)
        self.assertEqual(p.throw_time(1999, False, (0,)), 1999 + 105)
        self.assertEqual(p.walk_time(1000, False, (0, 500), False), (500-399 + 1000-799) / 2)

    def test_flight(self):
        self.assertEqual(p.flight_cs("PE", 5, 8), 373)
        self.assertEqual(p.flight_cs("FE", 3, 8), 378)
        self.assertEqual(p.flight_cs("RE", 3, 515/80, 1), 359)
        self.assertEqual(p.flight_cs("ME", 2, 514/80, 1), 360)
        self.assertEqual(p.flight_cs("RE", 3, 482/80, 1), 361)
        self.assertEqual(p.flight_cs("RE", 1, 9, 8), 373)

    def test_envelopes(self):
        for z in ("pole", "garg", "giga", "zomboni"):
            self.assertEqual(p.spawn(z, 10), p.spawn(z, 1))
        for z in ("football", "digger", "dancing", "dolphin"):
            self.assertEqual(p.position(z, 20, 0), (820, 859))
        self.assertGreater(p.position("giga", 1, 600, True)[1], p.position("giga", 1, 600)[1])
        self.assertGreater(p.position("garg", 1, 600, ice=(100,))[0], p.position("garg", 1, 600)[0])
        self.assertEqual(p.position("zomboni", 1, 400, True, (100,))[0], 700)
        self.assertEqual(p.position("digger", 1, 500, True), (440, 489))
        self.assertEqual(p.imp_position((800, 810), 0), ((667, 677), 88))


class RegressionTests(unittest.TestCase):
    def test_pe6_air_blast(self):
        pair = dict(op="cob", t=280, rows=[5, 5], col=8.8)
        cherry = dict(op="cherry", t=460, row=5, col=7)
        ir = plan([pair, cherry, dict(cherry, op="cob")], lineup=PE6, zombies=["giga"])
        snap = check_plan(ir).waves[0]["snapshots"][1]
        self.assertEqual([b["op"] for b in snap["coverage"]], ["cherry", "cob"])
        checks = snap["coverage"][0]["checks"]
        self.assertEqual([(c["row"], c["status"]) for c in checks if c["name"] == "imp"],
                         [(5, "partial"), (6, "partial")])
        for row in (5, 6):
            imp = snap["rows"][str(row)]["imp"]
            self.assertGreater(imp["altitude"], 230)
            self.assertEqual(p.coverage("PE", ir.waves[0].ops[2], row, "imp", imp["x"]), "full")

    def test_pe6_ice_throw(self):
        for kind, enemy, count in [("ice", "giga", 2), ("coral_clear", "garg", 1)]:
            ops = [dict(op=kind, t=0), dict(op="cob", t=700, rows=[5]*count, col=9),
                   dict(op="cob", t=909, row=1, col=9), dict(op="cob", t=910, row=1, col=9)]
            result = check_plan(plan(ops, length=1200, lineup=PE6, zombies=[enemy]))
            self.assertEqual(result.winter_rows, [1, 2])
            _, hit, before, release, _ = result.waves[0]["snapshots"]
            for r in ("5", "6"):
                self.assertGreater(hit["rows"][r][enemy]["x"][0], p.position(enemy, 1, 700)[0])
                self.assertNotIn("imp", before["rows"][r])
                self.assertEqual(release["rows"][r]["imp"]["altitude"], 88)

    def test_pe6_airborne_carry_until_landing(self):
        pair = dict(op="cob", t=450, rows=[5, 5], col=8.8)
        blast = dict(op="cob", t=25, row=5, col=6)
        ir = WavePlan.from_dict(dict(lineup=PE6, wavelength=601, waves=[
            dict(waves=1, zombies=["giga"], ops=[pair]),
            dict(waves=2, zombies=[], ops=[blast, dict(blast, t=250)])]))
        early, late, _ = check_plan(ir).waves[1]["snapshots"]
        self.assertEqual([(c["row"], c["name"], c["from_wave"])
                          for c in early["coverage"][0]["checks"]], [(5, "imp", 1), (6, "imp", 1)])
        self.assertGreater(early["rows"]["5"]["imp"]["altitude"], 0)
        self.assertEqual(late["coverage"][0]["checks"], [])
        self.assertNotIn("imp", late["rows"]["5"])

    def test_pe6_pending_throw_interrupted_across_waves(self):
        pair = dict(op="cob", t=550, rows=[5, 5], col=8.8)
        # 61 cs before ice, then earliest thaw and 44 chilled animation units.
        release = 10 + 399 + 2 * (105 - 61)
        probe = dict(op="cob", t=release, row=1, col=9)
        ir = WavePlan.from_dict(dict(lineup=PE6, wavelength=601, zombies=["giga"], waves=[
            dict(waves=1, ops=[pair]),
            dict(waves=2, ops=[dict(op="ice", t=10), dict(probe, t=release-1), probe])]))
        _, before, after, _ = check_plan(ir).waves[1]["snapshots"]
        self.assertNotIn("imp", before["rows"]["5"])
        imp = after["rows"]["5"]["imp"]
        self.assertEqual((imp["from_wave"], imp["altitude"]), (1, 88))

    def test_pe6_ice_stock(self):
        def run(waves, length=800, repeat=False):
            ice = dict(op="ice", stored=True, t=400)
            return check_plan(WavePlan.from_dict(dict(
                lineup=PE6, wavelength=length, repeat=repeat, zombies=[], slots={"ice": 2},
                waves=[dict(waves="1-3", ops=[]), dict(waves=waves, ops=[ice])])))
        short = run("4-10")
        self.assertIn("ICE_STOCK_IDLE", codes(short.advisories))
        deficit, = [a for a in short.warnings if a["code"] == "STORED_ICE_DEFICIT"]
        self.assertEqual((deficit["stock"], deficit["demand"], deficit["refills"]), (4, 7, 2))
        self.assertEqual(deficit["wave"], 10)
        self.assertNotIn("STORED_ICE_DEFICIT", codes(run("4-10", 2500).warnings))
        self.assertNotIn("ICE_STOCK_IDLE", codes(run("4-7").advisories))
        self.assertIn("STORED_ICE_DEFICIT", codes(run("4-7", repeat=True).warnings))

    def test_pe6_ending_by_io(self):
        pp = dict(op="cob", rows=[2, 5], col=8.8)
        for w in (9, 19, 20):
            ops = [dict(pp, t=t) for t in (400, 500, 600)]
            result = check_plan(plan(ops, waves=w, lineup=PE6, zombies=["giga"]))
            for alerts, code, rows in [(result.warnings, "ENDING_NATURAL_OUTPUT", [1, 2]),
                                       (result.errors, "ENDING_DAMAGE", [5, 6])]:
                issues = [a for a in alerts if a["code"] == code]
                self.assertEqual([a["row"] for a in issues], rows)
                self.assertTrue(all(a["remaining"] == 600 for a in issues))
            self.assertEqual([a["io_level"] for a in result.waves[0]["ending"]], [1, 1, 0, 0])

    def test_pe10_v1(self):
        pp = dict(op="cob", t=500, rows=[2, 5], col=8.5)
        spec = dict(lineup=PE10, wavelength=700, waves=[
            dict(waves="1-8,10-18", ops=[pp]),
            dict(waves="9,19,20", wavelength=2100, ops=[pp, dict(pp, t=1200), dict(pp, t=1900)])])
        result = check_plan(WavePlan.from_dict(spec))
        self.assertTrue(any(a["code"] == "PHASE_DANCER_RISING" and a["t"] == 500
                            and "radius=87" in a["message"] for a in result.warnings))
        self.assertTrue(any(a["code"] == "FLAG_SHIFT" and a["wave"] == 10
                            and "+40" in a["message"] for a in result.warnings))
        self.assertTrue(any(a["code"] == "ENDING_DAMAGE" and a["wave"] == 9
                            and a["io_level"] == 0 and a["damage"] == 5400 and a["remaining"] == 600
                            for a in result.errors))

    def test_pe10_v2(self):
        ir = WavePlan.from_dict(example("pe10"))
        result = check_plan(ir)
        self.assertEqual(result.errors, [])
        self.assertEqual(result.cob_reuse_margin, 275)
        self.assertEqual(len(result.cob_timeline), 58)
        self.assertEqual(result.winter_rows, [1, 2, 5, 6])
        self.assertEqual(result.cob_timeline[0]["fire_cs"], 177)
        self.assertEqual(result.cob_timeline[0]["ready_cs"], 3652)
        self.assertEqual(result.sun_spent, 150 + 25 + 75 + 75)
        self.assertEqual({u["card"] for u in result.card_ledger},
                         {"cherry", "lily", "ice", "coffee"})
        self.assertNotIn("PHASE_DANCER_RISING", codes(result.warnings))
        for w in (9, 19, 20):
            self.assertEqual({(e["name"], e["damage"]) for e in result.waves[w-1]["ending"]},
                             {("garg", 3600), ("giga", 7200)})
        self.assertEqual(result.to_json(), check_plan(ir).to_json())
        self.assertIn("margin=+275 cs", format_report(result))

    def test_pe24(self):
        ir = WavePlan.from_dict(example("pe24"))
        result = check_plan(ir)
        self.assertEqual(result.errors, [])
        self.assertEqual(result.cob_count, 24)
        self.assertEqual(result.cob_reuse_margin, 131)
        self.assertEqual([len(w.ops) for w in ir.waves[10:13]], [4, 3, 6])
        self.assertEqual(len(result.cob_timeline), 91)
        self.assertEqual(len(result.waves), 20)
        for wave, data in zip(ir.waves, result.waves):
            self.assertEqual([s["t"] for s in data["snapshots"]],
                             sorted({op.t for op in wave.ops} | {wave.wavelength}))
        self.assertIn("STORED_ICE", codes(result.advisories))
        earlier = example("pe24")
        for group in earlier["waves"]:
            for op in group.get("ops", []):
                if op["op"] == "ending_cleanup":
                    op["t"] = 953
        self.assertEqual(check_plan(WavePlan.from_dict(earlier)).cob_reuse_margin, 124)

    def test_round_boundary_is_limiting(self):
        shot = dict(op="cob", row=2, col=9, t=0)
        spec = dict(lineup=ONE, zombies=[], wavelength=750, waves=[
            dict(waves=1, ops=[shot]), dict(waves="2-19", ops=[]),
            dict(waves=20, ops=[dict(shot, t=700)])])
        r = check_plan(WavePlan.from_dict(spec))
        self.assertEqual(r.cob_reuse_margin, 50+599-3475)
        self.assertEqual([a["wave"] for a in r.errors], [1])

    def test_round_transition_only_on_full_rounds(self):
        shot = dict(op="cob", row=2, col=9, t=0)
        cherry = dict(op="cherry", row=1, col=8, t=0)
        spec = dict(lineup=ONE, zombies=[], wavelength=5000, waves=[
            dict(waves=1, ops=[shot, cherry]), dict(waves="2-19", ops=[]),
            dict(waves=20, ops=[dict(shot, t=2124), dict(cherry, t=599)])])
        result = check_plan(WavePlan.from_dict(spec))
        self.assertEqual(result.errors, [])
        self.assertEqual(result.transition_cs, 599)
        self.assertEqual(result.cob_reuse_margin, 0)
        self.assertEqual(result.card_ledger[0]["margin_cs"], 0)
        fragment = check_plan(WavePlan.from_dict(dict(
            lineup=ONE, zombies=[], repeat=True, wavelength=1600,
            waves=[dict(waves=1, ops=[shot]), dict(waves=2, ops=[])])))
        self.assertEqual(fragment.transition_cs, 0)
        self.assertEqual(fragment.cob_reuse_margin, 3200-3475)

    def test_roof_rotation_and_card_wrap(self):
        roof = "4,2f 1 1 1 0,2f 2 8 1 0"
        r = check_plan(plan([dict(op="cob", t=400, row=2, col=8),
                             dict(op="cherry", t=500, row=3, col=9)],
                            length=1800, lineup=roof, repeat=True))
        self.assertEqual(r.cob_timeline[0]["fire_cs"], 41)
        self.assertEqual(r.cob_reuse_margin, 3600-3475)
        self.assertIn("CARD_CD", codes(r.errors))
        self.assertEqual({u["card"] for u in r.card_ledger}, {"pot", "cherry"})

    def test_conditional_subunits(self):
        pair = dict(op="cob", t=295, rows=[2, 2], col=8.8)
        ir = plan([pair, dict(op="cob", t=405, row=1, col=8.8)],
                  lineup=example("pe24")["lineup"], zombies=["giga", "dancing"])
        early, late, end = check_plan(ir).waves[0]["snapshots"]
        self.assertNotIn("imp", early["rows"]["1"])
        self.assertIn("imp", late["rows"]["1"])
        self.assertIn("backup", end["rows"]["1"])
        self.assertEqual(early["coverage"][0]["count"], 2)

    def test_cob_starvation_and_wrap(self):
        shot = dict(op="cob", t=100, row=2, col=9)
        result = check_plan(plan([shot], lineup=ONE, repeat=True))
        self.assertEqual(result.cob_reuse_margin, 750-3475)
        self.assertIn("COB_CD", codes(result.errors))
        self.assertIn("NO_COB", codes(check_plan(plan([shot], lineup="0")).errors))
        result = check_plan(plan([shot], lineup=PE10, repeat=True))
        self.assertEqual(result.cob_reuse_margin, 7500-3475)
        result = check_plan(plan([shot, dict(shot, t=105, row=3)], lineup=ONE))
        self.assertEqual(result.cob_reuse_margin, -3475)

    def test_card_ledger(self):
        op = dict(op="fodder", t=0, row=1, col=7, card="sun_shroom")
        r = check_plan(plan([op], "1-3", 700, sun=50))
        self.assertIn("CARD_CD", codes(r.errors))
        self.assertEqual(r.card_ledger[1]["margin_cs"], -50)
        self.assertEqual(r.sun_balance, -25)
        self.assertIn("SUN", codes(r.advisories))
        r = check_plan(plan([op], "1-3", 700, slots={"sun_shroom": 2}))
        self.assertFalse(r.errors)
        self.assertEqual(r.card_ledger[2]["margin_cs"], 650)
        for card, cd in [("squash", 3000), ("tall_nut", 3000), ("ice", 5000),
                         ("cherry", 5000), ("doom", 5000), ("jalapeno", 5000)]:
            item = dict(op="fodder", card=card) if cd == 3000 else dict(op=card)
            r = check_plan(plan([dict(item, t=400, row=1, col=7)], "1-2", cd-1))
            self.assertEqual(r.errors[0]["margin_cs"], -1)

    def test_conflicts(self):
        ops = [dict(op="fodder", row=1, col=7, t=0),
               dict(op="shovel", card="tall_nut", row=3, col=7, t=600),
               dict(op="ending_cleanup", t=550, row=2, col=8.2, targets=["ADIGGER_ZOMBIE"])]
        r = check_plan(plan(ops, waves=20, game_speed=8))
        self.assertTrue({"POLE_VAULT", "GAME_SPEED", "PAID_SHOVEL",
                         "DIGGER_CLEANUP"} <= codes(r.warnings))
        self.assertNotIn("FRONT_BACKUP", codes(r.warnings))
        self.assertIn("FRONT_BACKUP", codes(check_plan(plan(ops[:1])).warnings))
        self.assertTrue(any(a.get("landing_x") == 450 for a in r.warnings))
        guarded = check_plan(plan([dict(ops[0], passive=False)]))
        self.assertNotIn("POLE_VAULT", codes(guarded.warnings))
        self.assertNotIn("FRONT_BACKUP", codes(guarded.warnings))

    def test_carry_and_smash(self):
        def run(length):
            return check_plan(plan([dict(op="cob", t=100, row=2, col=9)],
                                   waves="1-2", length=length, zombies=["giga"]))
        short, long = run(700), run(900)
        self.assertNotIn("SMASH_LINE", {a["code"] for a in short.warnings if a["t"] == 100})
        self.assertTrue(any(a.get("line") == 510 and a["t"] == 100 and a["from_wave"] == 1
                            for a in long.warnings))
        self.assertEqual(long.waves[1]["snapshots"][0]["carry"][0]["hp"], 4200)
        r = check_plan(plan([dict(op="fodder", t=0, row=1, col=7)], zombies=["giga"]))
        self.assertTrue(any(a.get("line") == 600 for a in r.warnings))

    def test_damage_per_lane(self):
        r = check_plan(plan([dict(op="cob", t=550, rows=[2]*4, col=8.8)], waves=9))
        self.assertTrue(any(a.get("remaining") == 6000 for a in r.errors))
        self.assertTrue(any(a.get("remaining") == 3000 for a in r.errors))
        r = check_plan(plan([dict(op="doom", t=550, row=3, col=8),
                             dict(op="jalapeno", t=600, row=1, col=9)], waves=9))
        self.assertEqual(r.waves[0]["ending"][0]["damage"], 3600)


class SchemaAndCliTests(unittest.TestCase):
    def test_rejections(self):
        for item in [dict(op="cob", row=7, col=8), dict(op="cob", row=True, col=8),
                     dict(op="ice", row=1, col=5), dict(op="fodder", row=1, col=7.5),
                     dict(op="cherry", row=0, col=9), dict(op="typo"), dict(op="ice", typo=1)]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                plan([dict(item, t=0)])
        for waves in ("1-2,2", "0", "1,3", 21, "3-1"):
            with self.assertRaises(ValueError):
                plan([], waves)
        with self.assertRaises(ValueError):
            WavePlan.from_json('{"waves":[], "waves":[]}')
        with self.assertRaises(ValueError):
            WavePlan.from_dict(example("pe10"), "2")
        with self.assertRaises(ValueError):
            plan([dict(op="coral_clear", t=100)], lineup="2")
        with self.assertRaises(ValueError):
            WavePlan.from_dict(dict(lineup=ONE, wavelength=601, waves=[
                dict(waves="1,3", cycle=[dict(ops=[]), dict(ops=[])]), dict(waves=2, ops=[])]))

    def test_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "验算.json"
            args = ["check-plan", str(path), "--lineup", ONE]
            path.write_text(json.dumps(dict(waves=[dict(waves=1, wavelength=700,
                ops=[dict(op="cob", row=1, col=9, t=500)])])), encoding="utf-8-sig")
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(main(args), 0)
            self.assertIn("P0=0", out.getvalue())
            self.assertIn("棋盘推演中文总结", out.getvalue())
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(main([*args, "--detail"]), 0)
            self.assertIn("Free movement by row", out.getvalue())
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(main([*args, "--lineup", "0", "--json"]), 1)
            self.assertEqual(json.loads(out.getvalue())["errors"][0]["code"], "NO_COB")
            path.write_text("{}", encoding="utf-8")
            with redirect_stderr(StringIO()):
                self.assertEqual(main(args), 2)

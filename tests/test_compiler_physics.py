"""WP-1B offline regressions. Reconstruct the 04_pe_last_order probes
from the reported timings, without depending on an ignored workspace.
"""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from agents_vs_zombies.compiler import WavePlan, check_plan, format_report, format_summary_zh
from agents_vs_zombies.compiler import physics as p


def plan(lineup, track):
    return WavePlan.from_pvzt(f"lineup: {lineup}\n{track}")


def warnings(report, code):
    return [item for item in report.warnings if item["code"] == code]


REAR = "0,2f 1 3 1 0"
FRONT = "0,2f 1 6 1 0"


class ImpWindowTests(unittest.TestCase):
    def test_walk_truncation_and_bites(self):
        board = plan("0,2f 1 1 1 0", "len: 1000\nw1").lineup
        paths = p.imp_eat_windows(board, 1, (800, 800), 100)
        self.assertEqual(len(paths), 2)
        first = paths[0]
        self.assertEqual((first.landing_cs, first.contact_cs, first.breach_cs), (267, 416, 716))
        self.assertEqual(first.safe_window_cs, 616)
        for path in paths:
            at = path.contact_cs
            self.assertGreater(int(path.position_at(at-1)[0])+50, path.target.contact_x)
            self.assertEqual(int(path.position_at(at)[0])+50, path.target.contact_x)
            self.assertEqual(path.position_at(at), path.position_at(at+300))
            self.assertGreater(path.position_at(path.landing_cs-1)[1], 0)
            self.assertEqual(path.position_at(path.landing_cs)[1], 0)

    def test_freeze_and_chill(self):
        board = plan(REAR, "len: 1000\nw1").lineup

        def path(**kwargs):
            return p.imp_eat_windows(board, 1, (800, 800), 100, **kwargs)[0]

        normal = path()
        land = normal.landing_cs
        self.assertEqual(normal.contact_cs, land)
        self.assertEqual(normal.breach_cs, land+300)
        self.assertEqual(path(winter=True).breach_cs, land+600)
        self.assertEqual(path(ice=(99,)).breach_cs, land+600)  # inherited from the giant
        expires_at_landing = land - p.CHILL_CS
        self.assertEqual(path(ice=(expires_at_landing,)).breach_cs, land+300)
        self.assertEqual(path(ice=(expires_at_landing+100,)).breach_cs, land+100+250)
        self.assertEqual(path(ice=(120,)).breach_cs, land+600)  # airborne chill only
        self.assertEqual(path(ice=(land+100,)).breach_cs, land+100+399+400)
        # Inherited chill lasts through the second hit. After 100 HP eaten,
        # the shorter freeze leaves 200 HP to chew at half speed.
        self.assertEqual(path(ice=(99, land+200)).breach_cs, land+200+299+400)

    def test_first_reachable_plant_and_armor(self):
        for seed, name, hp in [("3", "wall_nut", 4000), ("17", "tall_nut", 8000),
                               ("1e", "pumpkin", 4000), ("1", "seed_1", 300)]:
            board = plan(f"0,{seed} 1 3 1 0,2f 1 1 1 0", "len: 1000\nw1").lineup
            paths = p.imp_eat_windows(board, 1, (650, 650), 0)
            target, = [a for a in paths if a.target.col == 3]
            self.assertEqual((target.target.plant, target.breach_cs-target.contact_cs), (name, hp))
            # The other landing has passed the left edge and walks to col 1.
            self.assertEqual({a.target.col for a in paths}, {1, 3})
        self.assertFalse(p.imp_eat_windows(board, 2, (800, 800), 0))

    def test_w9_late_clear(self):
        source = plan(REAR, """len: 3000
zombies: giga
w9
P 1100 @ 2 7.2
P 1853 @ 2 7.2
P 2130 @ 2 8
P 2762 @ 2 3
""")
        report = check_plan(source)
        issue, = warnings(report, "IMP_EAT_WINDOW")
        self.assertEqual((issue["wave"], issue["t"], issue["row"], issue["col"]), (9, 1853, 1, 3))
        self.assertEqual((issue["throw_cs"], issue["landing_cs"], issue["breach_cs"]),
                         (1958, 2057, 2357))
        self.assertEqual((issue["safe_window_cs"], issue["next_clear_cs"],
                          issue["gap_cs"], issue["overdue_cs"]), (399, 2762, 804, 405))
        self.assertIn("405 cs", issue["message"])
        self.assertIn("小鬼", format_summary_zh(report))

    def test_w9_inherited_chill(self):
        # A nonzero wave start checks that ice and throw share an absolute clock.
        track = """len: 3000
temp_ice: 1
zombies: giga
w8 len 601 zombies none
w9
P 1100 @ 2 7.2
I* 1320
P 1853 @ 2 7.2
"""
        report = check_plan(plan(REAR, track))
        issue, = warnings(report, "IMP_EAT_WINDOW")
        start = report.waves[-1]["start_cs"]
        self.assertEqual((issue["wave"], issue["t"], issue["col"]), (9, 1853, 3))
        self.assertEqual(issue["throw_cs"], start+2063)
        self.assertEqual(issue["contact_cs"], issue["landing_cs"])
        self.assertEqual(issue["breach_cs"], issue["landing_cs"]+600)
        self.assertEqual(issue["safe_window_cs"], 713)
        protected = check_plan(plan(REAR, track+"P 2762 @ 2 3"))
        self.assertFalse(warnings(protected, "IMP_EAT_WINDOW"))

    def test_interception_across_waves_and_exact_deadline(self):
        def probe(action):
            return warnings(check_plan(plan(REAR, f"""len: 601
zombies: giga
w1
PP 280 @ 22 8.8
w2 zombies none
{action}""")), "IMP_EAT_WINDOW")

        risk, = probe("")
        self.assertIsNone(risk["next_clear_cs"])
        self.assertIsNone(risk["overdue_cs"])
        self.assertEqual(risk["breach_cs"], 807)
        for action in ("P 206 @ 2 3.5", "A 200 @ 2 3", "N 200 @ 2 3", "J 200 @ 1 9"):
            with self.subTest(action=action):
                self.assertFalse(probe(action))
        late, = probe("P 207 @ 2 3.5")
        self.assertEqual(late["overdue_cs"], 1)
        self.assertTrue(probe("P 100 @ 5 3.5"))

    def test_throw_cancellation_and_air_blast(self):
        def probe(extra, lineup=REAR):
            return warnings(check_plan(plan(lineup, "len: 1200\nzombies: giga\nw1\n"
                                            "PP 280 @ 22 8.8\n"+extra)), "IMP_EAT_WINDOW")
        self.assertFalse(probe("PP 280 @ 22 8.8"))
        self.assertFalse(probe("PP 384 @ 22 8.8"))
        self.assertFalse(probe("P 386 @ 1 8"))
        self.assertTrue(probe("P 460 @ 2 7"))  # too high for the adjacent row
        self.assertFalse(probe("", FRONT))
        guarded = "0,2a 1 1 1 0,2a 1 3 1 0,1e 1 3 1 0,2f 5 5 1 0"
        self.assertFalse(probe("", guarded))

    def test_garg_carry_and_cancel(self):
        def probe(extra):
            source = plan(REAR, "len: 601\nzombies: garg\nw1\nP 550 @ 2 8.8\n"
                          "w2 zombies none\n"+extra)
            return warnings(check_plan(source), "IMP_EAT_WINDOW")

        issue, = probe("")
        self.assertEqual((issue["name"], issue["throw_cs"]), ("garg", 655))
        self.assertFalse(probe("P 53 @ 2 8.8"))
        self.assertFalse(probe("P 250 @ 2 3.5"))


class DiggerTests(unittest.TestCase):
    def test_pixel_boundary_and_shift(self):
        for col, cx, margin in ((7.2, 569, 26), (7.525, 595, 0), (7.6, 601, -6)):
            b = p.digger_tunnel_boundary("PE", 5, 6, col, 553)
            self.assertAlmostEqual(b["x_left"], 403.96)
            self.assertAlmostEqual(b["x_right"], 454.02)
            self.assertEqual((b["horizontal_radius"], b["max_cx"], b["max_col"]), (114, 595, 7.525))
            self.assertEqual((b["cx"], b["left_margin_px"], b["state"]), (cx, margin, 32))
        self.assertEqual(p.digger_tunnel_boundary("PE", 5, 6, 7.6, 553, 10)["left_margin_px"], 34)
        self.assertEqual(p.digger_tunnel_boundary("PE", 5, 6, 8, 553, plant="cherry")["cx"], 640)
        self.assertIsNone(p.digger_tunnel_boundary("PE", 1, 6, 8, 553)["max_col"])
        self.assertTrue(p.digger_tunnel_boundary("PE", 5, 6, 8, 1132)["underground"])
        self.assertFalse(p.digger_tunnel_boundary("PE", 5, 6, 8, 1133)["underground"])

    def probe(self, ops, lineup="0,2f 6 1 1 0"):
        source = plan(lineup, "len: 2000\nzombies: digger\nw4\n"+ops)
        return warnings(check_plan(source), "DIGGER_TUNNEL_LEFT_MISS")

    def test_w4_partial_and_right_miss(self):
        issue, = self.probe("I 100\nP 553 @ 5 7.6")
        self.assertEqual((issue["row"], issue["miss_px"], issue["col"]), (6, 6, 7.6))
        self.assertIn("State=32", issue["message"])
        self.assertTrue(self.probe("P 553 @ 5 9"))
        self.assertTrue(self.probe("A 553 @ 5 8"))

    def test_partial_pair_can_retire_the_lane(self):
        # At 553 the coverage intervals end at 441 and start at 409.
        self.assertFalse(self.probe("P 553 @ 5 4.8\nP 553 @ 5 7.6\nP 600 @ 5 9"))
        # A hole between the two intervals keeps the lane active.
        issue, = self.probe("P 553 @ 5 4.8\nP 553 @ 5 8.1\nP 600 @ 5 9")
        self.assertEqual(issue["t"], 600)

    def test_safe_and_unrelated_blasts(self):
        for ops in ("P 553 @ 5 7.2", "P 553 @ 5 7.525", "P 553 @ 5 2",
                    "P 1500 @ 5 9", "P 553 @ 5 7.6\nP 553 @ 5 7.2",
                    "P 500 @ 5 7.2\nP 553 @ 5 7.6", "P 553 @ 5 7.6\nJ 553 @ 6 9"):
            with self.subTest(ops=ops):
                self.assertFalse(self.probe(ops))
        self.assertFalse(self.probe("P 553 @ 5 7.6", "0,2f 6 1 1 0,2a 5 1 1 0"))


class IceTests(unittest.TestCase):
    def test_fifo_direct_uses_and_recovery(self):
        hits = [400, 900, 2000, 2500, 30000]
        schedule = p.stored_ice_schedule(hits, stock=1, empty_slots=1, slots=2,
                                         direct_uses=(200,))
        self.assertEqual([e["ready_cs"] for e in schedule], [0, 5000, 5200, 10000])
        self.assertEqual([e["deficit_cs"] for e in schedule], [0, 3298, 2998, 0])
        self.assertEqual(hits, [400, 900, 2000, 2500, 30000])
        self.assertEqual(p.stored_ice_schedule([1000], 0, 1, 1,
                                              direct_uses=(5000,))[0]["ready_cs"], 0)
        self.assertEqual(p.stored_ice_schedule([1000], 0, 1, 1,
                                              direct_uses=(4999,))[0]["ready_cs"], 9999)

    def test_w19_short_by_234(self):
        # Synthetic intermediate hits. Two stored, one open site at 3-3.
        hits = [2026, 7026, 8000, 9500, 11000, 13000, 15000, 17000, 19000,
                21000, 23000, 25000, 27090]
        starts = [0] + [hit-323 for hit in hits[1:]]
        groups = [dict(waves=i+7, wavelength=end-start,
                       ops=[dict(op="ice", stored=True, t=hit-start, row=3, col=3)])
                  for i, (hit, start, end) in enumerate(zip(hits, starts, starts[1:]+[28000]))]
        source = WavePlan.from_dict(dict(lineup="0,e 3 1 0 0,e 3 2 0 0", slots={"ice": 2},
                                         zombies=[], waves=groups))
        report = check_plan(source)
        issue, = warnings(report, "STORED_ICE_DEFICIT")
        self.assertEqual((issue["stock"], issue["demand"], issue["refills"]), (2, 13, 10))
        self.assertEqual((issue["empty_slots"], issue["idle_card_slots"]), (1, 1))
        self.assertEqual((issue["wave"], issue["t"], issue["wake_index"]), (19, 323, 13))
        self.assertEqual((issue["ready_cs"], issue["needed_by_cs"], issue["margin_cs"],
                          issue["deficit_cs"]), (27026, 26792, -234, 234))
        self.assertIn("理论就绪 27026 cs > 需求 26792 cs，差 234 cs", issue["message"])
        self.assertEqual(len(report.ice_schedule), 11)
        self.assertEqual(json.loads(report.to_json())["waves"][-1]["ice_schedule"],
                         report.ice_schedule[-1:])
        self.assertIn("存冰 #13", format_report(report, {19}))
        self.assertNotIn("存冰 #13", format_report(report, {18}))

    def test_first_shortage_only(self):
        r = check_plan(plan(FRONT, "temp_ice: 1\nlen: 800\nzombies: none\nw1~5\nI* 350"))
        issue, = warnings(r, "STORED_ICE_DEFICIT")
        self.assertEqual((issue["wave"], issue["refills"]), (3, 1))
        self.assertEqual([e["deficit_cs"] for e in r.ice_schedule], [0, 3698, 7898, 12098])


class CrushTests(unittest.TestCase):
    def test_first_integer_contact(self):
        for edge in (810, 790, 710, 560, 410, 320, 90):
            t = p.zomboni_crush_time(edge)
            self.assertEqual(t, next(i for i in range(10000) if int(p._zomboni(800, i))+10 <= edge))
            self.assertEqual(p.zomboni_crush_time(edge, wave=10), t)
        self.assertEqual(p.zomboni_crush_time(560), 1108)

    def test_land_front_and_cob_anchor(self):
        board = plan(FRONT+",17 6 5 1 0,2f 3 8 1 0", "len: 1500\nw4").lineup
        limits = p.zomboni_wave_upper_bound(board, 4)
        self.assertEqual(limits["zomboni_upper_bound_cs"], 1108)
        self.assertEqual([(e["row"], e["col"], e["contact_x"]) for e in limits["zomboni_rows"]],
                         [(1, 6, 560), (6, 5, 430)])

    def test_short_wave_and_later_reuse(self):
        source = plan(FRONT, """len: 5500
zombies: zomboni
w4
P 553 @ 2 7.2
I 1200
w5 zombies none
P 553 @ 2 7.2
I 1200""")
        r = check_plan(source, pressure="00")
        self.assertEqual(r.waves[0]["zomboni_upper_bound_cs"], 1108)
        self.assertNotIn("zomboni_rows", r.waves[1])
        for code in ("EARLY_REFRESH_COB_CD", "EARLY_REFRESH_CARD_CD", "EARLY_REFRESH_OVERRUN"):
            issue = warnings(r, code)[0]
            self.assertEqual(issue["zomboni_wave"], 4)
            self.assertEqual(issue["zomboni_rows"][0]["col"], 6)
            self.assertIn("1108 cs", issue["message"])
        self.assertNotIn("zomboni_rows", check_plan(source).waves[0])
        self.assertIn("冰车触线 1-6", format_report(r))

    def test_short_stock_and_absent_vehicle(self):
        track = "temp_ice: 1\nlen: 3000\nzombies: zomboni\nw1~3\nI* 350"
        r = check_plan(plan(FRONT, track), pressure="00")
        issue, = warnings(r, "EARLY_REFRESH_STORED_ICE_DEFICIT")
        self.assertEqual((issue["deficit_cs"], issue["zomboni_upper_bound_cs"]), (4096, 1108))
        for source in (plan(FRONT, track.replace("zomboni", "none")), plan("0", track)):
            r = check_plan(source, pressure="00")
            self.assertFalse(any("zomboni_rows" in a for a in r.waves + r.warnings))

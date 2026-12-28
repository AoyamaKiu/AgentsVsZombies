"""Static M1 regressions, independent of the game and any installed package."""

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from agents_vs_zombies.analyzer import analyze_lineup, analyze_geometry, analyze_combat, format_analysis_report
from agents_vs_zombies.parser import parse_lineup

# Official codes from docs/knowledge/lineups/01 through 03.
PE_CODES = {
    4: "LI43NMQIfe3BldJVXRz6wchdQA9ft29IIFS3VM/U4Tx2f1eCtoaR1DVmVFO7RlZW",
    10: "LI43NMQIf+0BJn+XFVJsVKYzdt9sSCAUtBC4dszuTGQYUlTsWEF5Vg==",
    12: "LI43NMQIf+0BJn+XFVJsVKYzdt9sSCAUlYwQZCFlNMxYVKJYQjlW",
    18: "LI43NMQIX9APTVpmZNRlzBBBJWy81Nbl3TS+NpRkTVTbWU07Vg==",
    24: "LI43bJyUlNTYBS00RdPXWnxsNHHS3FlXRbJUVHQGQ8pW",
}
NE10 = "LI43bJyUdO0CJnlXxNJWuHZ/cQNGANd2VlSwyFtrVQ=="


def board(*plants, scene=0):
    return str(scene) + "".join(f",{seed:x} {r} {c} 1 0 0" for seed, r, c in plants)


def geometry(*plants, scene=0):
    return analyze_geometry(parse_lineup(board(*plants, scene=scene)))


def bungee(*plants):
    return {(b["row"], b["col"]): b for b in geometry(*plants)["bungee"]}


class TestGeometry(unittest.TestCase):
    def test_bungee_precedence_and_3_by_5(self):
        cells = bungee((37, 1, 1), (42, 2, 2), (42, 3, 6), (0, 2, 4),
                       (44, 1, 4), (47, 6, 8), (30, 5, 1))
        self.assertEqual(cells[2, 2]["tier"], "umbrella_protected")
        target = cells[2, 4]
        self.assertEqual(target["tier"], "ice_killable")
        self.assertEqual(target["ice_units"], 25)
        self.assertEqual(len(target["providers"]), 2)
        self.assertTrue(target["secondary_freeze_risk"])
        self.assertEqual(cells[6, 9]["tier"], "cob_immune")
        self.assertTrue(cells[6, 9]["critical"])
        self.assertFalse(cells[5, 1]["critical"])
        self.assertEqual(len(cells), 8)

    def test_cob_immunity_both_halves_even_under_umbrella(self):
        anchors = [(47, r, c) for r in range(1, 7) for c in (1, 3, 5, 7)]
        for count in (4, 18, 24):
            with self.subTest(count=count):
                cells = bungee(*anchors[:count], (37, 1, 9))
                for _, r, c in anchors[:count]:
                    for col in (c, c + 1):
                        self.assertEqual(cells[r, col]["tier"], "cob_immune")
                self.assertEqual(len(cells), 2 * count + 1)

    def test_phase_three_pool_blind_spots(self):
        expected = {10: {(3, 7), (4, 7)}, 24: {(4, 9)}}
        for count, code in PE_CODES.items():
            with self.subTest(count=count):
                lineup = parse_lineup(code)
                geo = analyze_geometry(lineup)
                self.assertNotIn("grave_audit", geo)
                tiers = {(b["row"], b["col"]): b["tier"] for b in geo["bungee"]}
                self.assertEqual(len(tiers), sum(lineup.occupied(r, c) for r, c, _ in lineup.items()))
                self.assertEqual(list(tiers.values()).count("cob_immune"), 2 * count)
                self.assertEqual({pos for pos, tier in tiers.items() if tier == "blind_spot"},
                                 expected.get(count, set()))
                if count == 24:
                    self.assertEqual(tiers[3, 9], "sun_shielded")

    def test_sun_shield_requires_an_eligible_other_cell(self):
        for seed in (1, 9, 41):
            with self.subTest(seed=seed):
                sun = (seed, 3, 9)
                self.assertEqual(bungee(sun)[3, 9]["tier"], "blind_spot")
                excluded = (47, 1, 1), (11, 1, 4), (50, 1, 4), (16, 3, 9), (30, 3, 9)
                cells = bungee(sun, *excluded)
                self.assertEqual(cells[3, 9]["tier"], "blind_spot")
                self.assertEqual(cells[1, 4]["tier"], "ineligible")
                self.assertEqual(bungee(sun, (14, 4, 9))[3, 9]["tier"], "sun_shielded")
                self.assertEqual(bungee(sun, (30, 4, 9))[3, 9]["tier"], "sun_shielded")
                self.assertEqual(bungee(sun, (37, 4, 9))[3, 9]["tier"], "umbrella_protected")
                self.assertEqual(bungee(sun, (42, 3, 8), (42, 4, 8))[3, 9]["tier"], "ice_killable")

    def test_bungee_grab_penalty_and_threshold(self):
        target = (42, 1, 5)
        pair = bungee(target, (42, 2, 6))[1, 5]
        self.assertEqual(pair["ice_units"], 22)
        self.assertEqual(pair["tier"], "blind_spot")
        self.assertEqual(bungee(target, (10, 1, 1))[1, 5]["tier"], "blind_spot")
        fumes = bungee(target, (10, 1, 1), (10, 1, 2), (10, 1, 4))[1, 5]
        self.assertEqual((fumes["tier"], fumes["ice_units"]), ("ice_killable", 25))
        rock = bungee(target, (46, 1, 6))[1, 6]
        self.assertEqual((rock["tier"], rock["ice_units"]), ("ice_killable", 27))

    def test_late_ice_with_winter_melon(self):
        for plants in (((28, 1, 5),), ((42, 1, 5), (10, 1, 2))):
            target = bungee((44, 1, 1), *plants)[1, 5]
            self.assertEqual(target["tier"], "ice_killable")
            self.assertTrue(target["secondary_freeze_risk"])
            self.assertTrue(target["ice_requires_winter_melon"])
            self.assertFalse(target["second_ice_sufficient"])

    def test_melon_assisted_second_freeze(self):
        analysis = analyze_lineup(PE_CODES[18])
        cells = {(b["row"], b["col"]): b for b in analysis["geometry"]["bungee"]}
        for r in (1, 2, 5, 6):
            b = cells[r, 5]
            self.assertEqual(b["tier"], "cob_immune")
            self.assertEqual((b["ice_units"], b["second_ice_units"]), (33, 25))
            self.assertFalse(b["ice_requires_winter_melon"])
            self.assertTrue(b["second_ice_requires_winter_melon"])
            self.assertFalse(b["secondary_freeze_risk"])
        self.assertEqual(format_analysis_report(analysis).count("二冰 25 单位达标（依赖冰瓜）"), 4)
        # A stealable target with the same coverage also survives the shorter window.
        safe = bungee((0, 1, 5), (42, 1, 3), (42, 2, 3), (44, 1, 4))[1, 5]
        self.assertEqual((safe["tier"], safe["second_ice_units"]), ("ice_killable", 25))
        self.assertFalse(safe["secondary_freeze_risk"])
        risk = analyze_lineup(board((42, 1, 5), (10, 1, 2), (44, 1, 1)))
        self.assertIn("一冰 23 单位（依赖冰瓜），二冰 17 单位不足，晚冰有被偷风险",
                      format_analysis_report(risk))

    def test_ne_grave_overwrite(self):
        audit = analyze_geometry(parse_lineup(NE10))["grave_audit"]
        self.assertEqual((audit["empty_c5_c9"], audit["graves_c5_c9"], audit["occupied_c5_c9"]),
                         (15, 0, 10))
        self.assertEqual(audit["overwrite_probability"], 10 / (15 * 100_000 + 10))
        self.assertFalse(audit["high_risk"])
        full = board(*((0, r, c) for r in range(1, 6) for c in range(5, 10)), scene=3)
        analysis = analyze_lineup(full)
        audit = analysis["geometry"]["grave_audit"]
        self.assertEqual(audit["empty_c5_c9"], 0)
        self.assertEqual(audit["overwrite_probability"], 1)
        self.assertTrue(audit["high_risk"])
        self.assertIn("必定覆写植物", format_analysis_report(analysis))

    def test_ne_grave_exclusions_and_cap(self):
        audit = geometry((50, 1, 5), (47, 2, 4), (0, 3, 6), (48, 3, 6), scene=3)["grave_audit"]
        self.assertEqual((audit["graves_c5_c9"], audit["occupied_c5_c9"]), (1, 2))
        self.assertEqual(audit["overwrite_probability"], 1 / (22 * 100_000 + 1))
        graves = [(50, r, c) for r in range(1, 4) for c in range(5, 9)]
        capped = geometry(*graves, (0, 5, 9), scene=3)["grave_audit"]
        self.assertFalse(capped["spawns_at_w20"])
        self.assertEqual(capped["overwrite_probability"], 0)

    def test_bungee_excludes_water_row_melons(self):
        for scene in (0, 1):
            for water, land in ((3, 2), (4, 5)):
                with self.subTest(scene=scene, water=water):
                    geo = geometry((44, water, 1), (39, water, 2), (0, water, 3),
                                   (42, land, 6), (0, land, 7), (42, land, 8), scene=scene)
                    cells = {(b["row"], b["col"]): b for b in geo["bungee"]}
                    target = cells[land, 7]
                    self.assertEqual(target["tier"], "ice_killable")
                    self.assertEqual(target["chill_sources"], [])
                    self.assertFalse(target["secondary_freeze_risk"])
                    self.assertEqual(cells[water, 3]["providers"], [])

    def test_imp_and_digger(self):
        geo = geometry((47, 1, 1), (44, 1, 3), (30, 1, 3), (48, 1, 3),
                       (41, 1, 4), (30, 1, 4), (42, 3, 2), (10, 2, 1),
                       (28, 5, 4), (21, 6, 1))
        self.assertEqual([r["row"] for r in geo["digger"]], [1, 2, 5, 6])
        first, second, fifth, sixth = geo["digger"]
        self.assertTrue(all(i["exposed"] and i["priority"] for i in first["rear"]))
        self.assertTrue(all(i["covered"] for i in second["rear"] + fifth["rear"]))
        self.assertTrue(sixth["rear"][0]["covered"])
        self.assertFalse(sixth["rear"][1]["covered"])
        self.assertEqual([i["armor"] for i in geo["imp"][0]["zone"]],
                         ["exposed", "ladder_pumpkin", "normal_pumpkin"])
        self.assertEqual(geo["imp"][1]["cleanup"][3]["fumes"], [[2, 1]])
        self.assertEqual(geo["cobs"], [[1, 1]])

    def test_roof(self):
        for scene in (4, 5):
            geo = geometry((47, 1, 5), scene=scene)
            self.assertEqual(geo["imp"][0]["primary_cols"], [4, 5])
            self.assertEqual([i["col"] for i in geo["imp"][0]["zone"]], [5, 6])
            self.assertFalse(geo["digger"][0]["applicable"])
            self.assertEqual(geo["fronts"][0], dict(row=1, front_col=6, front_x=440, contact_x=480))

    def test_sleeping_sources(self):
        report = analyze_lineup("0,2a 3 2 0 0 0,a 2 2 0 0 0,e 2 1 0 0 0")
        self.assertTrue(all(not v for v in report["geometry"]["inventory"].values()))
        self.assertTrue(report["geometry"]["digger"][1]["rear"][0]["priority"])
        self.assertEqual(report["combat"]["rows"][1]["giga"]["peak_dps"], 0)


class TestCombat(unittest.TestCase):
    def test_lanes(self):
        for scene in range(6):
            rows = analyze_combat(parse_lineup(str(scene)))["rows"]
            self.assertEqual([r["row"] for r in rows], [1, 2, 5, 6] if scene < 2 else [1, 2, 3, 4, 5])
            for row in rows:
                self.assertTrue(row["football"]["applicable"])
                self.assertTrue(row["giga"]["applicable"])
                self.assertEqual(row["zomboni"]["applicable"], scene != 3)
                if scene == 3:
                    self.assertEqual(row["zomboni"], dict(applicable=False, reason="scene_banned"))

    def test_pool_rule(self):
        for scene in (0, 1):
            melons = board((44, 3, 6), (44, 4, 6), (39, 3, 7), (39, 4, 7), scene=scene)
            self.assertEqual(analyze_combat(parse_lineup(melons)), analyze_combat(parse_lineup(str(scene))))
            rows = analyze_lineup(melons + ",2a 3 8 1 0 0,2a 4 8 1 0 0")["combat"]["rows"]
            for row in rows:
                self.assertFalse(row["chilled"])
                self.assertEqual(row["giga"]["peak_dps"], 40 if row["row"] in (2, 5) else 0)

    def test_splash_chill_and_no_zomboni_slow(self):
        winter = analyze_lineup(board((44, 2, 2), scene=2))["combat"]["rows"]
        melon = analyze_lineup(board((39, 2, 2), scene=2))["combat"]["rows"]
        self.assertEqual([r["chilled"] for r in winter], [True, True, True, False, False])
        self.assertFalse(any(r["chilled"] for r in melon))
        for w, m in zip(winter[:3], melon[:3]):
            self.assertAlmostEqual(w["giga"]["peak_dps"], 26 / 3)
            self.assertEqual(w["zomboni"], m["zomboni"])
            self.assertLess(w["football"]["remaining_hp_at_front"], m["football"]["remaining_hp_at_front"])

    def test_fume_scope_and_dead_zone(self):
        rows = analyze_lineup(board((10, 1, 1), (47, 1, 7), (10, 2, 5)))["combat"]["rows"]
        self.assertEqual(rows[0]["giga"]["peak_dps"], 0)
        self.assertAlmostEqual(rows[1]["giga"]["peak_dps"], 20 / 1.5)
        self.assertEqual(rows[2]["giga"]["peak_dps"], 0)

    def test_attack_boundaries_and_no_output(self):
        combat = analyze_lineup(board((47, 1, 5), (30, 2, 6), (23, 5, 6), (0, 6, 6)))["combat"]
        self.assertEqual(combat["worst_rows"], [1, 2, 5, 6])
        for row, contact in zip(combat["rows"], [480, 520, 510, 490]):
            for name, hp, offset in (("football", 1670, 50), ("zomboni", 1350, 10)):
                self.assertEqual(row[name]["remaining_hp_at_front"], hp)
                self.assertEqual(row[name]["boundary_x"], contact - offset)
                self.assertEqual(row[name]["front_col"], 6)
                self.assertFalse(row[name]["killed_before_front"])
            g = row["giga"]
            self.assertEqual(g["boundary_x"], contact + 30)
            self.assertIsNone(g["matrix"][-1]["fodder_needed"])
            self.assertEqual(g["matrix"][-1]["remaining_hp_at_front"], 600)
            self.assertEqual(g["io_level"], 0)

    def test_in_field_kills(self):
        plants = [(44, r, c) for r in (1, 2, 3) for c in range(1, 5)]
        plants += [(42, r, c) for r in (1, 3) for c in range(5, 10)]
        row = analyze_lineup(board(*plants, scene=2))["combat"]["rows"][1]
        for name, col, time in (("football", 6, 936), ("zomboni", 8, 730)):
            self.assertTrue(row[name]["killed_before_front"])
            self.assertEqual(row[name]["death_col"], col)
            self.assertEqual(row[name]["time_cs"], time)
            self.assertGreater(row[name]["death_x"], row[name]["boundary_x"])
        self.assertEqual(row["io_level"], 4)

    def test_smash_cycle_and_fodder(self):
        for seed, stall, fodder in ((44, 413, 26), (39, 207, 56)):
            with self.subTest(seed=seed):
                lineup = board((seed, 2, 3), (42, 3, 7), (16, 3, 7))
                giga = analyze_lineup(lineup)["combat"]["rows"][1]["giga"]
                self.assertEqual(giga["stall_cs"], stall)
                self.assertEqual(giga["stall_basis"], "reanim_smash_exact")
                self.assertEqual(giga["matrix"][0]["fodder_needed"], fodder)

    def test_matrix(self):
        g = analyze_lineup(board((42, 3, 7), (10, 2, 5), (44, 1, 3)))["combat"]["rows"][1]["giga"]
        matrix = {(m["ash_count"], m["ice_count"]): m for m in g["matrix"]}
        self.assertEqual(len(matrix), 16)
        self.assertEqual(g["peak_dps"], max(z["dps"] for z in g["profile"]))
        self.assertEqual(g["peak_dps"], 62)
        self.assertGreater(matrix[0, 0]["fodder_needed"], 0)
        self.assertEqual(matrix[3, 3]["fodder_needed"], 0)
        for (a, i), m in matrix.items():
            n = m["fodder_needed"]
            self.assertEqual(n, (m["stall_cs_needed"] + g["stall_cs"] - 1) // g["stall_cs"])
            self.assertEqual(n == 0, m["remaining_hp_at_front"] == 0)
            for key in ("remaining_hp_at_front", "fodder_needed", "stall_cs_needed"):
                if i:
                    self.assertLessEqual(m[key], matrix[a, i - 1][key])
                if a:
                    self.assertLessEqual(m[key], matrix[a - 1, i][key])


def pool_fixture(count):
    # Synthetic variants. 04:306 describes the eight-cob pattern but gives no code.
    plants = [(47, r, c) for r in (3, 4) for c in (1, 3)]
    plants += [(16, r, c) for r in (3, 4) for c in range(1, 8)]
    plants += [(42, r, c) for r in (3, 4) for c in (5, 6, 7)]
    for r in (1, 2, 5, 6):
        plants += [(42, r, 2), (30, r, 2), (48, r, 2), (44, r, 3)]
        plants += [(47 if count == 8 else 10, r, 5)]
    return board(*plants, (37, 2, 4), (37, 5, 4), (41, 1, 4))


class TestCLI(unittest.TestCase):
    def cli(self, *args, status=0):
        proc = subprocess.run([sys.executable, "-m", "agents_vs_zombies", *args], cwd=ROOT,
                              env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
                              encoding="utf-8", capture_output=True)
        self.assertEqual(proc.returncode, status, proc.stderr)
        return proc.stdout.strip() if not status else proc.stderr

    def test_end_to_end(self):
        for count in (4, 8):
            text = pool_fixture(count)
            code = self.cli("lineup", "encode", text)
            self.assertEqual(self.cli("lineup", "encode", code), code)
            self.assertIn("PE 6x9", self.cli("lineup", "decode", code))
            decoded = json.loads(self.cli("lineup", "decode", text, "--json"))
            self.assertEqual(len(decoded["cobs"]), count)
            self.assertIn("最低 IO", self.cli("analyze", code))
            analysis = json.loads(self.cli("analyze", code, "--json"))
            self.assertEqual(analysis, analyze_lineup(parse_lineup(text)))
            self.assertEqual(analysis["lineup"], decoded)

    def test_phase_three_reports(self):
        pool = self.cli("analyze", PE_CODES[24])
        self.assertIn("炮位免疫 48 格，伞护 0 格", pool)
        self.assertIn("产阳掩护 3-9", pool)
        self.assertIn("可偷盲区 1 格", pool)
        self.assertIn("主植物盲区 4-9", pool.splitlines())
        night = self.cli("analyze", NE10)
        self.assertEqual(night.count("禁出"), 5)
        self.assertNotIn("余 1350", night)
        self.assertIn("w20 墓碑审计", night)
        self.assertIn("覆写概率 1/150001", night)

    def test_bad_input(self):
        err = self.cli("analyze", "bad-code", status=2)
        self.assertIn("Invalid lineup", err)
        self.assertNotIn("Traceback", err)

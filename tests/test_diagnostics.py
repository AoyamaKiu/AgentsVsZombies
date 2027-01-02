"""Offline Batch B regression tests using synthetic Batch A frames."""

from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zlib

from agents_vs_zombies.cli import main
from agents_vs_zombies.diagnostics import (
    analyze_events, analyze_telemetry, bmp_to_png, cluster_hp_chunks, find_outliers,
    DiagnosticFilterConfig, Zombie, fixed_core_edges, format_battle_report_zh,
    format_hp_chunks_report_zh, format_wave_label, frontline_clearance, low_altitude_balloons,
)
from agents_vs_zombies.runtime.runner import SessionSummary
from agents_vs_zombies.runtime.workspace import archive_run, init_workspace, load_workspace


LINEUP = "0,2f 1 4 1 0,8 1 7 0 0,e 1 8 0 0,2 1 9 1 0,2c 2 3 1 0,1e 2 3 0 0"


def zombie(i, hp=6000, x=550, kind=32, row=1, wave=1, flags=0, armor=0):
    return [i, row, kind, hp, 6000, x, wave, 0, flags, armor]


def event(name, clock, **fields):
    return dict(event=name, round_index=1, clock=clock, wave=2, **fields)


def impact(op, clock, sid, before, after):
    return event("op_impact", clock, op_id=op, kind="cob", snapshot_id=sid,
                 pre_clock=clock - 1, post_clock=clock + 1,
                 pre_zombies=before, post_zombies=after)


def bmp(height=2):
    # One pixel plus one padding byte per row. Top red, bottom blue.
    red, blue = b"\0\0\xff\xaa", b"\xff\0\0\xbb"
    return (struct.pack("<2sIHHI", b"BM", 62, 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 1, height, 1, 24, 0, 8, 0, 0, 0, 0)
            + (blue + red if height > 0 else red + blue))


class ChunkTests(unittest.TestCase):
    def test_missed_giga(self):
        before = [zombie(i, x=510 + i) for i in range(4)]
        after = [zombie(i, hp, x=510 + i, flags=3) for i, hp in enumerate([2400, 2410, 6000, 2350])]
        chunks = cluster_hp_chunks(after)
        self.assertEqual([c.count for c in chunks], [3, 1])
        self.assertEqual(chunks[0].flags_summary, {"减速": 3, "冻结": 3})
        self.assertEqual(find_outliers(chunks)[0].zombie_ids, (2,))
        report = analyze_events([impact(1, 10, 20, before, after)], LINEUP)
        transitions = report.rounds[0]["snapshots"][0]["delta"]["transitions"]
        self.assertEqual([(t["count"], t["hp_loss"]) for t in transitions], [(3, 10840), (1, 0)])
        text = format_battle_report_zh(report)
        for word in ("红眼巨人", "疑似漏炸", "该块净减 0 HP", "前线净距 90 px"):
            self.assertIn(word, text)

    def test_conservation_and_boundaries(self):
        samples = [zombie(1, 100, x=0, armor=900), zombie(2, 1900, x=120),
                   zombie(3, 2801, x=121), zombie(4, 2801, x=242),
                   zombie(5, wave=2), zombie(6, row=2), zombie(7, kind=0)]
        chunks = cluster_hp_chunks(reversed(samples))
        self.assertEqual(sum(c.count for c in chunks), len(samples))
        self.assertEqual(len(chunks), 6)
        pair = next(c for c in chunks if c.count == 2)
        self.assertEqual((pair.hp_min, pair.hp_mean, pair.hp_max), (1000, 1450, 1900))
        self.assertEqual(cluster_hp_chunks([]), [])

    def test_static_front_excludes_transients_and_special_zombies(self):
        self.assertEqual(fixed_core_edges(LINEUP), {1: 420, 2: 270})
        samples = [zombie(i, x=30, kind=i) for i in [17, 24, 20]]
        self.assertEqual(frontline_clearance(LINEUP, samples), {})
        samples += [zombie(1, x=440), zombie(2, x=400), zombie(3, x=290, row=2)]
        self.assertEqual(frontline_clearance(LINEUP, samples), {1: -20, 2: 20})


    def test_split_armor_and_legacy(self):
        row = [1, 1, 6, 170, 270, 550, 1, 0, 0, 100, 1400, 1100, 1200]
        z = Zombie.from_sample(row)
        self.assertEqual((z.one_hp, z.one_max_hp, z.two_hp, z.two_max_hp), (100, 1400, 1100, 1200))
        self.assertEqual((z.eff_hp, z.eff_max_hp, z.total_hp), (270, 1670, 1370))
        legacy = Zombie.from_sample(row[:9] + [1200])
        self.assertEqual(legacy[9:], (1200, 0, 0, 0))
        self.assertEqual((legacy.eff_hp, legacy.eff_max_hp, legacy.total_hp), (1370, 1370, 1370))
        for n in (9, 11, 12, 14):
            with self.assertRaises(ValueError):
                Zombie.from_sample([0] * n)
        # 250 HP fits the 15% threshold only when helm maximum is included.
        self.assertEqual(len(cluster_hp_chunks([z, z._replace(id=2, one_hp=350, two_hp=0)])), 1)
        other = z._replace(id=2, two_hp=800)
        report = analyze_events([impact(1, 5, 1, [row, other], [z._replace(two_hp=0), other])])
        snap, = report.rounds[0]["snapshots"]
        chunk, = snap["pre"]["chunks"]
        self.assertEqual((chunk.hp_mean, chunk.shield_mean, chunk.shield_min, chunk.shield_max),
                         (270, 950, 800, 1100))
        self.assertEqual(snap["delta"]["hp_loss"], 0)
        self.assertIn("270(+800..1100盾)", format_hp_chunks_report_zh(report))

    def test_spatial_first_and_report_order(self):
        ramp = [zombie(1, 100, 200), zombie(2, 200, 440), zombie(3, 300, 320)]
        self.assertEqual(cluster_hp_chunks(ramp)[0].count, 3)
        rows = [zombie(1, row=2, x=10), zombie(2, 200, 300, kind=4),
                zombie(3, 100, 200, kind=21), zombie(4, 500, 300, kind=23),
                zombie(5, 500, 300, kind=6, wave=2), zombie(6, 500, 300, kind=6)]
        chunks = cluster_hp_chunks(reversed(rows))
        self.assertEqual([c.zombie_ids[0] for c in chunks], [3, 6, 5, 4, 2, 1])
        report = analyze_events([impact(1, 2, 1, rows, [])])
        report.rounds[0]["snapshots"][0]["pre"]["chunks"].reverse()
        lines = [s for s in format_hp_chunks_report_zh(report).splitlines() if "| ×" in s]
        self.assertEqual([s.split("|")[2].strip() for s in lines],
                         ["扶梯", "铁门", "铁门", "白眼巨人", "铁桶", "红眼巨人"])
        self.assertIn("w1", lines[1])
        self.assertIn("w2", lines[2])

    def test_balloon_phases_and_raw_warning(self):
        samples = [Zombie.from_sample(zombie(i, kind=16, x=x))._replace(phase=phase)
                   for i, (phase, x) in enumerate([(73, 239), (73, 240), (74, 100), (75, 450)])]
        self.assertEqual(frontline_clearance(LINEUP, samples[:3]), {})
        self.assertEqual(frontline_clearance(LINEUP, samples), {1: 30})
        self.assertEqual(low_altitude_balloons(samples), samples[:1])
        self.assertEqual(low_altitude_balloons(samples, 241), samples[:2])
        report = analyze_events([impact(1, 5, 1, samples, samples)], LINEUP,
                                filter_config={"extra_blacklist": ["气球"]})
        r, = report.rounds
        self.assertEqual(r["min_clearance"][1]["gap"], 30)
        self.assertEqual(r["snapshots"][0]["pre"]["excluded_ids"], [0, 1, 2])
        self.assertEqual(len(r["low_altitude_balloons"]), 1)
        self.assertIn("低空气球", format_battle_report_zh(report))
        self.assertIn("x=239 px", format_hp_chunks_report_zh(report))


# Synthetic boards exercise the real M1 geometry and combat models.
REAR = "0,2a 2 2 1 0,2a 2 4 1 0"
WINTERS = "0,2c 1 1 1 0,2c 1 2 1 0,2c 1 3 1 0"


def probe(samples, lineup=None, config=None):
    report = analyze_events([event("extra_probe", 5, zombies=samples)], lineup, filter_config=config)
    return report.rounds[0]["timeline"][0]["sample"]


class FilterTests(unittest.TestCase):
    def test_density_override_and_escort(self):
        rows = [zombie(i, kind=k) for i, k in enumerate([0, 1, 2, 5, 10, 9] + [4] * 9)]
        self.assertEqual(probe(rows[:-1])["excluded_count"], 0)
        self.assertEqual(probe(rows)["excluded_ids"], list(range(5)))
        self.assertEqual(probe(rows, config={"use_default_blacklist": False})["excluded_count"], 0)
        self.assertEqual(probe(rows, config=DiagnosticFilterConfig(enabled=False))["excluded_count"], 0)
        cfg = {"density_threshold": 6, "unblacklist": ["普通", 2], "extra_blacklist": ["铁桶僵尸"]}
        sample = probe(rows[:7], config=cfg)
        self.assertEqual(sample["excluded_ids"], [1, 3, 4, 6])
        self.assertEqual(sample["excluded_by_reason"], {"default_blacklist": 3, "extra_blacklist": 1})
        for bad in ({"enabled": 1}, {"unblacklist": ["未知"]}, {"density_threshold": -1},
                    {"extra_blacklist": "铁桶"}, {"frontline_safety_px": float("nan")}):
            with self.assertRaises(ValueError):
                probe([], config=bad)

    def test_rear_coverage_and_exemption(self):
        rows = [zombie(1, kind=17), zombie(2, kind=24), zombie(3, kind=24, row=2),
                zombie(4, kind=17, flags=4)]
        self.assertEqual(probe(rows, REAR)["excluded_ids"], [1, 2])
        for cfg in ({"auto_rear_blacklist": False}, {"unblacklist": [17, "小鬼"]}):
            self.assertEqual(probe(rows, REAR, cfg)["excluded_count"], 0)
        # Pumpkin protects the occupied cell but leaves the column-two gap.
        self.assertEqual(probe(rows, REAR + ",1 1 2 1 0,1e 1 2 0 0")["excluded_ids"], [1])
        self.assertEqual(probe(rows, WINTERS)["excluded_count"], 0)

    def test_firezone_and_safety(self):
        danger = [8, 9, 12, 15, 16, 20, 22, 23, 32]
        rows = [zombie(i, 1, 600, kind=i) for i in danger]
        rows += [zombie(1, 270, 600, kind=4) + [0, 1100, 1100],
                 zombie(2, 270, 600, kind=4, armor=900),
                 zombie(3, 1, 820, kind=4), zombie(4, 1, 600, kind=4, flags=4),
                 zombie(5, 1, 350, kind=4)]
        sample = probe(rows, WINTERS)
        self.assertEqual(sample["excluded_ids"], [1])
        self.assertEqual(sample["excluded_by_reason"], {"firezone_fodder": 1})
        self.assertEqual(probe(rows, WINTERS, {"auto_firezone_filter": False})["excluded_count"], 0)
        # Outside the active segment, insufficient remaining damage, then lethal.
        rows = [zombie(1, 1, 500, kind=6), zombie(2, 100, 250, kind=6), zombie(3, 100, 450, kind=6)]
        self.assertEqual(probe(rows, "0,a 1 1 1 0")["excluded_ids"], [3])

    def test_safety_and_unfiltered_clearance(self):
        rows = [zombie(1, kind=0, x=500), zombie(2, kind=0, x=501),
                zombie(3, kind=6, flags=4), zombie(4, kind=6, x=500)]
        cfg = {"density_threshold": 1, "extra_blacklist": [6]}
        self.assertEqual(probe(rows, LINEUP, cfg)["excluded_ids"], [2])
        cfg["frontline_safety_px"] = 79
        sample = probe(rows, LINEUP, cfg)
        self.assertEqual(sample["excluded_ids"], [1, 2, 4])
        self.assertEqual(sample["clearance"], {1: 80})

    def test_mixed_exclusions_in_probe(self):
        rows = [zombie(1, kind=0), zombie(2, kind=17), zombie(3, kind=24),
                zombie(4, 100, x=350, kind=6), zombie(5, kind=4), zombie(6, kind=9)]
        cfg = {"density_threshold": 6, "extra_blacklist": [4]}
        report = analyze_events([event("extra_probe", 5, zombies=rows)], REAR, filter_config=cfg)
        sample = report.rounds[0]["timeline"][0]["sample"]
        self.assertEqual(sample["excluded_by_reason"], {
            "default_blacklist": 1, "rear_auto_blacklist": 2, "firezone_fodder": 1,
            "extra_blacklist": 1,
        })
        text = format_hp_chunks_report_zh(report)
        self.assertIn("默认黑名单 1、手动黑名单 1、后场自动 2、火力区炮灰 1", text)
        self.assertIn("原始存活 6 只，展示 1 只", text)
        self.assertIn("伴舞", text)
        self.assertEqual(probe(rows, REAR, dict(cfg, enabled=False))["excluded_count"], 0)

    def test_excluded_transitions_and_summary(self):
        before = [zombie(i, 100, kind=0) for i in range(15)]
        after = [zombie(i, 50, kind=0) for i in range(14)]
        report = analyze_events([impact(1, 10, 1, before, after), impact(2, 20, 2, after, before)],
                                compound_ops=[{"op_ids": [1, 2]}])
        r, = report.rounds
        for snap in r["snapshots"]:
            for sample in (snap["pre"], snap["post"]):
                n = sum(c.count for c in sample["chunks"])
                self.assertEqual(n + sample["excluded_count"], sample["raw_count"])
            d = snap["delta"]
            self.assertEqual(sum(t["count"] for t in d["transitions"]), snap["pre"]["raw_count"])
            self.assertEqual(sum(t["hp_loss"] for t in d["transitions"]), sum(d["by_id"].values()))
        a, b = r["snapshots"]
        self.assertEqual(a["delta"]["hp_loss"], 800)
        self.assertEqual({t["post_chunk"] for t in a["delta"]["transitions"]}, {0, None})
        self.assertEqual(b["delta"]["transitions"][0]["post_chunk"], -1)
        self.assertEqual(r["compound_ops"][0]["delta"]["transitions"],
                         [dict(pre_chunk=-1, post_chunk=-1, count=15, hp_loss=0)])
        text = format_hp_chunks_report_zh(report)
        self.assertIn("已排除 15 只僵尸（默认黑名单 15；原始存活 15 只，展示 0 只）", text)
        self.assertNotIn("空场", text)
        with self.assertRaises(ValueError):
            probe([before[0], before[0]])

    def test_high_hp_giga_head_still_reports_missed_hit(self):
        main = [zombie(i, 1200, 450 + i) for i in range(4)]
        for hp in (6000, 4200):
            for x in (350, 351):  # IO 1, exactly 80 and 81 px from the edge.
                with self.subTest(hp=hp, x=x):
                    rows = [zombie(4, hp, x), *main]
                    report = analyze_events([impact(1, 10, 1, rows, rows)], WINTERS)
                    sample = report.rounds[0]["snapshots"][0]["post"]
                    self.assertEqual([c.count for c in sample["chunks"]], [1, 4])
                    head = sample["chunks"][0]
                    self.assertEqual(head.zombie_ids, (4,))
                    self.assertFalse(head.dying_head)
                    self.assertEqual(sample["outliers"], [head])
                    text = format_hp_chunks_report_zh(report)
                    self.assertIn("疑似漏炸", text)
                    self.assertNotIn("濒死排头", text)

    def test_dying_head_damage_budget_and_effective_hp_cap(self):
        # IO 1, remaining damage below 100 HP at the safety boundary.
        for hp, expected in [(0, False), (200, True), (201, False)]:
            chunk, = probe([zombie(1, hp, 350)], WINTERS)["chunks"]
            self.assertEqual(chunk.dying_head, expected)
        # Ample remaining damage still cannot bypass the 35% limit.
        # Body and helmet maxima sum to 1000. Eating keeps the sample visible.
        for helm, expected in [(80, True), (81, False)]:
            row = [1, 1, 4, 270, 270, 700, 1, 0, 4, helm, 730, 0, 0]
            chunk, = probe([row], WINTERS)["chunks"]
            self.assertEqual(chunk.dying_head, expected)
        # IO 0 cannot supplement insufficient damage.
        chunk, = probe([zombie(1, 100, 50, flags=4)], REAR)["chunks"]
        self.assertFalse(chunk.dying_head)

    def test_dying_head_merge_requires_ordered_hp_ranges(self):
        head = [zombie(4, 100, 351), zombie(5, 150, 352)]
        main = [zombie(i, 160, 500 + i) for i in range(3)]
        for minimum, counts in [(149, [2, 4]), (150, [6])]:
            rows = [*head, zombie(3, minimum, 503), *main]
            chunks = probe(rows, WINTERS)["chunks"]
            self.assertEqual([c.count for c in chunks], counts)
            self.assertCountEqual([i for c in chunks for i in c.zombie_ids], range(6))

    def test_dying_head_merge_or_protect(self):
        main = [zombie(i, x=450+i) for i in range(4)]
        head = zombie(4, 100, 351)
        merged, = probe([head, *main], WINTERS)["chunks"]
        self.assertEqual(set(merged.zombie_ids), set(range(5)))
        self.assertEqual((merged.count, merged.x_left, merged.hp_mean), (5, 351, 4820))
        self.assertFalse(merged.dying_head)
        for x, flags in [(350, 0), (351, 4)]:
            rows = [zombie(4, 100, x, flags=flags), *main]
            report = analyze_events([impact(1, 1, 1, rows, [])], WINTERS)
            sample = report.rounds[0]["snapshots"][0]["pre"]
            self.assertEqual([c.dying_head for c in sample["chunks"]], [True, False])
            self.assertEqual(sample["outliers"], [])
            self.assertIn("濒死排头", format_hp_chunks_report_zh(report))
        # A protected head cannot serve as the reference for a false miss.
        small = [zombie(i, 100, 350) for i in (4, 5, 6)] + main[:1]
        self.assertEqual(probe(small, WINTERS)["outliers"], [])
        self.assertEqual(len(probe([head, *main[:3]], WINTERS)["chunks"]), 2)
        self.assertEqual(len(probe([head, *main])["chunks"]), 2)
        # IO 0 with enough remaining damage also qualifies.
        self.assertEqual(len(probe([head, *main], REAR)["chunks"]), 1)


class ReportLocationTests(unittest.TestCase):
    def test_round_start_cob_summary_and_legacy_events(self):
        old = dict(event="round_start", round_index=1, cob_count=4, cobs_reset=0)
        legacy = format_battle_report_zh(analyze_events([old]))
        self.assertNotIn("玉米炮初始化", legacy)
        events = [
            dict(old, cobs_reset_executed=True, cobs_reset_reason="initial_round",
                 cobs_reset=2, cobs_reset_skipped=1),
            dict(old, round_index=2, cobs_reset_executed=False, cobs_reset_reason="carry_over"),
            dict(old, round_index=3),
        ]
        report = format_battle_report_zh(analyze_events(events))
        self.assertEqual(report.count("玉米炮初始化"), 2)
        self.assertIn("玉米炮初始化已执行，共 4 门，清零倒计时 2 门，跳过 1 门，原因 initial_round", report)
        self.assertIn("玉米炮初始化未执行，共 4 门，清零倒计时 0 门，原因 carry_over", report)
        self.assertLess(report.index("第 2 轮"), report.index("carry_over"))

    def assert_locations(self, battle, hp, expected):
        lines = hp.splitlines()
        # Derive section bounds from the actual Markdown, excluding blank separators.
        sections = {}
        for start, title in enumerate(lines, 1):
            if not title.startswith("### "):
                continue
            end = start
            while end < len(lines) and not lines[end].startswith("##"):
                end += 1
            while not lines[end - 1]:
                end -= 1
            sections[title] = (start, end)

        matches = re.findall(r"^(.+?)（详见 hp_chunks\.md L(\d+)-L(\d+)）$", battle, re.M)
        self.assertEqual(len(matches), len(expected))
        self.assertEqual(len(matches), battle.count("hp_chunks.md L"))
        for (summary, first, last), (marker, heading) in zip(matches, expected, strict=True):
            start, end = int(first), int(last)
            with self.subTest(summary=summary):
                self.assertIn(marker, summary)
                self.assertTrue(1 <= start <= end <= len(lines))
                self.assertTrue(lines[start - 1].startswith("### " + heading), lines[start - 1])
                self.assertEqual((start, end), sections[lines[start - 1]])
        return sections

    def test_event_and_impact_locations_across_rounds(self):
        def missed(base):
            return [zombie(base + i, hp) for i, hp in enumerate([2400, 2410, 6000, 2350])]

        hit = event("anomaly", 11, kind="plant_damaged", row=1, col=2, layer="core",
                    plant_id=5, damage=4, zombies=[])
        loss = event("anomaly", 16, kind="plant_lost", row=1, col=2, layer="core", zombies=[])
        detail = dict(wave=2, clock=16, row=1, col=2, plant_type=42)
        report = analyze_events([
            dict(event("extra_probe", 5, label="开场", zombies=[]), wave=1),
            event("wave_refresh", 10, previous_wave=1, trigger_mode="timeout", actual_len_cs=2600, zombies=[]),
            hit, impact(7, 12, 9, [], missed(0)),
            event("extra_probe", 12, label="落点", zombies=missed(10)),
            dict(hit, clock=13), dict(hit, clock=14, zombies=[zombie(30)]),
            event("anomaly", 15, kind="avz_error", message="无快照"),
            dict(loss, layer="armor"), loss,
            event("round_end", 17, result="loss", loss_reason="core_lost", loss_detail=detail),
            dict(event("wave_refresh", 12, previous_wave=1, trigger_mode="hp", actual_len_cs=2600,
                       zombies=[]), round_index=2),
            dict(event("extra_probe", 20, label="未知波", zombies=[]), wave=None, round_index=2),
            dict(event("round_end", 17, result="loss", loss_reason="core_lost", loss_detail=detail),
                 round_index=3),
        ])
        report.warnings.append("第一行\n第二行")
        before = report.to_json()
        battle = format_battle_report_zh(report)
        hp = format_hp_chunks_report_zh(report)
        self.assertEqual(report.to_json(), before)
        self.assertTrue(hp.startswith(battle + "\n\n---\n"))
        self.assertEqual(battle.count("（plant_damaged）"), 1)
        self.assertIn("无快照\n", battle)
        core = "w2 / 16 cs · @异常 plant_lost 1-2 核心"
        probe = "w2 / 12 cs · @探针 落点"
        sections = self.assert_locations(battle, hp, [
            ("- 战败：核心损坏早停", core),
            ("探针 开场", "w1 / 5 cs · @探针 开场"),
            ("超时刷新", "w2 / 10 cs · @刷新 w1->w2"),
            ("11 cs 1-2 核心受损", "w2 / 14 cs · @异常 plant_damaged 1-2 核心（合并 3 次"),
            ("探针 落点", probe),
            ("护甲损失", "w2 / 16 cs · @异常 plant_lost 1-2 护甲"),
            ("核心损失", core),
            ("操作 [7] 疑似漏炸", "w2 / 12 cs · @生效 炮#7"),
            ("12 cs 疑似漏炸", probe),
            ("长波", "w2 / 12 cs · @刷新 w1->w2"),
            ("探针 未知波", "w? / 20 cs · @探针 未知波"),
        ])
        a, b = sections["### w1 / 5 cs · @探针 开场"]
        c, _ = sections["### w2 / 10 cs · @刷新 w1->w2"]
        _, d = sections["### " + core]
        e, f = sections["### w2 / 12 cs · @刷新 w1->w2"]
        prefix = "- 血量块明细索引（hp_chunks.md）："
        rounds = battle.split("\n## 第 ")[1:]
        self.assertTrue(rounds[0].rstrip().endswith(prefix + f"w1 L{a}-L{b} | w2 L{c}-L{d}"))
        self.assertTrue(rounds[1].rstrip().endswith(prefix + f"w2 L{e}-L{f}"))
        self.assertNotIn(prefix, rounds[2])
        self.assertEqual(battle.count(prefix), 2)

    def test_wave_index_uses_snapshot_metadata_and_skips_unknown_waves(self):
        events = [
            dict(impact(1, 10, 7, [], []), wave=10),
            impact(2, 20, 8, [], []),
            dict(impact(3, 10, 7, [], []), round_index=2, wave=None),
        ]
        report = analyze_events(events)
        battle = format_battle_report_zh(report)
        hp = format_hp_chunks_report_zh(report)
        sections = self.assert_locations(battle, hp, [])
        self.assertEqual(len(sections), 3)
        (a, b), (c, d), _ = sections.values()
        indexes = [line for line in battle.splitlines() if line.startswith("- 血量块明细索引")]
        self.assertEqual(indexes, [f"- 血量块明细索引（hp_chunks.md）：w2 L{c}-L{d} | w10 L{a}-L{b}"])

    def test_archived_locations_after_image_conversion_and_checkpoint_appendix(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            incidents = root / "截图"
            incidents.mkdir()
            image = incidents / "现场.bmp"
            image.write_bytes(bmp())
            saves = root / "saves"
            saves.mkdir()
            (saves / "r1_w2.dat").write_bytes(b"fixture")
            config = root / "run_config.json"
            config.write_text("{}", encoding="utf-8")
            telemetry = root / "telemetry.jsonl"
            events = [event("incident_capture", 1, ok=True, bmp_path=str(image)),
                      event("extra_probe", 2, label="复盘", zombies=[zombie(1)]),
                      event("anomaly", 3, kind="avz_error", message="日志", zombies=[])]
            telemetry.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
            report = analyze_telemetry(telemetry)
            battle = format_battle_report_zh(report)
            hp = format_hp_chunks_report_zh(report)
            run = archive_run(root, config, telemetry, battle, incidents, hp, saves)
            archived = (run / "battle_report.md").read_text(encoding="utf-8")
            chunks = (run / "hp_chunks.md").read_text(encoding="utf-8")
            self.assertIn("## 复现快照", archived)
            self.assertIn("incidents/现场.png", archived)
            self.assertEqual(chunks, hp.replace(str(image), "incidents/现场.png"))
            self.assertTrue(chunks.startswith(archived.split("\n\n## 复现快照")[0] + "\n\n---\n"))
            self.assert_locations(archived, chunks, [
                ("探针 复盘", "w2 / 2 cs · @探针 复盘"),
                ("AvZ 错误", "w2 / 3 cs · @异常 avz_error"),
            ])


class TimelineTests(unittest.TestCase):
    def test_damage_streaks_preserve_samples_and_events(self):
        def hit(clock, **extra):
            return event("anomaly", clock, kind="plant_damaged", row=5, col=4, layer="core",
                         damage=4, zombies=[zombie(clock)], **extra)

        report = analyze_events([hit(1), hit(51), hit(101), hit(152), hit(153, plant_id=5),
                                 hit(154, plant_id=6), hit(155, plant_id=5)])
        before = report.to_json()
        text = format_hp_chunks_report_zh(report)
        self.assertEqual(text.count("@异常 plant_damaged"), 4)
        self.assertIn("5-4 核心（合并 3 次，累计 -12 HP，1..101 cs）", text)
        self.assertIn("5-4 核心 -4 HP", text)
        self.assertIn("合并 2 次，累计 -8 HP，153..155 cs", text)
        self.assertEqual(report.to_json(), before)

    def test_ambush_labels_and_raw_waves(self):
        loss = event("anomaly", 12, kind="plant_lost", row=6, col=3, layer="core",
                     attacker_type=32, attacker_wave=21, zombies=[zombie(1, wave=20), zombie(2, wave=21)])
        for scene, name in enumerate(("伏击", "墓碑", "珊瑚", "珊瑚", "空降", "空降")):
            report = analyze_events([dict(event="session_start", scene=scene), loss])
            label = f"w20({name})"
            self.assertIn("出生波 " + label, format_battle_report_zh(report))
            self.assertIn(f"| {label} |", format_hp_chunks_report_zh(report))
            chunks = report.rounds[0]["timeline"][0]["sample"]["chunks"]
            self.assertCountEqual([c.from_wave for c in chunks], [20, 21])
        preferred = analyze_events([dict(event="session_start", scene=1), loss], LINEUP)
        self.assertIn("w20(珊瑚)", format_battle_report_zh(preferred))
        self.assertEqual(format_wave_label(21), "w20(伏击)")
        self.assertEqual(format_wave_label(11, "RE", 10), "w10(空降)")
        self.assertEqual(format_wave_label(-2), "w-2")
        self.assertEqual(format_wave_label(20), "w20")
        for wave in (None, 0, "x", 22, True):
            self.assertEqual(format_wave_label(wave), "w?")

    def test_chunk_checkpoint_titles(self):
        events = [event("wave_refresh", 10, previous_wave=1, zombies=[]),
                  event("anomaly", 11, kind="plant_lost", row=1, col=2, layer="core", zombies=[]),
                  event("extra_probe", 12, label="检查落点", zombies=[])]
        text = format_hp_chunks_report_zh(analyze_events(events))
        self.assertEqual([line for line in text.splitlines() if line.startswith("### ")], [
            "### w2 / 10 cs · @刷新 w1->w2",
            "### w2 / 11 cs · @异常 plant_lost 1-2 核心",
            "### w2 / 12 cs · @探针 检查落点",
        ])

    def test_interleaved_pd_and_shared_landing(self):
        a, b, c = ([zombie(1, hp)] for hp in (6000, 4200, 2400))
        events = [event("op_placed", 1, op_id=1), event("op_placed", 3, op_id=2),
                  impact(2, 30, 60, b, c),
                  event("op_impact", 20, op_id=3, snapshot_id=40, kind="cob"),
                  impact(1, 20, 40, a, b),
                  dict(impact(1, 20, 40, c, []), round_index=2)]
        report = analyze_events(events, compound_ops=[dict(label="PD", op_ids=[1, 2], round_index=1)])
        first, second = report.rounds
        self.assertEqual([e["op_id"] for e in first["timeline"]], [1, 2, 3, 1, 2])
        self.assertEqual(first["snapshots"][0]["op_ids"], [3, 1])
        self.assertEqual([s["delta"]["hp_loss"] for s in first["snapshots"]], [1800, 1800])
        compound, = first["compound_ops"]
        self.assertEqual(compound["delta"]["hp_loss"], 3600)
        self.assertEqual((compound["pre_clock"], compound["post_clock"]), (19, 31))
        self.assertEqual(second["snapshots"][0]["delta"]["hp_loss"], 2400)
        self.assertIn("复合操作 PD", format_battle_report_zh(report))

    def test_new_ids_and_missing_frames(self):
        events = [impact(1, 10, 20, [zombie(1, 200, armor=300)], [zombie(1, 200), zombie(2)]),
                  impact(2, 30, 60, [zombie(2)], None)]
        a, b = analyze_events(events).rounds[0]["snapshots"]
        self.assertEqual(a["delta"]["hp_loss"], 300)
        self.assertEqual(a["delta"]["appeared"], [2])
        self.assertIsNone(b["delta"])

    def test_truncated_utf8_resources_and_anomalies(self):
        events = [dict(event="session_start", zombies=[17, 32]),
                  event("wave_refresh", 2630, previous_wave=1, actual_len_cs=2623,
                        trigger_mode="timeout", sun=400, cob_cds=[[1, 2, 3, 4]],
                        card_cds={"14": 35}, stored_ice_cells=[[1, 8]], zombies=[]),
                  event("extra_probe", 3000, zombies=[zombie(9)], label="检查落点"),
                  event("anomaly", 3100, kind="avz_error", message="空炮列表"),
                  event("anomaly", 3050, kind="avz_warn", message="未就绪"),
                  event("anomaly", 3080, kind="plant_damaged", layer="armor", row=2, col=3, damage=25),
                  event("anomaly", 3110, kind="plant_lost", row=1, col=4, layer="core",
                        attacker_type=32, attacker_wave=1, confidence="low", cause="hammer"),
                  event("round_end", 3200, result="loss", waves_completed=2, sun=350)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "telemetry.jsonl"
            path.write_bytes(("\n".join(map(json.dumps, events)) + '\n{"event":"').encode() + b"\xe4")
            report = analyze_telemetry(path, LINEUP)
        self.assertEqual(report.session["result"], "aborted")
        self.assertEqual(report.rounds[0]["timeline"][0]["card_cds"], {"14": 35})
        self.assertEqual(report.rounds[0]["min_clearance"][1]["gap"], 130)
        text = format_battle_report_zh(report)
        for word in ("截断", "战败", "超时刷新", "2623 cs", "未就绪", "空炮列表", "受损 25",
                     "plant_lost", "红眼巨人", "置信度低", "检查落点", "阳光变化 -50"):
            self.assertIn(word, text)

    def test_png_scanlines_and_crc(self):
        for height in (2, -2):
            png = bmp_to_png(bmp(height))
            self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack_from(">II", png, 16), (1, 2))
            offset = 8
            tags = []
            while offset < len(png):
                size, tag = struct.unpack_from(">I4s", png, offset)
                tags.append(tag)
                payload = png[offset + 8:offset + 8 + size]
                crc, = struct.unpack_from(">I", png, offset + 8 + size)
                self.assertEqual(crc, zlib.crc32(tag + payload))
                if tag == b"IDAT":
                    self.assertEqual(zlib.decompress(payload), b"\0\xff\0\0\0\0\0\xff")
                offset += size + 12
            self.assertEqual(tags, [b"IHDR", b"IDAT", b"IEND"])
        with self.assertRaises(ValueError):
            bmp_to_png(bmp()[:-1])


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "telemetry.jsonl"
        self.path.write_text(json.dumps(event("extra_probe", 10, label="复盘", zombies=[zombie(1)])),
                             encoding="utf-8")

    def test_init_load_and_archive(self):
        path = init_workspace(self.root, "实验", LINEUP)
        workspace = load_workspace(path)
        self.assertEqual((workspace.lineup.scene, workspace.rounds, workspace.speed), ("PE", 3, 3.0))
        self.assertIn("AScript()", workspace.script_path.read_text(encoding="utf-8"))
        self.assertIn("阵型体检", (path / "report.md").read_text(encoding="utf-8"))
        with self.assertRaises(FileExistsError):
            init_workspace(self.root, "实验", LINEUP)
        with self.assertRaises(ValueError):
            init_workspace(self.root, "../bad", LINEUP)
        config = self.root / "run_config.json"
        config.write_text("{}", encoding="utf-8")
        incidents = self.root / "frames"
        incidents.mkdir()
        (incidents / "a.bmp").write_bytes(bmp())
        (incidents / "b.bmp").write_bytes(b"partial")
        text = "\n".join((incidents / name).as_posix() for name in ("a.bmp", "b.bmp"))
        first = archive_run(path, config, self.path, text, incidents)
        self.assertNotEqual(first, archive_run(path, config, self.path, text, incidents))
        self.assertEqual((first / "telemetry.jsonl").read_bytes(), self.path.read_bytes())
        self.assertEqual((first / "run_config.json").read_bytes(), config.read_bytes())
        self.assertEqual((first / "incidents/a.png").read_bytes(), bmp_to_png(bmp()))
        self.assertEqual((first / "incidents/b.bmp").read_bytes(), b"partial")
        self.assertEqual((first / "battle_report.md").read_text(encoding="utf-8"),
                         "incidents/a.png\nincidents/b.bmp")

    def test_diagnose_cli(self):
        output = self.root / "报告.md"
        with redirect_stdout(StringIO()) as stream:
            self.assertEqual(main(["diagnose", str(self.path), "--json"]), 0)
        doc = json.loads(stream.getvalue())
        self.assertEqual(doc["rounds"][0]["timeline"][0]["sample"]["chunks"][0]["count"], 1)
        self.assertEqual(main(["diagnose", str(self.path), "--lineup", LINEUP, "--output", str(output)]), 0)
        self.assertIn("最小前线净距 130 px", output.read_text(encoding="utf-8"))

    def test_diagnostics_config_and_cli_precedence(self):
        rules = {"diagnostics": {"extra_blacklist": ["红眼巨人"]}}
        (self.root / "run_config.json").write_text(json.dumps({"sampling_rules": rules}), encoding="utf-8")
        report = analyze_telemetry(self.path, compound_ops=())
        self.assertEqual(report.rounds[0]["timeline"][0]["sample"]["excluded_count"], 1)
        config = self.root / "过滤.json"
        config.write_text('{"extra_blacklist": [32]}', encoding="utf-8-sig")
        for args, count in [([], 1), (["--no-filter"], 0), (["--filter-config", str(config)], 1),
                            (["--filter-config", '{"unblacklist":["红眼"]}'], 0)]:
            with redirect_stdout(StringIO()) as stream:
                self.assertEqual(main(["diagnose", str(self.path), "--json", *args]), 0)
            sample = json.loads(stream.getvalue())["rounds"][0]["timeline"][0]["sample"]
            self.assertEqual(sample["excluded_count"], count)

    def test_archive_replay_and_compound_rules(self):
        config = self.root / "run_config.json"
        rules = {"compound_ops": [{"label": "PD", "op_ids": [1, 2]}]}
        config.write_text(json.dumps({"sampling_rules": rules}), encoding="utf-8")
        incidents = self.root / "frames"
        incidents.mkdir()
        frame = incidents / "capture.bmp"
        frame.write_bytes(bmp())
        events = [impact(1, 10, 20, [zombie(1)], [zombie(1, 4200)]),
                  impact(2, 20, 40, [zombie(1, 4170)], [zombie(1, 2370)]),
                  event("incident_capture", 25, ok=True, bmp_path=frame.as_posix()),
                  dict(event="session_end", result="win", total_flags=2, total_waves=20)]
        self.path.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
        run = archive_run(self.root, config, self.path, "", incidents)
        report = analyze_telemetry(run / "telemetry.jsonl")
        self.assertEqual(report.rounds[0]["compound_ops"][0]["delta"]["hp_loss"], 3630)
        text = format_battle_report_zh(report)
        self.assertIn("会话胜利", text)
        self.assertIn("incidents/capture.png", text)

    def test_workspace_loss_archive(self):
        config = self.root / "local.toml"
        config.write_text(f'[paths]\nbuild_dir = "{self.root.as_posix()}"', encoding="utf-8")
        ws = self.root / "workspaces" / "loss"
        events = [dict(event="session_start", scene=2),
                  event("round_end", 80, result="loss", waves_completed=2),
                  dict(event="session_end", result="loss", rounds_completed=0, total_waves=2)]

        def inject(exe, dll, path, *, pid):
            path.with_name("telemetry.jsonl").write_text(
                "".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
            return subprocess.CompletedProcess([], 0, stdout="")

        with (redirect_stdout(StringIO()) as stream, patch.dict(os.environ, {"TEMP": str(self.root)}),
              patch("agents_vs_zombies.runtime.runner.release_stale_session_lock"),
              patch("agents_vs_zombies.runtime.runner.build_session"),
              patch("agents_vs_zombies.runtime.runner.ProcessWatcher"),
              patch("agents_vs_zombies.runtime.runner.ensure_game_process", return_value=(1, False)),
              patch("agents_vs_zombies.runtime.runner.inject_session_dll", side_effect=inject)):
            self.assertEqual(main(["init-workspace", "loss", "--lineup", LINEUP, "--root", str(self.root)]), 0)
            self.assertEqual(main(["run", "--workspace", str(ws), "--config", str(config),
                                   "--no-stage-save", "--timeout", "1"]), 1)
        self.assertIn("result=loss events=3", stream.getvalue())
        directory, = (ws / "runs").iterdir()
        for name in ("battle_report.md", "hp_chunks.md"):
            self.assertIn("第 1 轮（战败）", (directory / name).read_text(encoding="utf-8"))

    def test_interrupted_workspace_cli(self):
        config = self.root / "local.toml"
        config.write_text(f'[paths]\nbuild_dir = "{self.root.as_posix()}"', encoding="utf-8")
        ws = self.root / "workspaces" / "中断"

        def interrupt(cfg, opts, lineup, config_path, telemetry, log):
            self.assertEqual((opts.timeout_sec, opts.idle_timeout_sec), (None, 12))
            telemetry.write_bytes(b'{"event":"round_start","round_index":1}\n{"event":')
            raise KeyboardInterrupt

        with (redirect_stdout(StringIO()) as stream, patch.dict(os.environ, {"TEMP": str(self.root)}),
              patch("agents_vs_zombies.runtime.runner._execute_session", side_effect=interrupt)):
            self.assertEqual(main(["init-workspace", "中断", "--lineup", LINEUP, "--root", str(self.root)]), 0)
            self.assertEqual(main(["run", "--workspace", str(ws), "--config", str(config),
                                   "--timeout", "0", "--idle-timeout", "12"]), 130)
        self.assertIn("result=aborted events=1", stream.getvalue())
        directory, = (ws / "runs").iterdir()
        for name in ("battle_report.md", "hp_chunks.md"):
            text = (directory / name).read_text(encoding="utf-8")
            self.assertIn("会话被中断，已归档中断前的完整记录", text)
            self.assertIn("第 2 行截断", text)

    def test_timeout_without_telemetry(self):
        cfg = self.root / "local.toml"
        cfg.write_text(f'[paths]\nbuild_dir = "{self.root.as_posix()}"', encoding="utf-8")
        session = self.root / "session"
        summary = SessionSummary(session / "run_config.json", session / "telemetry.jsonl",
                                 "PE", 13, 3, 0, "timeout", timed_out=True)
        with (redirect_stdout(StringIO()) as stream, patch.dict(os.environ, {"TEMP": str(self.root)}),
              patch("agents_vs_zombies.runtime.runner._execute_session", return_value=summary)):
            self.assertEqual(main(["run", "--script", "s.cpp", "--lineup", LINEUP, "--config", str(cfg)]), 1)
        self.assertIn("会话超时", stream.getvalue())
        self.assertIn("未收到完整遥测事件", (session / "battle_report.md").read_text(encoding="utf-8"))
        self.assertEqual((session / "telemetry.jsonl").read_bytes(), b"")

    def test_workspace_cli_rules_and_abnormal_exit(self):
        rules = self.root / "rules.json"
        rules.write_text('{"merge_window_cs": 0}', encoding="utf-8")
        config = self.root / "local.toml"
        config.write_text(f'[paths]\nbuild_dir = "{self.root.as_posix()}"', encoding="utf-8")
        ws = self.root / "workspaces" / "测试"
        args = ["run", "--workspace", str(ws), "--config", str(config), "--sampling-rules", str(rules),
                "--max-incidents", "2", "--capture-incidents", "--no-avz-logger", "--speed", "4"]

        def abort(cfg, opts, lineup, config_path, telemetry, log):
            data = json.loads(config_path.read_bytes())
            self.assertEqual((data["target_rounds"], data["game_speed"]), (6, 4))
            self.assertFalse(data["capture_avz_logger"])
            sampling = data["sampling_rules"]
            self.assertEqual((sampling["max_incidents"], sampling["merge_window_cs"]), (2, 0))
            image = Path(sampling["incidents_dir"]) / "r1_w2_c9.bmp"
            image.write_bytes(bmp())
            telemetry.write_text(json.dumps(event("incident_capture", 9, ok=True, bmp_path=image.as_posix())),
                                 encoding="utf-8")
            return SessionSummary(config_path, telemetry, "PE", 13, 6, 0, "aborted",
                                  process_exited=True, exit_code=1, events_count=1)

        with (redirect_stdout(StringIO()) as stream, patch.dict(os.environ, {"TEMP": str(self.root)}),
              patch("agents_vs_zombies.runtime.runner._execute_session", side_effect=abort)):
            self.assertEqual(main(["init-workspace", "测试", "--lineup", LINEUP, "--rounds", "6",
                                   "--root", str(self.root)]), 0)
            self.assertEqual(main(args + ["--dry-run"]), 0)
            self.assertFalse((ws / "runs").exists())
            self.assertEqual(main(args), 1)
        directory, = (ws / "runs").iterdir()
        self.assertIn("游戏进程异常退出", stream.getvalue())
        self.assertIn("incidents/r1_w2_c9.png", (directory / "battle_report.md").read_text(encoding="utf-8"))
        self.assertIn("incidents/r1_w2_c9.png", (directory / "hp_chunks.md").read_text(encoding="utf-8"))
        self.assertTrue((directory / "incidents/r1_w2_c9.png").exists())

    def test_core_loss_and_brains_eaten_battle_report(self):
        detail = {
            "wave": 12,
            "clock": 435,
            "row": 3,
            "col": 6,
            "plant_type": 42,
            "cause": "eating",
            "attacker_type": 32,
            "attacker_wave": 11,
            "attacker_x": 450.0,
        }
        events = [
            dict(event="session_start", scene=2),
            event("round_end", 435, result="loss", waves_completed=12,
                  loss_reason="core_lost", loss_detail=detail),
            dict(event="session_end", result="loss", rounds_completed=0, total_waves=12,
                 loss_reason="core_lost", loss_detail=detail),
        ]
        report = analyze_events(events, LINEUP)
        text = format_battle_report_zh(report)
        self.assertIn("战败：核心损坏早停（w12 / 435 cs 3-6 忧郁菇 啃食）", text)
        self.assertIn("红眼巨人", text)
        self.assertTrue(all(ord(ch) < 0x1F000 for ch in text))

        # Propagate loss_reason from round_end when session_end is absent.
        truncated = analyze_events(events[:-1], LINEUP)
        self.assertEqual(truncated.session["loss_reason"], "core_lost")
        self.assertIn("战败：核心损坏早停（w12 / 435 cs 3-6 忧郁菇 啃食）",
                      format_battle_report_zh(truncated))

        # Non-purple custom plant added to fail_fast_cells + bungee cause.
        bungee_detail = dict(wave=7, clock=300, row=2, col=1, plant_type=37, cause="bungee")
        bungee_report = analyze_events([
            event("round_end", 300, result="loss", waves_completed=7,
                  loss_reason="core_lost", loss_detail=bungee_detail),
        ], LINEUP)
        self.assertIn("战败：核心损坏早停（w7 / 300 cs 2-1 叶子保护伞 蹦极抓取）",
                      format_battle_report_zh(bungee_report))

        # brains_eaten reason.
        brains_report = analyze_events([
            event("round_end", 900, result="loss", waves_completed=5,
                  loss_reason="brains_eaten", loss_detail={"wave": 5, "clock": 900}),
            dict(event="session_end", result="loss", rounds_completed=0, total_waves=5,
                 loss_reason="brains_eaten", loss_detail={"wave": 5, "clock": 900}),
        ], LINEUP)
        self.assertIn("战败：僵尸进屋（w5 / 900 cs）", format_battle_report_zh(brains_report))


class ShortWaveAndTrajectoryTests(unittest.TestCase):
    def test_short_wave_overview_triggered_and_non_triggered(self):
        def refresh(wave, clock, length, mode="hp_threshold", **extra):
            return dict(
                event("wave_refresh", clock, previous_wave=wave, actual_len_cs=length,
                      trigger_mode=mode, zombies=[], **extra),
                wave=wave + 1,
            )

        # Round 1: ordinary wave w7=753 cs (< 0.75 * median) and pre-flag w19=1346 cs.
        # Round 2: normal ordinary waves and normal pre-flag waves -> no overview line.
        # Round 3: sparse round (< 3 ordinary waves) with normal lengths -> no overview line.
        # Round 4: explicit nominal_len_cs override triggers below_nominal.
        events = [
            refresh(1, 1400, 1400),
            refresh(2, 2750, 1350),
            refresh(3, 4250, 1500),
            refresh(4, 5650, 1400),
            refresh(7, 6403, 753),
            refresh(9, 9203, 2800),
            refresh(19, 10549, 1346),
            dict(refresh(1, 1400, 1400), round_index=2),
            dict(refresh(2, 2800, 1400), round_index=2),
            dict(refresh(3, 4300, 1500), round_index=2),
            dict(refresh(9, 6800, 2500), round_index=2),
            dict(refresh(19, 9000, 2200), round_index=2),
            dict(refresh(1, 1200, 1200), round_index=3),
            dict(refresh(2, 2500, 1300), round_index=3),
            dict(refresh(4, 3000, 900, mode="script_forced", nominal_len_cs=1600), round_index=4),
        ]
        report = analyze_events(events)
        battle = format_battle_report_zh(report)
        self.assertIn("异常偏短波长速览：w7: 753 cs、w19: 1346 cs", battle)
        self.assertIn("异常偏短波长速览：w4: 900 cs", battle)
        self.assertEqual([item["wave"] for item in report.rounds[0]["short_waves"]], [7, 19])
        self.assertEqual([item["reason"] for item in report.rounds[0]["short_waves"]],
                         ["below_median", "preflag_min"])
        self.assertEqual(report.rounds[1]["short_waves"], [])
        self.assertEqual(report.rounds[2]["short_waves"], [])
        self.assertEqual([item["reason"] for item in report.rounds[3]["short_waves"]],
                         ["below_nominal"])
        rounds_md = battle.split("\n## 第 ")[1:]
        self.assertIn("异常偏短波长速览", rounds_md[0])
        self.assertNotIn("异常偏短波长速览", rounds_md[1])
        self.assertNotIn("异常偏短波长速览", rounds_md[2])
        self.assertIn("异常偏短波长速览", rounds_md[3])

    def test_short_wave_ordinary_script_forced_below_natural_min(self):
        report = analyze_events([
            dict(event("wave_refresh", 500, previous_wave=2, actual_len_cs=500,
                       trigger_mode="script_forced", zombies=[]), wave=3),
        ])
        battle = format_battle_report_zh(report)
        self.assertIn("异常偏短波长速览：w2: 500 cs", battle)
        self.assertEqual(report.rounds[0]["short_waves"][0]["reason"], "below_ordinary_min")

    def test_pre_incident_trajectory_and_hp_chunk_line_conservation(self):
        # 4 earlier snapshots (clock 90, 100, 110, 120) + 1 future snapshot (clock 130).
        # Incident at clock 120 must only use the last 3 frames <= 120: [100, 110, 120].
        events = [
            event("wave_refresh", 90, previous_wave=1, actual_len_cs=1400,
                  zombies=[zombie(10, x=490, kind=32, row=2), zombie(11, x=410, kind=0, row=2)]),
            impact(1, 101, 10,
                   [zombie(10, x=475, kind=32, row=2), zombie(11, x=400, kind=0, row=2)],
                   [zombie(10, x=470, kind=32, row=2), zombie(11, x=395, kind=0, row=2)]),
            event("extra_probe", 110, label="接近",
                  zombies=[zombie(10, x=458, kind=32, row=2), zombie(11, x=390, kind=0, row=2),
                           zombie(12, x=350, kind=32, row=2, flags=64)]),
            event("anomaly", 120, kind="plant_damaged", row=2, col=5, layer="core",
                  plant_id=9, damage=120, attacker_type=32, attacker_wave=1, attacker_x=445.0,
                  zombies=[zombie(10, x=446, kind=32, row=2), zombie(11, x=385, kind=0, row=2),
                           zombie(13, x=600, kind=32, row=2)]),
            # Future frame must NOT leak into clock 120 trajectory.
            event("extra_probe", 130, label="事后",
                  zombies=[zombie(10, x=420, kind=32, row=2)]),
            # plant_lost without attacker_type falls back to leftmost non-mind-controlled in row 2.
            event("anomaly", 125, kind="plant_lost", row=2, col=5, layer="core",
                  cause="eating", confidence="low", zombies=[]),
            # Short wave to confirm combined rendering still preserves hp_chunks.md line numbers.
            dict(event("wave_refresh", 1400, previous_wave=2, actual_len_cs=1400, zombies=[]), wave=3),
            dict(event("wave_refresh", 2800, previous_wave=3, actual_len_cs=1400, zombies=[]), wave=4),
            dict(event("wave_refresh", 4250, previous_wave=4, actual_len_cs=1450, zombies=[]), wave=5),
            dict(event("wave_refresh", 5003, previous_wave=5, actual_len_cs=753, zombies=[]), wave=6),
            event("round_end", 126, result="loss", waves_completed=2, loss_reason="core_lost",
                  loss_detail=dict(wave=2, clock=125, row=2, col=5, plant_type=42,
                                   cause="hammer", attacker_type=32, attacker_wave=1,
                                   attacker_x=445.0)),
        ]
        report = analyze_events(events)
        battle = format_battle_report_zh(report)
        hp = format_hp_chunks_report_zh(report)

        # plant_damaged matches attacker_type=32, row=2, attacker_x=445 -> zombie #10 (not #12 mind-controlled, not #13 x=600).
        self.assertIn(
            "；轨迹 红眼巨人#10（102 cs: x=470, 110 cs: x=458, 120 cs: x=446）",
            battle,
        )
        # plant_lost without attacker_type picks leftmost non-mind-controlled zombie in row 2 -> #11.
        self.assertIn(
            "；轨迹 普通僵尸#11（102 cs: x=395, 110 cs: x=390, 120 cs: x=385）",
            battle,
        )
        # core_lost round line matches attacker_type=32 -> zombie #10, <= 3 frames, excludes future 130 cs.
        self.assertIn(
            "战败：核心损坏早停（w2 / 125 cs 2-5 忧郁菇 砸击），攻击者 红眼巨人（出生波 w1）；"
            "轨迹 红眼巨人#10（102 cs: x=470, 110 cs: x=458, 120 cs: x=446）",
            battle,
        )
        self.assertNotIn("130 cs: x=420", battle)
        self.assertNotIn("90 cs: x=490", battle)
        self.assertIn("异常偏短波长速览：w5: 753 cs", battle)
        self.assertTrue(all(ord(ch) < 0x1F000 for ch in battle))

        # Verify hp_chunks.md line-number conservation across the whole report.
        self.assertTrue(hp.startswith(battle + "\n\n---\n"))
        hp_lines = hp.splitlines()
        matches = re.findall(r"^(.+?)（详见 hp_chunks\.md L(\d+)-L(\d+)）$", battle, re.M)
        self.assertGreaterEqual(len(matches), 5)
        for summary, first, last in matches:
            start, end = int(first), int(last)
            with self.subTest(summary=summary):
                self.assertTrue(1 <= start <= end <= len(hp_lines))
                self.assertTrue(hp_lines[start - 1].startswith("### "), hp_lines[start - 1])

    def test_trajectory_no_false_attribution_on_empty_row(self):
        report = analyze_events([
            event("extra_probe", 10, label="他路", zombies=[zombie(1, x=400, kind=0, row=1)]),
            event("anomaly", 12, kind="plant_lost", row=3, col=4, layer="core",
                  cause="unknown", confidence="unknown", zombies=[]),
        ])
        battle = format_battle_report_zh(report)
        self.assertNotIn("轨迹 ", battle)

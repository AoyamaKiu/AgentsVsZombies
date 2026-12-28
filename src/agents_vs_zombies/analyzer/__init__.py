"""Offline lineup analysis. The returned report contains only JSON values."""

from collections import Counter

from agents_vs_zombies.parser.lineup import Lineup, parse_lineup
from .combat import CHILLED_SMASH_CS, SMASH_CS, analyze_combat
from .geometry import analyze_geometry

__all__ = ["analyze_lineup", "analyze_geometry", "analyze_combat", "format_analysis_report"]


def analyze_lineup(code_or_lineup: str | Lineup) -> dict:
    board = parse_lineup(code_or_lineup) if isinstance(code_or_lineup, str) else code_or_lineup
    return dict(lineup=board.to_dict(), geometry=analyze_geometry(board),
                combat=analyze_combat(board))


def _positions(points):
    return " ".join(f"{r}-{c}" for r, c in points) or "-"


def _outcome(result):
    if not result["applicable"]:
        return "禁出"
    if result["killed_before_front"]:
        return f"击杀 c{result['death_col']} / {result['time_cs']}cs"
    return f"余 {result['remaining_hp_at_front']}"


def _bungee_lines(bungee, rules):
    threshold = rules["kill_units_exclusive"]
    counts = Counter(b["tier"] for b in bungee)
    ice = [b for b in bungee if b["tier"] == "ice_killable"]
    blind = [b for b in bungee if b["tier"] == "blind_spot"]
    lines = [
        "", "## 蹦极覆盖",
        f"炮位免疫 {counts['cob_immune']} 格，伞护 {counts['umbrella_protected']} 格，"
        f"一冰达标 {len(ice)} 格（含六曾 {sum(b['six_gloom'] for b in ice)} 格），"
        f"产阳掩护 {counts['sun_shielded']} 格，可偷盲区 {len(blind)} 格。",
    ]
    if counts["ineligible"]:
        lines.append(f"其他不可选目标 {counts['ineligible']} 格。")
    if counts["sun_shielded"]:
        points = ((b["row"], b["col"]) for b in bungee if b["tier"] == "sun_shielded")
        lines.append("产阳掩护 " + _positions(points) + "（按存在非产阳目标估计，实战保护最后一株未锁定的产阳植物）。")
    for critical, title in ((True, "主植物"), (False, "辅助层")):
        lines.append(title + "盲区 " + _positions((b["row"], b["col"]) for b in blind
                                             if b["critical"] == critical))
    # Keep melon-assisted coverage visible on immune cobs without counting
    # them as stealable or requiring an Ice-shroom to protect them.
    immune = [b for b in bungee if b["tier"] == "cob_immune" and b["ice_units"] > threshold
              and any(p["plant"] == "winter_melon" for p in b["providers"])]
    if immune or any(b["chill_sources"] for b in ice):
        lines.append(f"若冰瓜或冰豆先减速，晚冰缩短 {rules['freeze_loss_cs']} cs。二冰需超过 {threshold} 单位。")
    for b in ice + immune:
        sources = " ".join(f"{p['plant']}@{p['row']}-{p['col']}" for p in b["providers"])
        label = "（炮位免疫，仅列火力）" if b["tier"] == "cob_immune" else ""
        detail = f"一冰 {b['ice_units']} 单位"
        if b["ice_requires_winter_melon"]:
            detail += "（依赖冰瓜）"
        if b["chill_sources"]:
            detail += f"，二冰 {b['second_ice_units']} 单位"
            detail += "达标" if b["second_ice_sufficient"] else "不足"
            if b["second_ice_requires_winter_melon"]:
                detail += "（依赖冰瓜）"
            if b["secondary_freeze_risk"]:
                detail += "，晚冰有被偷风险"
        lines.append(f"- {b['row']}-{b['col']}{label}  {sources}，{detail}")
    return lines


def format_analysis_report(analysis: dict) -> str:
    board, geo, combat = (analysis[key] for key in ("lineup", "geometry", "combat"))
    inventory = geo["inventory"]
    lines = [
        f"# {board['scene']} {board['rows']}x9 阵型体检",
        f"玉米炮 {len(geo['cobs'])} 门，炮尾位置 {_positions(geo['cobs'])}",
        f"清醒植物全场合计  冰瓜 {len(inventory['winter_melon'])}  西瓜 {len(inventory['melon'])}"
        f"  忧郁菇 {len(inventory['gloom'])}  大喷菇 {len(inventory['fume'])}",
    ]
    if grave := geo.get("grave_audit"):
        outcome = "不生成新墓碑"
        if grave["spawns_at_w20"]:
            outcome = (f"覆写概率 {grave['overwrite_fraction']} "
                       f"（{100 * grave['overwrite_probability']:.6g}%）")
            if grave["high_risk"]:
                outcome += "，高风险，必定覆写植物"
        lines.append(f"w20 墓碑审计（5 至 9 列） 空地 {grave['empty_c5_c9']} 格，"
                     f"墓碑 {grave['graves_c5_c9']} 座，植物及炮位 {grave['occupied_c5_c9']} 格，{outcome}。")
    lines += _bungee_lines(geo["bungee"], geo["bungee_rules"])

    lines += ["", "## 陆路后场", "小鬼主落列 " + ", ".join(map(str, geo["imp"][0]["primary_cols"])),
              "| 路 | 鬼位防护 | 后场缺曾喷列 | 矿工暴露列 |", "|---|---|---|---|"]
    armor = {"ladder_pumpkin": "梯套", "normal_pumpkin": "南瓜", "exposed": "裸"}
    for imp, digger in zip(geo["imp"], geo["digger"]):
        zone = " ".join(f"{i['col']}{armor[i['armor']]}" for i in imp["zone"]) or "-"
        gaps = " ".join(str(i["col"]) for i in imp["cleanup"] if not i["covered"]) or "-"
        rear = " ".join(str(d["col"]) for d in digger["rear"] if d["exposed"]) or "-"
        lines.append(f"| {imp['row']} | {zone} | {gaps} | {rear if digger['applicable'] else '无矿工'} |")

    lines += ["", "## 单怪自然输出",
              "按最长攻击间隔计算，瓜仅计陆路溅射。空行以草坪左缘为终点。",
              "| 路 | 前沿列 | 全减速 | 冰车 | 橄榄 | 红眼余血 | 峰值 DPS / 列 | IO |",
              "|---|---|---|---|---|---|---|---|"]
    for row in combat["rows"]:
        g = row["giga"]
        lines.append(f"| {row['row']} | {row['front_col'] or '-'} | {'是' if row['chilled'] else '否'}"
                     f" | {_outcome(row['zomboni'])} | {_outcome(row['football'])}"
                     f" | {g['matrix'][0]['remaining_hp_at_front']} | {g['peak_dps']:.1f} / "
                     f"{g['peak_dps_col'] or '-'} | {row['io_level']} |")
    worst = ", ".join(map(str, combat["worst_rows"]))
    lines += [f"最低 IO {combat['worst_io_level']}，对应第 {worst} 路。",
              "", "## 红眼灰冰组合",
              "各格为余血/估算垫数，- 表示无输出。每冰按 400 cs，每垫按 .reanim.compiled "
              f"完整砸击周期计算（全程减速 {CHILLED_SMASH_CS} cs，未减速 {SMASH_CS} cs）。"
              "假设能在峰值区持续定住，未校验种植条件。",
              "| 路 | 灰 | 0 冰 | 1 冰 | 2 冰 | 3 冰 |", "|---|---|---|---|---|---|"]
    for row in combat["rows"]:
        for ash in range(4):
            cells = []
            for m in row["giga"]["matrix"]:
                if m["ash_count"] == ash:
                    n = m["fodder_needed"]
                    cells.append(f"{m['remaining_hp_at_front']}/{n if n is not None else '-'}")
            lines.append(f"| {row['row']} | {ash} | " + " | ".join(cells) + " |")
    return "\n".join(lines)

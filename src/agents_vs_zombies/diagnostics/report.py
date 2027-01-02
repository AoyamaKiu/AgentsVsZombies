"""Chinese Markdown and JSON views of a battle."""

from dataclasses import asdict, dataclass, field
import json

from .hp_chunk import chunk_order, main_chunk, zombie_name


@dataclass
class BattleReport:
    session: dict
    rounds: list[dict]
    warnings: list[str]

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)


_RESULTS = {"win": "胜利", "loss": "战败", "aborted": "中止", "timeout": "超时"}
_CAUSES = {"bungee": "蹦极抓取", "crushed": "压扁", "eating": "啃食", "hammer": "砸击",
           "drive_over": "碾压", "unknown": "原因不明"}
_CONFIDENCE = {"high": "高", "low": "低", "unknown": "未知"}


_LAYERS = {"core": "核心", "support": "支撑", "armor": "护甲"}

# SeedType (0..47) Chinese display names matching:
# https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/master/ConstEnums.h#L1010-L1060
PLANT_NAMES_ZH: dict[int, str] = {
    0: "豌豆射手",
    1: "向日葵",
    2: "樱桃炸弹",
    3: "坚果",
    4: "土豆地雷",
    5: "寒冰射手",
    6: "大嘴花",
    7: "双发射手",
    8: "小喷菇",
    9: "阳光菇",
    10: "大喷菇",
    11: "墓碑吞噬者",
    12: "魅惑菇",
    13: "胆小菇",
    14: "寒冰菇",
    15: "毁灭菇",
    16: "睡莲",
    17: "窝瓜",
    18: "三线射手",
    19: "缠绕海草",
    20: "火爆辣椒",
    21: "地刺",
    22: "火炬树桩",
    23: "高坚果",
    24: "海蘑菇",
    25: "路灯花",
    26: "仙人掌",
    27: "三叶草",
    28: "双向射手",
    29: "杨桃",
    30: "南瓜头",
    31: "磁力菇",
    32: "卷心菜投手",
    33: "花盆",
    34: "玉米投手",
    35: "咖啡豆",
    36: "大蒜",
    37: "叶子保护伞",
    38: "金盏花",
    39: "西瓜投手",
    40: "机枪射手",
    41: "双子向日葵",
    42: "忧郁菇",
    43: "香蒲",
    44: "冰瓜",
    45: "吸金磁",
    46: "地刺王",
    47: "玉米炮",
}


def plant_name(plant_type: int | None) -> str:
    if plant_type is None:
        return "未知植物"
    if type(plant_type) is int and plant_type in PLANT_NAMES_ZH:
        return PLANT_NAMES_ZH[plant_type]
    return f"植物#{plant_type}"


def format_loss_reason_zh(loss_reason: str | None, loss_detail: dict | None = None,
                          *, scene: str | None = None, include_attacker: bool = False) -> str | None:
    """Format a plain-text Chinese loss reason line (zero Emoji, GBK-safe)."""
    if not loss_reason:
        return None
    if loss_reason == "core_lost":
        if isinstance(loss_detail, dict):
            wave = loss_detail.get("wave", "?")
            clock = loss_detail.get("clock", "?")
            row = loss_detail.get("row", "?")
            col = loss_detail.get("col", "?")
            pname = plant_name(loss_detail.get("plant_type"))
            cause = _CAUSES.get(loss_detail.get("cause"), "原因不明")
            text = f"战败：核心损坏早停（w{wave} / {clock} cs {row}-{col} {pname} {cause}）"
            if include_attacker and loss_detail.get("attacker_type") is not None:
                attacker = zombie_name(loss_detail["attacker_type"])
                awave = format_wave_label(loss_detail.get("attacker_wave"), scene)
                text += f"，攻击者 {attacker}（出生波 {awave}）"
            return text
        return "战败：核心损坏早停"
    if loss_reason == "brains_eaten":
        if isinstance(loss_detail, dict) and ("wave" in loss_detail or "clock" in loss_detail):
            wave = loss_detail.get("wave", "?")
            clock = loss_detail.get("clock", "?")
            return f"战败：僵尸进屋（w{wave} / {clock} cs）"
        return "战败：僵尸进屋"
    return f"战败：{loss_reason}"


def format_wave_label(wave, scene=None, total_waves=20):
    # https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Board.cpp#L4826-L5000
    # Final ambush spawns use the incremented mCurrentWave. Keep the one-based ID for grouping.
    if type(wave) is not int or wave == 0 or wave > total_waves + 1:
        return "w?"
    if wave == total_waves + 1:
        source = {"PE": "珊瑚", "FE": "珊瑚", "NE": "墓碑", "RE": "空降", "ME": "空降"}
        return f"w{total_waves}({source.get(scene, '伏击')})"
    return f"w{wave}"


def _anomaly(e, scene):
    kind = e["kind"]
    if kind in ("avz_error", "avz_warn"):
        label = "错误" if kind == "avz_error" else "警告"
        return f"AvZ {label}（{kind}）{' '.join(e['message'].splitlines())}"
    if kind not in ("plant_lost", "plant_damaged"):
        return kind
    action = "损失" if kind == "plant_lost" else f"受损 {e.get('damage', '?')} HP"
    layer = _LAYERS.get(e.get("layer"), "植物")
    attacker = e.get("attacker_type")
    source = "未知" if attacker is None else f"{zombie_name(attacker)}（出生波 {format_wave_label(e.get('attacker_wave'), scene)}）"
    cause = _CAUSES.get(e.get("cause"), "原因不明")
    confidence = _CONFIDENCE.get(e.get("confidence"), "未知")
    return (f"{e['row']}-{e['col']} {layer}{action}（{kind}），{cause}，"
            f"攻击者 {source}，置信度{confidence}")


def _outliers(sample, seen, scene, delta=None):
    if not sample:
        return
    for c in sample["outliers"]:
        key = frozenset(c.zombie_ids)
        if key in seen:
            continue
        seen.add(key)
        main = main_chunk(sample["chunks"], c)
        change = ""
        if delta and all(i in delta["by_id"] for i in c.zombie_ids):
            loss = sum(delta["by_id"][i] for i in c.zombie_ids)
            change = f"，该块净减 {loss} HP"
        yield (f"疑似漏炸，第 {c.row} 路 {c.zombie_name}（出生波 {format_wave_label(c.from_wave, scene)}），"
               f"主群 ×{main.count} 均血 {main.hp_mean:.0f}，离群 ×{c.count} 均血 {c.hp_mean:.0f}"
               f"（x={c.x_left:g} 至 {c.x_right:g}）{change}")


def _format_trajectory(traj: dict | None) -> str | None:
    if not isinstance(traj, dict):
        return None
    points = traj.get("points")
    if not points:
        return None
    label = f"{zombie_name(traj['zombie_type'])}#{traj['zombie_id']}"
    coords = ", ".join(f"{p['clock']} cs: x={p['x']:g}" for p in points)
    return f"轨迹 {label}（{coords}）"


def _format_short_waves(short_waves: list[dict] | None) -> str | None:
    if not short_waves:
        return None
    items = []
    for item in short_waves:
        length = item["actual_len_cs"]
        len_str = str(length) if type(length) is int else f"{length:g}"
        items.append(f"w{item['wave']}: {len_str} cs")
    return f"异常偏短波长速览：{'、'.join(items)}"


def _details(r, scene):
    """Pair each summary line with its source event or impact, if any."""
    round_loss = format_loss_reason_zh(r.get("loss_reason"), r.get("loss_detail"),
                                       scene=scene, include_attacker=True)
    if round_loss:
        if r.get("loss_reason") == "core_lost":
            traj = _format_trajectory(r.get("loss_trajectory"))
            if traj:
                round_loss += f"；{traj}"
        yield _loss_checkpoint(r), round_loss
    short_summary = _format_short_waves(r.get("short_waves"))
    if short_summary:
        yield None, short_summary
    seen = set()
    repeated = {}
    for e in r["timeline"]:
        when = f"w{e.get('wave', '?')} / {e['clock']} cs"
        kind = e["event"]
        if kind == "anomaly":
            detail = _anomaly(e, scene)
            if e["kind"] in ("plant_damaged", "avz_warn", "avz_error"):
                repeated[detail] = repeated.get(detail, 0) + 1
                if repeated[detail] > 1:
                    continue
            line = f"{when} {detail}"
            if e["kind"] in ("plant_lost", "plant_damaged"):
                traj = _format_trajectory(e.get("trajectory"))
                if traj:
                    line += f"；{traj}"
            yield e, line
        elif kind == "harness_error":
            yield None, f"脚手架错误 {e['message']}"
        elif kind == "wave_refresh" and e["abnormal"]:
            mode = "超时刷新" if e["trigger_mode"] == "timeout" else "长波"
            yield e, (f"w{e['previous_wave']} → w{e['wave']} {mode}，波长 {e['actual_len_cs']} cs，"
                      f"阳光 {e.get('sun', '?')}，存冰 {len(e.get('stored_ice_cells', []))} 格")
        elif kind == "incident_capture":
            evidence = e.get("image_path", e.get("bmp_path")) if e["ok"] else "失败，" + e["error"]
            yield None, f"{when} 事故截图 {evidence}"
        elif kind == "extra_probe" and e.get("sample"):
            count = e["sample"]["raw_count"]
            yield e, f"{when} 探针 {e.get('label', '')}，存活 {count} 只"
    duplicates = sum(n - 1 for n in repeated.values())
    if duplicates:
        yield None, f"另有 {duplicates} 条重复受损或日志记录，详见 JSON。"
    impacts = [s for s in r["snapshots"] if s["op_ids"]]
    if impacts:
        missing = sum(s["delta"] is None for s in impacts)
        yield None, f"生效快照 {len(impacts)} 组，前后帧缺失 {missing} 组"
    for s in impacts:
        for detail in _outliers(s["post"], seen, scene, s["delta"]):
            loss = f"，原群净减 {s['delta']['hp_loss']} HP" if s["delta"] else ""
            yield s, f"{s['clock']} cs 操作 {s['op_ids']} {detail}{loss}"
    for e in r["timeline"]:
        for detail in _outliers(e.get("sample"), seen, scene):
            yield e, f"{e['clock']} cs {detail}"
    for op in r["compound_ops"]:
        net = f"原群净减 {op['delta']['hp_loss']} HP" if op["delta"] else "缺帧"
        yield None, f"复合操作 {op['label']}（{op['pre_clock']} 至 {op['post_clock']} cs）{net}"
    for balloon in r.get("low_altitude_balloons", []):
        yield None, (f"低空气球，第 {balloon['row']} 路，最近 x={balloon['x']:g} px"
                     f"（{balloon['clock']} cs，ID {balloon['id']}）")
    for row, item in sorted(r["min_clearance"].items(), key=lambda pair: pair[1]["gap"])[:3]:
        yield None, f"第 {row} 路最小前线净距 {item['gap']:g} px（{item['clock']} cs）"


def _loss_checkpoint(r):
    detail = r.get("loss_detail")
    if r.get("loss_reason") != "core_lost" or not isinstance(detail, dict):
        return None
    for e in r["timeline"]:
        if (e["event"] == "anomaly" and e["kind"] == "plant_lost" and e.get("layer") == "core"
                and e.get("sample") is not None
                and all(key in detail and e.get(key) == detail[key] for key in ("wave", "clock", "row", "col"))):
            return e
    return None


_Span = tuple[int, int]


@dataclass
class _RoundIndex:
    # Identity distinguishes simultaneous events. The report retains all original objects.
    by_source: dict[int, _Span] = field(default_factory=dict)
    by_wave: dict[int, _Span] = field(default_factory=dict)

    def add(self, sources, wave, start, end):
        for source in sources:
            self.by_source[id(source)] = (start, end)
        if wave is not None:
            first = self.by_wave.get(wave, (start, end))[0]
            self.by_wave[wave] = first, end


def _cob_initialization(timeline):
    start = next((e for e in timeline if e["event"] == "round_start"), None)
    if not start or "cobs_reset_executed" not in start:
        return None
    status = "已执行" if start["cobs_reset_executed"] else "未执行"
    parts = [f"玉米炮初始化{status}"]
    if "cob_count" in start:
        parts.append(f"共 {start['cob_count']} 门")
    if "cobs_reset" in start:
        parts.append(f"清零倒计时 {start['cobs_reset']} 门")
    if "cobs_reset_skipped" in start:
        parts.append(f"跳过 {start['cobs_reset_skipped']} 门")
    if start.get("cobs_reset_reason"):
        parts.append(f"原因 {start['cobs_reset_reason']}")
    return "，".join(parts) + "。"


def _battle_lines(report, indexes):
    links = {}
    wave_lines = {}
    s = report.session
    scene = s.get("scene_name")
    result = _RESULTS.get(s["result"], s["result"])
    sun = "未知" if s["sun_delta"] is None else f"{s['sun_delta']:+d}"
    lines = ["# 战斗报告", "",
             f"会话{result}，共 {s['total_waves']} 波，新增 {s.get('total_flags', '?')} 旗，阳光变化 {sun}，"
             f"核心损失 {s['core_losses']} 株。"]
    session_loss = format_loss_reason_zh(s.get("loss_reason"), s.get("loss_detail"),
                                         scene=scene, include_attacker=True)
    if session_loss:
        lines.append(session_loss)
    lines.extend(f"- {warning}" for warning in report.warnings)
    for r, index in zip(report.rounds, indexes, strict=True):
        result = _RESULTS.get(r["result"], r["result"])
        title = f"第 {r['round_index']} 轮（{result}）" if r["round_index"] else "会话日志"
        lines.extend(["", f"## {title}", ""])
        if r["round_index"]:
            sun = "未知" if r["sun_delta"] is None else f"{r['sun_delta']:+d}"
            before = r["flags_before"] if r["flags_before"] is not None else "?"
            after = r["flags_after"] if r["flags_after"] is not None else "?"
            lines.append(f"{r['waves']} 波，旗数 {before} → {after}，阳光变化 {sun}，"
                         f"核心损失 {r['core_losses']} 株。")
            if initialization := _cob_initialization(r["timeline"]):
                lines.append(f"- {initialization}")
        for source, line in _details(r, scene):
            if source is not None and id(source) in index.by_source:
                links[len(lines)] = index.by_source[id(source)]
            lines.append(f"- {line}")
        if index.by_wave:
            wave_lines[len(lines)] = index.by_wave
            lines.append("- 血量块明细索引（hp_chunks.md）：")

    # Reserve every index line before measuring the embedded report, including multiline warnings.
    offset = len(("\n".join(lines) + "\n").splitlines())

    def location(span):
        start, end = span
        return f"L{offset + start}-L{offset + end}"

    for i, span in links.items():
        lines[i] += f"（详见 hp_chunks.md {location(span)}）"
    for i, waves in wave_lines.items():
        lines[i] += " | ".join(f"w{wave} {location(span)}" for wave, span in sorted(waves.items()))
    return lines, offset


_REASONS = {"default_blacklist": "默认黑名单", "extra_blacklist": "手动黑名单",
            "rear_auto_blacklist": "后场自动", "firezone_fodder": "火力区炮灰"}


def _format_chunk_table(sample: dict | None, scene) -> list[str]:
    if sample is None:
        return ["（缺帧）"]
    outlier_ids = {frozenset(c.zombie_ids) for c in sample["outliers"]}
    lines = []
    if excluded := sample.get("excluded_count"):
        raw = sample["raw_count"]
        reasons = sample["excluded_by_reason"]
        detail = "、".join(f"{label} {reasons[key]}" for key, label in _REASONS.items() if key in reasons)
        lines.append(f"- 已排除 {excluded} 只僵尸（{detail}；原始存活 {raw} 只，展示 {raw - excluded} 只）")
    for z in sample.get("low_altitude_balloons", []):
        lines.append(f"- 低空气球，第 {z['row']} 路，x={z['x']:g} px（ID {z['id']}）")
    clearance = sample.get("clearance") or {}
    if clearance:
        gaps = "，".join(f"{row}路 {gap:g}px" for row, gap in sorted(clearance.items()))
        lines.append(f"- 前线净距：{gaps}")
    if not sample["chunks"]:
        return lines or ["（空场或无存活僵尸）"]
    lines.extend([
        "",
        "| 行 | 兵种 | 出生波 | 数量 | 血量均值（最小..最大） | x 左..均..右 | 状态 | 标记 |",
        "| :---: | :--- | :---: | :---: | :--- | :--- | :--- | :--- |",
    ])
    for c in sorted(sample["chunks"], key=chunk_order):
        hp_str = f"{c.hp_mean:.0f}" if c.hp_min == c.hp_max else f"{c.hp_mean:.0f}（{c.hp_min}..{c.hp_max}）"
        if c.shield_max > 0:
            shield = str(c.shield_max) if c.shield_min == c.shield_max else f"{c.shield_min}..{c.shield_max}"
            hp_str += f"(+{shield}盾)"
        x_str = f"{c.x_left:.1f}..{c.x_mean:.1f}..{c.x_right:.1f}"
        flags = "、".join(f"{k}×{v}" for k, v in c.flags_summary.items()) or "-"
        tag = "疑似漏炸" if frozenset(c.zombie_ids) in outlier_ids else "-"
        if c.dying_head:
            tag = "濒死排头"
        lines.append(
            f"| {c.row} | {c.zombie_name} | {format_wave_label(c.from_wave, scene)} | ×{c.count} | {hp_str} | {x_str} | {flags} | {tag} |"
        )
    return lines


def _describe_op(ev: dict) -> str:
    kind = ev.get("kind", "")
    op_id = ev.get("op_id", "?")
    if kind == "cob":
        src = f"{ev.get('row', '?')}-{ev.get('col', '?')}"
        dst = f"({ev.get('target_row', '?')},{ev.get('target_col', '?'):g})" if isinstance(ev.get("target_col"), (int, float)) else f"({ev.get('target_row', '?')},{ev.get('target_col', '?')})"
        return f"炮#{op_id} {src}->{dst}"
    pos = f"({ev.get('row', '?')},{ev.get('col', '?')})"
    label = {"special": "灰烬/冰", "squished_special": "受压触发", "squash": "窝瓜",
             "wakeup": "咖啡唤醒"}.get(kind, kind or "操作")
    return f"{label}#{op_id} {pos}"


def _checkpoint_label(ev: dict) -> str:
    kind = ev["event"]
    if kind == "op_impact":
        return f"@生效 {_describe_op(ev)}"
    if kind == "wave_refresh":
        return f"@刷新 w{ev.get('previous_wave', '?')}->w{ev.get('wave', '?')}"
    if kind == "anomaly":
        label = f"@异常 {ev.get('kind', '')}"
        if ev.get("kind") in ("plant_damaged", "plant_lost"):
            layer = _LAYERS.get(ev.get("layer"), "植物")
            label += f" {ev.get('row', '?')}-{ev.get('col', '?')} {layer}"
            if ev["kind"] == "plant_damaged":
                if "merged_count" in ev:
                    label += (f"（合并 {ev['merged_count']} 次，累计 -{ev['damage']} HP，"
                              f"{ev['first_clock']}..{ev['last_clock']} cs）")
                else:
                    label += f" -{ev.get('damage', '?')} HP"
        return label
    if kind == "extra_probe":
        return f"@探针 {ev.get('label', '')}"
    return f"@{kind}"


def _checkpoints(timeline):
    """Keep the last sample of each damage streak and all original events it represents."""
    active = {}
    output = []
    for ev in timeline:
        key = ev.get("plant_id")
        if key is None:
            key = (ev.get("row"), ev.get("col"), ev.get("layer"))
        anomaly = ev["event"] == "anomaly"
        if anomaly and ev.get("kind") == "plant_lost":
            active.pop(key, None)
        if ev.get("sample") is None:
            continue
        sources = [ev]
        if anomaly and ev.get("kind") == "plant_damaged" and type(ev.get("damage")) is int:
            first = ev.get("first_clock", ev["clock"])
            last = ev.get("last_clock", ev["clock"])
            if key in active:
                index = active[key]
                prev, previous_sources = output[index]
                if 0 <= first - prev.get("last_clock", prev["clock"]) <= 50:
                    sources = previous_sources
                    sources.append(ev)
                    ev = dict(ev, merged_count=prev.get("merged_count", 1) + 1,
                              damage=prev["damage"] + ev["damage"],
                              first_clock=prev.get("first_clock", prev["clock"]), last_clock=last)
                    output[index] = None
            active[key] = len(output)
        output.append((ev, sources))
    return [entry for entry in output if entry is not None]


def _hp_details(report):
    scene = report.session.get("scene_name")
    lines = ["", "---", "", "# 血量块（HpChunk）逐检查点明细"]
    indexes = []
    for r in report.rounds:
        index = _RoundIndex()
        indexes.append(index)
        if not r["round_index"]:
            continue
        lines.extend(["", f"## 第 {r['round_index']} 轮"])
        # Build snapshot_id -> (wave, source_labels) lookup from timeline events
        snap_meta: dict[int, tuple[int | None, list[str]]] = {}
        for ev in r["timeline"]:
            sid = ev.get("snapshot_id")
            if sid is None:
                continue
            wave = ev.get("wave")
            label = _checkpoint_label(ev)
            cur_wave, labels = snap_meta.setdefault(sid, (wave, []))
            if cur_wave is None and wave is not None:
                snap_meta[sid] = (wave, labels)
            if label not in labels:
                labels.append(label)

        impacts = [(s, [s]) for s in r["snapshots"] if s["op_ids"]]
        checkpoints = _checkpoints(r["timeline"])
        if not impacts and not checkpoints:
            lines.append("（无生效快照）")
        for s, sources in sorted(impacts + checkpoints, key=lambda item: item[0]["clock"]):
            lines.append("")
            start = len(lines) + 1
            if "sample" in s:
                wave = s.get("wave")
                title = " ".join(_checkpoint_label(s).splitlines())
                lines.extend([f"### w{wave if wave is not None else '?'} / {s['clock']} cs · {title}", ""])
                lines.extend(_format_chunk_table(s["sample"], scene))
                index.add(sources, wave, start, len(lines))
                continue
            wave, labels = snap_meta.get(s.get("snapshot_id"), (None, []))
            wave_str = f"w{wave}" if wave is not None else "w?"
            src_str = "；".join(labels) if labels else f"@生效 操作 {s['op_ids']}"
            src_str = " ".join(src_str.splitlines())
            delta = s.get("delta")
            if delta is None:
                delta_str = "前后帧缺失"
            else:
                delta_str = (f"原群净减 {delta['hp_loss']} HP，消失 {len(delta['disappeared'])} 只，"
                             f"新增 {len(delta['appeared'])} 只")
            lines.extend([
                f"### {wave_str} / {s['clock']} cs · {src_str}（{delta_str}）",
                "",
                "**生效前（t-1 cs）**",
            ])
            lines.extend(_format_chunk_table(s.get("pre"), scene))
            lines.extend(["", "**生效后（t+1 cs）**"])
            lines.extend(_format_chunk_table(s.get("post"), scene))
            index.add(sources, wave, start, len(lines))
    return lines, indexes


def _render_reports(report):
    details, indexes = _hp_details(report)
    header, offset = _battle_lines(report, indexes)
    battle = "\n".join(header)
    hp = battle + "\n" + "\n".join(details)
    hp_lines = hp.splitlines()
    assert len(hp_lines) == offset + len(details)
    for index in indexes:
        for first, last in (*index.by_source.values(), *index.by_wave.values()):
            start, end = offset + first, offset + last
            assert 1 <= start <= end <= len(hp_lines)
            assert hp_lines[start - 1].startswith("### ")
    return battle, hp


def format_battle_report_zh(report: BattleReport) -> str:
    return _render_reports(report)[0]


def format_hp_chunks_report_zh(report: BattleReport) -> str:
    """Full checkpoint-by-checkpoint HpChunk (血量块) Chinese Markdown report."""
    return _render_reports(report)[1]

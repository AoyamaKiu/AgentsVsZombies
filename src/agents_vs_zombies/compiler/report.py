"""Plain text and structured output for the offline checker."""
from dataclasses import dataclass, field
import json

from .ir import PlanOp


@dataclass
class PlanReport:
    scene: str
    cob_count: int
    duration_cs: int
    repeat: bool
    winter_rows: list[int]
    sun_start: int | None
    sun_spent: int = 0
    cob_reuse_margin: int | None = None
    errors: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    advisories: list[dict] = field(default_factory=list)
    waves: list[dict] = field(default_factory=list)
    cob_timeline: list[dict] = field(default_factory=list)
    card_ledger: list[dict] = field(default_factory=list)
    transition_cs: int = 0
    ice_schedule: list[dict] = field(default_factory=list)
    # Display metadata stays outside the public JSON schema.
    rear_covered: dict[int, list[str]] = field(default_factory=dict, repr=False)
    _ops: dict[tuple[int, int], tuple[PlanOp, ...]] = field(default_factory=dict, repr=False)
    _smashes: set[tuple[int, int, int, int, str]] = field(default_factory=set, repr=False)
    _carry_hits: dict[tuple[int, int, int, int, str], dict] = field(default_factory=dict, repr=False)

    @property
    def pessimistic_cob_margin_cs(self):
        return min((e["pessimistic_margin_cs"] for e in self.cob_timeline
                    if e.get("pessimistic_margin_cs") is not None), default=None)

    @property
    def min_w20_len_cs(self):
        return max((e["min_w20_len_cs"] for e in self.errors
                    if e["code"] == "COB_CD_WRAP"), default=None)

    @property
    def timing_windows(self):
        return [dict(window, wave=w["wave"]) for w in self.waves for window in w["windows"]]

    @property
    def sun_balance(self):
        return None if self.sun_start is None else self.sun_start - self.sun_spent

    def to_dict(self):
        # Preserve the top-level schema. Refill clocks live on their wave.
        data = {k: v for k, v in vars(self).items()
                if not k.startswith("_") and k not in ("rear_covered", "ice_schedule")}
        return dict(data, sun_balance=self.sun_balance)

    def to_json(self):
        return json.dumps(self.to_dict(), ensure_ascii=False, allow_nan=False)

    def alert(self, level, code, message, wave=None, t=None, **details):
        bucket = (self.errors, self.warnings, self.advisories)[level]
        bucket.append(dict(code=code, wave=wave, t=t, message=message, **details))


def format_report(report: PlanReport, waves: set[int] | None = None):
    margin = report.cob_reuse_margin
    balance = "unspecified" if report.sun_balance is None else report.sun_balance
    lines = [f"{report.scene} | {report.duration_cs} cs | repeat={report.repeat} | "
             f"P0={len(report.errors)} P1={len(report.warnings)} P2={len(report.advisories)}",
             f"Cobs={report.cob_count} margin=" + ("n/a" if margin is None else f"{margin:+d} cs"),
             f"Sun spent={report.sun_spent} balance={balance} | Winter rows={report.winter_rows}"]
    lines.append(f"短波炮余量={report.pessimistic_cob_margin_cs} cs")
    for level, issues in enumerate((report.errors, report.warnings, report.advisories)):
        # Collapse identical checks across a cycle for interactive reading.
        # JSON keeps the complete chronological list of individual alerts.
        grouped = {}
        for issue in issues:
            if waves is not None and issue["wave"] is not None and issue["wave"] not in waves:
                continue
            key = issue["code"], issue["t"], issue["message"]
            grouped.setdefault(key, []).append(issue["wave"])
        for (code, t, message), numbers in grouped.items():
            where = " w" + ",".join(map(str, numbers)) if numbers[0] else ""
            if t is not None:
                where += f" {t:+d}cs"
            lines.append(f"P{level}{where} {code}  {message}")
    lines.append("Resources (absolute cs)")
    for shot in report.cob_timeline:
        if waves is not None and shot["wave"] not in waves:
            continue
        lines.append(f"  w{shot['wave']} {shot['cob']} -> {shot['target']} fire={shot['fire_cs']} "
                     f"ready={shot['ready_cs']} margin={shot['margin_cs']} "
                     f"short={shot['pessimistic_margin_cs']} flight={shot['flight_cs']}")
    for use in report.card_ledger:
        if waves is not None and use["wave"] not in waves:
            continue
        lines.append(f"  w{use['wave']} {use['card']} use={use['use_cs']} ready={use['ready_cs']} "
                     f"margin={use['margin_cs']} short={use['pessimistic_margin_cs']} cost={use['cost']}" +
                     (f" balance={use['balance']}" if use["balance"] is not None else ""))
    for wake in report.ice_schedule:
        if waves is None or wake["wave"] in waves:
            lines.append(f"  w{wake['wave']} 存冰 #{wake['wake_index']} ready={wake['ready_cs']} "
                         f"needed={wake['needed_by_cs']} margin={wake['margin_cs']:+d} cs")
    lines.append("Free movement by row (mX px / column), conditional on survival")
    for wave in report.waves:
        if waves is not None and wave["wave"] not in waves:
            continue
        lines.append(f"w{wave['wave']} start={wave['start_cs']} length={wave['wavelength']} cs "
                     f"波长区间=[{wave['min_len']},{wave['max_len']}] {wave['pressure']}")
        for lane in wave.get("zomboni_rows", ()):
            lines.append(f"  冰车触线 {lane['row']}-{lane['col']} {lane['plant']} "
                         f"+{lane['upper_bound_cs']} cs")
        for win in wave["windows"]:
            bounds = "无全覆窗口" if win["t_min"] is None else (
                f"[{win['t_min']},{win['t_max']}] 左右余量={win['left_margin_cs']}/{win['right_margin_cs']} cs")
            lines.append(f"  {win['t']:+d} {win['op']} r{win['row']} 安全窗 {bounds} ({win['status']})")
        for snap in wave["snapshots"]:
            lines.append(f"  {snap['t']:+d} {' '.join(snap['events'])}")
            for row, enemies in snap["rows"].items():
                entries = [f"{name} {p['x'][0]}..{p['x'][1]}/{p['col'][0]}..{p['col'][1]}"
                           for name, p in enemies.items()]
                if entries:
                    lines.append(f"    r{row} " + "  ".join(entries))
            for carry in snap["carry"]:
                lines.append(f"    w{carry['from_wave']} r{carry['row']} {carry['name']} "
                             f"x={carry['x']} HP={carry['hp']}..{carry['max_hp']}")
        for result in wave["ending"]:
            lines.append(f"  r{result['row']} {result['name']} damage={result['damage']} "
                             f"full={result['guaranteed']} required={result['required']} HP "
                             f"自然={result['natural_damage']} 持续={result['sustained_damage']}")
    return "\n".join(lines)


_CODE_LABELS_ZH = {
    "IMP_EAT_WINDOW": "半血投掷小鬼可能啃穿后场",
    "DIGGER_TUNNEL_LEFT_MISS": "穿地炸点漏掉地下矿工左界",
    "COB_CD_WRAP": "跨轮炮冷却不足",
    "EARLY_REFRESH_OVERRUN": "操作可能晚于下一波刷新",
    "EARLY_REFRESH_COB_CD": "提前刷新后炮冷却不足",
    "EARLY_REFRESH_CARD_CD": "提前刷新后卡片冷却不足",
    "EARLY_REFRESH_STORED_ICE_DEFICIT": "提前刷新后存冰不足",
    "LATE_REFRESH_SMASH_LINE": "延迟刷新时巨人触线",
    "ACTIVATION_DELAY": "生效延迟超窗",
    "FRAGILE_TIMING": "微抖动风险 FRAGILE_TIMING",
    "W20_MANUAL_ENDING": "终波缺少无人值守收尾",
    "NO_COB": "阵型缺少玉米炮",
    "COB_CD": "炮循环冷却不足（< 3475 cs）",
    "CARD_CD": "卡片冷却无法闭合",
    "ENDING_DAMAGE": "收尾总伤害不足（可能留残血巨人）",
    "ENDING_NATURAL_OUTPUT": "收尾依赖自然输出",
    "ENDING_PARTIAL": "收尾仅部分区间命中（高危漏杀）",
    "PHASE_DANCER_RISING": "伴舞破土期判定盒裁剪（易漏炸）",
    "FLAG_SHIFT": "旗帜波右移 +40 px 漏炸风险",
    "BLAST_COVERAGE": "炸点区间部分覆盖或漏覆",
    "SMASH_LINE": "跨波残血巨人触及砸炮/垫材线",
    "POLE_VAULT": "撑杆跳越垫材落点压进炮位",
    "FRONT_BACKUP": "舞王前伴舞生在被动垫材左侧",
    "DIGGER_CLEANUP": "收尾误将后场忧郁可清的矿工计入目标",
    "PAID_SHOVEL": "无谓铲除已付费高血量防线植物",
    "GAME_SPEED": "运行倍速过高（> 5x 易发帧异常）",
    "STORED_ICE": "依赖存冰（需核对补冰站位与阳光）",
    "ICE_STOCK_IDLE": "开局存冰位已满，前三波双冰卡闲置",
    "STORED_ICE_DEFICIT": "存冰补给不足",
    "SUN": "阳光预算不足（未计自然产阳）",
    "COB_SWAP": "无巨人轮次可趁装填期原地换受损炮（945 cs）",
}


def _compress_waves(waves: list[int | None]) -> str:
    nums = sorted({w for w in waves if isinstance(w, int)})
    if not nums:
        return "全局"
    ranges: list[str] = []
    start = prev = nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
        else:
            ranges.append(f"w{start}" if start == prev else f"w{start}-{prev}")
            start = prev = n
    ranges.append(f"w{start}" if start == prev else f"w{start}-{prev}")
    return ", ".join(ranges)


def format_summary_zh(report: PlanReport) -> str:
    """Human-readable concise Chinese summary for terminal logs."""
    verdict = "通过（无 P0 硬伤）" if not report.errors else f"未通过（存在 {len(report.errors)} 项 P0 硬伤）"
    margin = "未触发复用" if report.cob_reuse_margin is None else f"{report.cob_reuse_margin:+d} cs"
    balance = "未设初始阳光" if report.sun_balance is None else f"余 {report.sun_balance}"
    winter = "无" if not report.winter_rows else "、".join(f"{r}路" for r in report.winter_rows)

    lines = [
        f"=== 棋盘推演中文总结 [{verdict}] ===",
        f"概况: 场地={report.scene} | 总时长={report.duration_cs} cs | 跨轮闭合={'是' if report.repeat else '否'} | "
        f"P0={len(report.errors)} P1={len(report.warnings)} P2={len(report.advisories)}",
        f"资源: 玉米炮={report.cob_count} 门（复用余量 {margin}） | 阳光支出={report.sun_spent}（{balance}） | 冰瓜减速行={winter}",
    ]

    if report.waves:
        first = report.waves[0]
        shortest = sum(w["min_len"] for w in report.waves)
        longest = sum(w["max_len"] for w in report.waves)
        short = report.pessimistic_cob_margin_cs
        text = "未复用" if short is None else f"{short:+d} cs"
        lines.append(f"压力={first['pressure']} | 总时长区间 [{shortest},{longest}] cs | "
                     f"短波炮余量 {text} | 抖动 +/-{first['jitter_cs']} cs")
        windows = report.timing_windows
        valid = [w for w in windows if w["t_min"] is not None]
        if valid:
            w = min(valid, key=lambda x: min(x["left_margin_cs"], x["right_margin_cs"]))
            lines.append(f"最窄余量 w{w['wave']}{w['t']:+d} {w['op']} 安全窗 [{w['t_min']},{w['t_max']}]，"
                         f"左右余量 {w['left_margin_cs']}/{w['right_margin_cs']} cs")
        if len(valid) < len(windows):
            lines.append(f"无全覆窗口 {len(windows)-len(valid)} 项，详见 --detail")

    # P0: list every distinct hard error clearly
    lines.append("")
    lines.append(f"[P0 硬伤（必须修复，共 {len(report.errors)} 条）]")
    if not report.errors:
        lines.append("  无")
    else:
        grouped_p0: dict[tuple[str, str], list[int | None]] = {}
        for issue in report.errors:
            grouped_p0.setdefault((issue["code"], issue["message"]), []).append(issue["wave"])
        for (code, msg), ws in grouped_p0.items():
            label = _CODE_LABELS_ZH.get(code, code)
            lines.append(f"  - {label} [{_compress_waves(ws)}]: {msg}")

    # P1: aggregate by alert code so logs stay compact and scannable
    lines.append("")
    lines.append(f"[P1 风险提醒（共 {len(report.warnings)} 条，按类别汇总）]")
    if not report.warnings:
        lines.append("  无")
    else:
        by_code: dict[str, list[dict]] = {}
        for issue in report.warnings:
            by_code.setdefault(issue["code"], []).append(issue)
        for code, items in by_code.items():
            label = _CODE_LABELS_ZH.get(code, code)
            where = _compress_waves([i["wave"] for i in items])
            sample = items[0]["message"]
            if (len(sample) > 90 and code not in ("IMP_EAT_WINDOW", "STORED_ICE_DEFICIT")
                    and not code.startswith("EARLY_REFRESH_")):
                sample = sample[:87] + "..."
            lines.append(f"  - {label}（{len(items)} 处，涉及 {where}）")
            lines.append(f"    示例: {sample}")

    # P2: advisories
    lines.append("")
    lines.append(f"[P2 运行与资源建议（共 {len(report.advisories)} 条）]")
    if not report.advisories:
        lines.append("  无")
    else:
        by_code_p2: dict[str, list[dict]] = {}
        for issue in report.advisories:
            by_code_p2.setdefault(issue["code"], []).append(issue)
        for code, items in by_code_p2.items():
            label = _CODE_LABELS_ZH.get(code, code)
            where = _compress_waves([i["wave"] for i in items])
            lines.append(f"  - {label}（{where}）")

    lines.append("")
    lines.append("提示: 先从总结锁定目标波，再用 --chunks --waves <selector> 查看血量块。"
                 "--detail 查看逐波坐标与时间轴，--json 输出完整 JSON。")
    return "\n".join(lines)

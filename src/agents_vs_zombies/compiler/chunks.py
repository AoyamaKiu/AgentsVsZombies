"""Compact, lossless partition of conditional movement envelopes by snapshot."""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace

from agents_vs_zombies.analyzer.combat import FOOTBALL, GARG_HP, GIGA, ZOMBONI
from agents_vs_zombies.diagnostics.hp_chunk import _MAX_GAP, hp_tolerance
from .ir import _compact_ops
from .pvzt import _compact_selector, _format_op
from .report import PlanReport

# Body + Type-1 armor (Zombie.eff_hp), Survival mode.
# docs/knowledge/01-entities-and-numbers.md:L233-260, analyzer/combat.py:L32-35
# https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Zombie.cpp#L167-L608
EFFECTIVE_HP = {
    "pole": 500, "zomboni": ZOMBONI.hp, "dancing": 500, "backup": 270,
    "dolphin": 500, "football": FOOTBALL.hp, "garg": GARG_HP, "giga": GIGA.hp,
    "digger": 270 + 100, "imp": 270,
}


@dataclass(frozen=True, slots=True)
class _Member:
    row: int
    name: str
    age: int  # current wave minus source wave
    carry: bool
    hp_min: int
    hp_max: int
    x: tuple[int, int]
    col: tuple[float, float]
    hits: tuple[tuple[int, str], ...]
    altitude: float
    altitude_min: float
    rise_px: int
    smash: bool
    ending: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class AnalyticalChunk:
    rows: tuple[int, ...]
    members: tuple[_Member, ...]  # includes every row, not just its representative
    hp_min: int
    hp_max: int
    x_left: int
    x_right: int


def _members(report, wave, snap):
    n, t = wave["wave"], snap["t"]
    ending = {}
    if "end" in snap["events"]:
        for e in wave["ending"]:
            ending[e["row"], e["name"]] = (e["damage"], e["guaranteed"], e["required"], e["io_level"])
    hits = defaultdict(list)
    targets = {}
    for i, blast in enumerate(snap["coverage"], 1):
        targets[blast["op"], blast["row"], blast["col"]] = i
        for c in blast["checks"]:
            hits[c["row"], c["name"]].append((i, c["status"]))

    def member(row, label, point, carry):
        name = "imp" if label.startswith("imp_w") else label
        source = point.get("from_wave", n)
        key = n, t, row, source, name
        hp = EFFECTIVE_HP[name]
        if carry:
            statuses = [(targets[k], v) for k, v in report._carry_hits.get(key, {}).items()]
        else:
            statuses = hits[row, label]
        # Symmetric lanes can have different full-cover targets. Retain
        # multiplicity and distinguish every non-full blast by its index.
        if all(status == "full" for _, status in statuses):
            statuses = [(0, "full")] * len(statuses)
        return _Member(row, name, n - source, carry, point.get("hp", hp), point.get("max_hp", hp),
                       tuple(point["x"]), tuple(point["col"]), tuple(statuses),
                       point.get("altitude", 0), point.get("altitude_min", 0), point.get("rise_px", 0),
                       key in report._smashes, () if carry else ending.get((row, name), ()))

    for row, enemies in snap["rows"].items():
        for label, point in enemies.items():
            yield member(int(row), label, point, False)
    for point in snap["carry"]:
        yield member(point["row"], point["name"], point, True)


def _bands(entries):
    """Sweep the rightmost edge, including intervals nested inside wider ones."""
    band = []
    right = 0
    for m in sorted(entries, key=lambda e: e.x):
        if band and m.x[0] - right > _MAX_GAP:
            yield band
            band = []
        right = max(right, m.x[1]) if band else m.x[1]
        band.append(m)
    if band:
        yield band


def _clusters(profile):
    ground = defaultdict(list)
    for m in profile:
        if m.carry or m.altitude > 0 or m.rise_px > 0:
            yield [m]
        else:
            ground[m.age, m.hits, m.smash, m.ending].append(m)
    for cohort in ground.values():
        for band in _bands(cohort):
            tiers = []
            for m in sorted(band, key=lambda e: e.hp_max):
                if not tiers or m.hp_max - tiers[-1][0].hp_max > hp_tolerance(m.hp_max):
                    tiers.append([])
                tiers[-1].append(m)
            for tier in tiers:
                # A different HP tier may have been the only spatial bridge.
                yield from _bands(tier)


def _chunk_order(chunk):
    return chunk.rows[0], chunk.x_left, -chunk.hp_max


def build_analytical_chunks(report: PlanReport, wave: dict | int, snapshot: dict, *,
                            filter_rear: bool = True) -> tuple[list[AnalyticalChunk], list[_Member]]:
    """Return folded chunks and all excluded entries for one checked snapshot."""
    if isinstance(wave, int):
        wave = next(w for w in report.waves if w["wave"] == wave)
    raw_entry_count = sum(map(len, snapshot["rows"].values())) + len(snapshot["carry"])
    rows, hidden = defaultdict(list), defaultdict(list)
    filtered = []
    for m in _members(report, wave, snapshot):
        if filter_rear and m.name in report.rear_covered.get(m.row, ()) and m.altitude <= 0:
            filtered.append(m)
            hidden[m.row].append((m.name, m.age))
        else:
            rows[m.row].append(m)

    groups = defaultdict(list)
    for row, entries in sorted(rows.items()):
        profile = tuple(replace(m, row=0) for m in entries)
        groups[profile, tuple(hidden[row])].append(row)
    chunks = []
    for (profile, _), lanes in groups.items():
        for block in _clusters(profile):
            members = tuple(replace(m, row=r) for r in lanes for m in block)
            chunks.append(AnalyticalChunk(tuple(lanes), members,
                                          min(m.hp_min for m in members), max(m.hp_max for m in members),
                                          min(m.x[0] for m in members), max(m.x[1] for m in members)))
    assert sum(len(c.members) for c in chunks) + len(filtered) == raw_entry_count
    chunks.sort(key=_chunk_order)
    return chunks, filtered


def _selector(numbers):
    return "w" + _compact_selector(",".join(map(str, sorted(set(numbers)))))


def _rows(rows):
    return "r" + ",".join(map(str, sorted(set(rows))))


def _margin(entries, field):
    worst = min((e for e in entries if e.get(field) is not None), key=lambda e: e[field], default=None)
    if worst is None:
        return "未复用"
    return f"{worst[field]:+d} cs @w{worst['wave']}{worst['t']:+d}"


def _digest(report, waves):
    scope = "全波" if waves is None else _selector(waves)
    buckets = report.errors, report.warnings, report.advisories
    counts = " ".join(f"P{i}={len(items)}" for i, items in enumerate(buckets))
    balance = report.sun_balance if report.sun_balance is not None else "未设"
    yield f"## 推演态血量块（{scope}）"
    yield f"全程 {report.scene} {report.duration_cs} cs | 循环={'是' if report.repeat else '否'} | {counts}  "
    yield (f"玉米炮 {report.cob_count} 门，最小余量 {_margin(report.cob_timeline, 'min_margin_cs')} | "
           f"阳光支出 {report.sun_spent}，余额 {balance} | 冰瓜 {_rows(report.winter_rows) if report.winter_rows else '无'}")
    cards = defaultdict(list)
    for entry in report.card_ledger:
        cards[entry["card"]].append(entry)
    for card, uses in cards.items():
        yield (f"- {card} {len(uses)} 次/{uses[0]['slots']} 槽，最小余量 {_margin(uses, 'margin_cs')}，"
               f"共 {sum(e['cost'] for e in uses)} 阳光")
    for level, issues in enumerate(buckets):
        grouped = defaultdict(list)
        for issue in issues:
            w, code, message = issue["wave"], issue["code"], issue["message"]
            if waves is not None and w is not None and w not in waves:
                continue
            if code == "SMASH_LINE":
                delta = w - issue["from_wave"]
                source = f"w(k-{delta})→wk" if delta else "本波"
                message = source + " " + message.partition(" ")[2]
            elif code == "BLAST_COVERAGE":
                # The tables below carry the individual partial/miss results.
                message = message.partition(":")[0]
            grouped[code, issue["t"], message].append(w)
        for (code, t, message), numbers in grouped.items():
            where = _selector(numbers) if numbers[0] else "全局"
            if t is not None:
                where += f"{t:+d}"
            yield f"- P{level} {where} {code} {message}"


def _span(left, right):
    return str(left) if left == right else f"{left}~{right}"


def _risk(m):
    risks = []
    if m.hits:
        if all(status == "full" for _, status in m.hits):
            risks.append("全覆")
        else:
            risks.extend(f"#{i} {status}" for i, status in m.hits if status != "full")
    if m.smash:
        risks.append("触砸炮线")
    if m.altitude > 0:
        risks.append(f"高空 h={m.altitude:g}")
    if m.rise_px > 0:
        risks.append(f"破土 rise={m.rise_px}")
    if m.ending:
        damage, guaranteed, hp, io = m.ending
        left = _span(max(0, hp - damage), max(0, hp - guaranteed))
        risks.append(f"收尾余 {left} HP (IO={io})")
    return " ".join(risks) or "-"


def _line(chunk, scope):
    m = chunk.members[0]
    names = "+".join(e.name for e in chunk.members if e.row == m.row)
    origin = f"w-{m.age}" if m.age else "本波"
    if scope:
        origin += " @" + scope
    cols = _span(min(e.col[0] for e in chunk.members), max(e.col[1] for e in chunk.members))
    return (f"| {_rows(chunk.rows)} | {names} | {origin} | {_span(chunk.hp_min, chunk.hp_max)} "
            f"| {cols} | {_risk(m)} |")


def _header(report, wave, snap, filtered):
    ops = report._ops.get((wave, snap["t"]), ())
    # The location of an already stored ice does not affect the freeze.
    ops = (replace(op, row=None, col=None) if op.stored else op for op in ops)
    labels = [_format_op(op, False) for op in _compact_ops(ops)]
    if "end" in snap["events"]:
        labels.append("end")
    title = f"{snap['t']:+d} cs " + " & ".join(labels)
    if filtered:
        by_name = defaultdict(list)
        for m in filtered:
            by_name[m.name].append(m.row)
        note = " ".join(f"{name}({_rows(rows)})" for name, rows in by_name.items())
        title += f"（已滤: 后场全覆 {note}，共 {len(filtered)} 条）"
    return title


@dataclass(slots=True)
class _Snapshot:
    title: str
    chunks: list[AnalyticalChunk]
    filtered: list[_Member]
    quiet: bool

    def profile(self):
        # A carry can split a row group without changing the new arrivals.
        # Compare individual entries and scope carry variants in _table.
        fresh = tuple(sorted((m for c in self.chunks for m in c.members if not m.carry),
                             key=lambda m: (m.row, m.name, m.age)))
        return self.title, fresh, tuple(self.filtered)


def _snapshots(report, wave, filter_rear):
    for snap in wave["snapshots"]:
        chunks, filtered = build_analytical_chunks(report, wave, snap, filter_rear=filter_rear)
        title = _header(report, wave["wave"], snap, filtered)
        quiet = (snap["events"] == ["end"] and not wave["ending"] and not snap["carry"]
                 and not any(m.name == "imp" or m.smash for c in chunks for m in c.members)
                 and not any(m.name == "imp" for m in filtered))
        yield _Snapshot(title, chunks, filtered, quiet)


def _table(variants, numbers):
    title = variants[0].title
    active = [n for n, snap in zip(numbers, variants, strict=True) if not snap.quiet]
    if not active:
        yield f"{title}（无跨波巨人、小鬼、触线或收尾记录）"
        return
    if len(active) != len(numbers):
        title += f"（仅 {_selector(active)} 有波末风险记录）"
    yield f"#### {title}"
    # Count duplicate, otherwise indistinguishable thrown imps separately.
    scopes = defaultdict(list)
    for n, snap in zip(numbers, variants, strict=True):
        if snap.quiet:
            continue
        for chunk, count in Counter(snap.chunks).items():
            for i in range(count):
                scopes[chunk, i].append(n)
    if not scopes:
        yield "无可见条目"
        return
    yield "| 行组 | 血量块 | 来源 | 有效血量 | x 区间（列） | 命中与风险 |"
    yield "|---|---|---|---|---|---|"
    for (chunk, _), subset in sorted(scopes.items(), key=lambda item: _chunk_order(item[0][0])):
        yield _line(chunk, "" if subset == active else _selector(subset))


def format_chunks_zh(report: PlanReport, waves: set[int] | None = None, *, filter_rear: bool = True) -> str:
    """Render selected waves while keeping resource and severity totals global."""
    lines = list(_digest(report, waves))
    groups = defaultdict(dict)
    for wave in report.waves:
        n = wave["wave"]
        if waves is not None and n not in waves:
            continue
        snaps = list(_snapshots(report, wave, filter_rear))
        key = wave["wavelength"], tuple(snap.profile() for snap in snaps)
        groups[key][n] = snaps

    for (length, _), group in groups.items():
        numbers = list(group)
        repeat = f"同构 {len(numbers)} 波，" if len(numbers) > 1 else ""
        lines.extend(["", f"### {_selector(numbers)}（{repeat}len {length} cs）"])
        for variants in zip(*group.values(), strict=True):
            lines.append("")
            lines.extend(_table(variants, numbers))
    return "\n".join(lines)

"""Event-based plan checks. No process access or frame stepping.

Lawn references are to the pinned source in physics.py. Chapters 01-05
are in docs/knowledge. Policy advice (speed, repair, fodder, cleanup)
uses 05:L497-509 and scripts/pe10_classic_pure.cpp:L48-55,90-145,366-418.
"""
from collections import defaultdict
from dataclasses import dataclass, replace
from math import gcd

from agents_vs_zombies.analyzer.combat import GARG_HP, GIGA, SPLASH, _weapons
from agents_vs_zombies.analyzer.geometry import (
    GLOOM, ICE, TALL, analyze_geometry, front, grid_x, rear_coverage,
)
from agents_vs_zombies.parser.lineup import COB
from . import physics as p
from .ir import ASH, WavePlan
from .report import PlanReport
from .windows import add_windows, first_true

# (cooldown, sun) Plant.cpp:L27,33-34,39-42,45,48,58,60.
# https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Plant.cpp#L27-L60
CARDS = {"puff": (750, 0), "sun_shroom": (750, 25), "lily": (750, 25),
         "ice": (p.ICE_CD, 75), "doom": (5000, 125), "cherry": (5000, 150),
         "jalapeno": (5000, 125), "squash": (3000, 50), "tall_nut": (3000, 125),
         "pot": (750, 25), "coffee": (750, 75)}
HP = {"giga": GIGA.hp, "garg": GARG_HP}  # Zombie.cpp:L347,381
COFFEE_LEAD = p.COFFEE_LEAD
DAY = ("DE", "PE", "RE")


def card_lead(scene, card):
    """Planting lead in cs, docs/knowledge/01-entities-and-numbers.md L163-172."""
    if scene in DAY and card in ("ice", "doom"):
        return COFFEE_LEAD
    return 100 if card in ASH or card == "ice" else 0


def _previous(events, i, capacity, report):
    # The kth predecessor consumed the same FIFO slot, even if k exceeds
    # one round's event count. 03:L246-276 (modular reuse inequality).
    turns, j = divmod(i - capacity, len(events))
    if turns < 0 and not report.repeat:
        return None
    return events[j][0] + turns * (report.duration_cs + report.transition_cs)


def _ice_stock(plan, report, stored, direct):
    """Optimistic refill bound. Coffee reserves a mushroom until its effect."""
    asleep = {(r, c) for r, c, cell in plan.lineup.items()
              if cell.plant == ICE and not cell.plant_awake}
    spare = {(op.row, op.col) for _, _, op in stored if op.row} - asleep
    # Opening stock includes already filled temporary cells. A specified
    # wake coordinate can be one of them, never also a vacant refill site.
    empty = max(0, len(spare) - plan.temp_ice)
    stock, demand = len(asleep) + plan.temp_ice, len(stored)
    slots, cd = plan.slots.get("ice", 1), CARDS["ice"][0]
    details = dict(stock=stock, demand=demand, slots=slots, empty_slots=empty,
                   idle_card_slots=max(0, slots-empty))
    if (stock and not empty and slots >= 2 and demand > stock and plan.waves[0].wave == 1
            and stored[0][1] > 3 and not any(w <= 3 for _, w, _ in direct)):
        report.alert(2, "ICE_STOCK_IDLE",
                     f"w1-w3 存冰 {stock} 格全满，{slots} 张冰卡闲置，全程需唤醒 {demand} 次",
                     1, **details)

    schedule = p.stored_ice_schedule((hit for hit, _, _ in stored), stock, empty, slots,
                                     direct_uses=(use for use, _, _ in direct))
    warned = False
    for i, entry in enumerate(schedule):
        _, wave, op = stored[stock+i]
        report.ice_schedule.append(dict(entry, wave=wave, t=op.t))
        if entry["deficit_cs"] and not warned:
            warned = True
            report.alert(1, "STORED_ICE_DEFICIT",
                         f"预存 {stock}，已补 {i} 次，第 {entry['wake_index']}/{demand} 次唤醒缺冰，"
                         f"理论就绪 {entry['ready_cs']} cs > 需求 {entry['needed_by_cs']} cs，"
                         f"差 {entry['deficit_cs']} cs，开局空位 {empty}，"
                         f"{slots} 张卡中闲置 {entry['idle_card_slots']} 张",
                         wave, op.t, refills=i, **(details | entry))
    # In steady state every stored use must be replaced, and direct ice
    # shares the same cards. Opening stock is not recurring income.
    period = report.duration_cs + report.transition_cs
    if not warned and plan.repeat and (demand + len(direct)) * cd > slots * period:
        # A rate-only violation has no failed wake in the nominal round.
        minimum = ((demand + len(direct)) * cd + slots - 1) // slots
        report.alert(1, "STORED_ICE_DEFICIT",
                     f"每周期需补冰 {demand} 次、现种 {len(direct)} 次，"
                     f"{slots} 张冰卡至少需 {minimum} cs，周期差 {minimum-period} cs",
                     refills=len(schedule), wake_index=None, ready_cs=minimum, needed_by_cs=period,
                     margin_cs=period-minimum, deficit_cs=minimum-period, **details)


def _resources(plan, report, cobs):
    shots, cards = [], defaultdict(list)
    stored = []
    start = 0
    day = plan.lineup.scene in DAY
    supports = {(r, c) for r, c, cell in plan.lineup.items() if cell.base != "none"}
    for wave in plan.waves:
        for op in wave.ops:
            hit = start + op.t
            if op.shot:
                if not cobs:
                    report.alert(0, "NO_COB", "No cannon in lineup", wave.wave, op.t)
                    continue
                shots.append((hit, wave.wave, op))
                continue
            if op.op == "shovel":
                if op.card in ("lily", "pot"):
                    supports.discard((op.row, op.col))
                continue
            # 01:L163-166,171-172, PVZ wiki 《精确数据》.
            lead = card_lead(plan.lineup.scene, op.card)
            if day and op.card in ("ice", "doom"):
                cards["coffee"].append((hit - lead, wave.wave, op))
                if op.stored:
                    stored.append((hit, wave.wave, op))
                    report.alert(2, "STORED_ICE", "核对实际补冰站位与阳光", wave.wave, op.t)
                    continue
            # Assume an empty water/roof cell gets its support at planting
            # (scripts/pe10_classic_pure.cpp:L401-405, 01:L120).
            cell = op.row, op.col
            if op.card in ("lily", "pot"):
                supports.add(cell)
            elif op.row and cell not in supports:
                if op.row in plan.lineup.water_rows:
                    cards["lily"].append((hit - lead, wave.wave, op))
                    supports.add(cell)
                elif plan.lineup.scene in p.ROOF:
                    cards["pot"].append((hit - lead, wave.wave, op))
                    supports.add(cell)
            cards[op.card].append((hit - lead, wave.wave, op))
        start += wave.wavelength
    if shots:
        _cobs(report, shots, cobs, plan.waves[-1].wavelength)
    if stored:
        stored.sort(key=lambda e: e[0])
        _ice_stock(plan, report, stored, cards.get("ice", ()))
    for card, uses in cards.items():
        cd, price = CARDS[card]
        slots = plan.slots.get(card, 1)
        uses.sort(key=lambda e: e[0])
        for i, (use, w, op) in enumerate(uses):
            prev = _previous(uses, i, slots, report)
            margin = None if prev is None else use - prev - cd
            report.card_ledger.append(dict(wave=w, t=op.t, card=card, slots=slots, use_cs=use,
                                           ready_cs=use+cd, margin_cs=margin, cost=price))
            if margin is not None and margin < 0:
                report.alert(0, "CARD_CD", f"{card} {slots} slot(s): {use-prev} < {cd} cs",
                             w, op.t, margin_cs=margin)
    report.card_ledger.sort(key=lambda u: u["use_cs"])
    for use in report.card_ledger:
        report.sun_spent += use["cost"]
        use["balance"] = report.sun_balance
    if report.sun_balance is not None and report.sun_balance < 0:
        report.alert(2, "SUN", f"Need {-report.sun_balance} additional sun before income")


def _cobs(report, shots, cobs, last_length):
    roof = report.scene in p.ROOF
    if roof:
        shots.sort(key=lambda e: e[0])
    else:
        # Sort by actual launch, including negative wave-relative times.
        shots.sort(key=lambda e: e[0] - p.flight_cs(report.scene, e[2].row, e[2].col))
    # RoofFire reserves FIFO in request (impact) order. A nonintegral
    # rotation can change tails, hence flights, on subsequent rounds.
    turns = len(cobs) // gcd(len(shots), len(cobs)) if roof and report.repeat else 1
    for i, (hit, wave, op) in enumerate(shots):
        prev = _previous(shots, i, len(cobs), report)
        last = shots[(i - len(cobs)) % len(shots)][2]
        margins, flights = [], []
        for turn in range(turns):
            cob = cobs[(i + turn * len(shots)) % len(cobs)]
            flights.append(p.flight_cs(report.scene, op.row, op.col, cob[1]))
            fire = hit - flights[-1]
            if prev is not None:
                ready = prev - p.flight_cs(report.scene, last.row, last.col, cob[1]) + p.COB_CD
                margins.append(fire - ready)
            if turn == 0:
                entry = dict(wave=wave, t=op.t, fifo_index=i, cob=cob, target=(op.row, op.col),
                             fire_cs=fire, hit_cs=hit, ready_cs=fire+p.COB_CD,
                             margin_cs=margins[0] if margins else None)
                report.cob_timeline.append(entry)
        # RoofFire compensates for the selected tail. Preserve the full
        # launch interval without adding that variation again to impact.
        entry["flight_cs"] = [min(flights), max(flights) + p.empty_lane_delay(report.scene, op.row)]
        if margins:
            worst = min(margins)
            entry["min_margin_cs"] = worst
            if report.cob_reuse_margin is None or worst < report.cob_reuse_margin:
                report.cob_reuse_margin = worst
            if worst < 0:
                rounds = -((i - len(cobs)) // len(shots))
                wrap = rounds > 0 and report.transition_cs
                message = f"FIFO gap {worst+p.COB_CD} < {p.COB_CD} cs"
                details = {}
                if wrap:
                    # Each additional cs on w20 buys one cs per boundary.
                    needed = last_length + (-worst + rounds - 1) // rounds
                    details["min_w20_len_cs"] = needed
                    message += f", w20 >= {needed} cs"
                report.alert(0, "COB_CD_WRAP" if wrap else "COB_CD", message,
                             wave, op.t, margin_cs=worst, **details)
    report.cob_timeline.sort(key=lambda e: e["fire_cs"])
    report.alert(2, "COB_SWAP", "If no giants and repair cards are ready, ARMING/LOADING "
                 "swap takes 320 + 625 = 945 cs vs 3475 cs reload")


def _bounds(wave, pressure, land_rows):
    """Stress scenarios, not a reconstruction of random spawn multiplicities.

    Board.cpp:L5009-5022,5461-5513 and 02:L294-315. The random 50..65%
    threshold is REMAINING health. For giant-heavy probes concentrate
    the pool on one exposed lane and take the first possible threshold.
    Auto includes a light draw even when giants are allowed in the plan.
    """
    length = wave.wavelength
    low = high = length
    if pressure != "nominal":
        flag = wave.wave in (9, 19)
        final = wave.wave == 20
        # Board.cpp:L5403-5440,5475-5486: replace the last five ticks
        # with the huge-wave warning. GameConstants.h:L40-43, 03:L43-55.
        warning = 750 - 5 if flag else 0
        timeout = 5499 + 1 if final else 4500 if flag else 2500 + 600 - 1
        high = max(length, timeout + warning)
        heavy = ("giga", "garg") if pressure == "GG" else ("garg",) if pressure == "0G" else ()
        hp = max((HP[z] for z in heavy if z in wave.zombies), default=0)
        required = hp if flag or final else hp * (100 - 65) // 100
        damage = defaultdict(int)
        trigger = None
        for op in wave.ops:
            if not (op.shot or op.op in ASH):
                continue
            for row in land_rows:
                if abs(op.row - row) <= _blast_reach(op):
                    damage[row] += p.ASH_DAMAGE
            if not hp or max(damage.values(), default=0) >= required:
                trigger = op.t
                break
        if final:
            # Zombie.cpp:L7091-7161, 02:L315: no 200 cs HP countdown.
            if trigger is not None:
                low = min(length, max(1, trigger))
        elif not hp or trigger is not None:
            # With unknown natural damage a light draw may already meet
            # the threshold at the first test, even without an ash event.
            low = min(length, min(timeout if flag else 2500, max(401, trigger or 0) + 200) + warning)
        else:
            low = min(length, 4500 + warning if flag else 2500)
    return (wave.len_min if wave.len_min is not None else low,
            wave.len_max if wave.len_max is not None else high)


def _probe_resources(plan, report, cobs, bounds, jitter):
    """Rebuild the absolute clock and re-sort launches on the short track."""
    short = replace(plan, waves=tuple(replace(w, wavelength=bounds[w.wave][0]) for w in plan.waves))
    probe = PlanReport(report.scene, len(cobs), sum(w.wavelength for w in short.waves),
                       plan.repeat, report.winter_rows, plan.sun, transition_cs=report.transition_cs)
    _resources(short, probe, cobs)
    for name, entries, earlier, field in (
        ("COB", report.cob_timeline, probe.cob_timeline, "min_margin_cs"),
        ("CARD", report.card_ledger, probe.card_ledger, "margin_cs"),
    ):
        def key(e):
            return e["wave"], e["t"], e.get("card", e.get("target"))

        # Equal-time duplicates are distinct FIFO events. Matching by
        # occurrence preserves their order even when waves interleave.
        indexed = defaultdict(list)
        if name == "COB":
            entries = sorted(entries, key=lambda shot: shot["fifo_index"])
            earlier = sorted(earlier, key=lambda shot: shot["fifo_index"])
        for e in reversed(earlier):
            indexed[key(e)].append(e)
        for e in entries:
            other = indexed[key(e)].pop()
            margin, left = e.get(field), other.get(field)
            e["pessimistic_margin_cs"] = left
            e["pessimistic_use_cs"] = other.get("fire_cs", other.get("use_cs"))
            resource = e.get("card", "cob")
            if left is not None and left < 0 and (margin is None or margin >= 0):
                report.alert(1, f"EARLY_REFRESH_{name}_CD",
                             f"{resource} 提前刷新余量 {left} cs", e["wave"], e["t"],
                             resource=resource, nominal_margin_cs=margin, pessimistic_margin_cs=left)
            if jitter:
                for track, value in (("nominal", margin), ("min_len", left)):
                    if value is not None and 0 <= value < 2 * jitter:
                        report.alert(1, "FRAGILE_TIMING",
                                     f"{resource} {track} CD 余量 {value} cs，双端需 {2*jitter} cs",
                                     e["wave"], e["t"], resource=resource, track=track,
                                     margin_cs=value, safe_jitter_cs=value // 2)
                        break
        assert not any(indexed.values())
    if not any(a["code"] == "STORED_ICE_DEFICIT" for a in report.warnings):
        for issue in probe.warnings:
            if issue["code"] == "STORED_ICE_DEFICIT":
                report.warnings.append(dict(issue, code="EARLY_REFRESH_STORED_ICE_DEFICIT"))


def _hygiene(board, wave, report):
    for op in wave.ops:
        if op.op == "ending_cleanup" and {"digger", "ADIGGER_ZOMBIE"}.intersection(op.targets):
            # M1 geometry._rear, 05:L503. Check awake Glooms at the rear.
            rows = [r for r in board.land_rows if abs(r-op.row) <= 1]
            if rows and all(any(abs(r-s) <= 1 and c <= 2 and cell.plant == GLOOM and cell.plant_awake
                                for s, c, cell in board.items()) for r in rows):
                report.alert(1, "DIGGER_CLEANUP", f"Rear Glooms cover Diggers in {rows}", wave.wave, op.t)
        if op.op == "shovel":
            if op.card == "tall_nut" or board.cell(op.row, op.col).plant == TALL:
                report.alert(1, "PAID_SHOVEL", "Removing Tall-nut wastes 125 sun", wave.wave, op.t)
        if op.op != "fodder" or not op.passive or op.row not in board.land_rows:
            continue
        x = grid_x(op.col)
        # Zombie.cpp:L1675-1680,1697-1713. Plant X + 80 - 150.
        landing = x - 70
        if "pole" in wave.zombies and op.card != "tall_nut":
            for r, c, cell in board.items():
                if r == op.row and cell.plant == COB and grid_x(c) <= landing < grid_x(c) + 140:
                    report.alert(1, "POLE_VAULT", f"r{r} landing {x}-70={landing} px on cob {c}-{c+1}",
                                 wave.wave, op.t, landing_x=landing)
        if "dancing" in wave.zombies:
            # 01:L347 and Zombie.cpp:L2829. Compare with cell center.
            left = p.position("dancing", wave.wave, p.SUMMON)[0] - p.BACKUP_OFFSET
            if left < x + 40:
                report.alert(1, "FRONT_BACKUP", f"r{op.row} mX-100={left:g} < {x+40} px "
                             "passive fodder center", wave.wave, op.t)


def _point(x):
    # AvZ column = memory pixel / 80, docs/knowledge/02 《2.2 像素与网格坐标换算》.
    return dict(x=[int(x[0]), int(x[1])], col=[round(x[0] / 80, 3), round(x[1] / 80, 3)])


@dataclass
class Giant:
    name: str
    row: int
    wave: int
    start: int
    ice: tuple[int, ...]
    damage: int = 0
    guaranteed: int = 0
    smash_line: int | None = None
    throw: int | None = None
    origin: tuple[float, float] | None = None

    def advance(self, now, winter):
        return p.position(self.name, self.wave, now-self.start, winter, self.ice)


def _blast(scene, op, row, name, x, rise=0, altitude=0, altitude_min=None):
    # Plant.cpp:L4272-4285,4354-4385. Only ash impacts enter the HP budget.
    if op.op == "jalapeno":
        return "full" if op.row == row else "miss"
    if not op.shot and op.op not in ASH:
        return "miss"
    return p.coverage(scene, op, row, name, x, rise, altitude, altitude_min)


def _blast_reach(op):
    if op.op == "jalapeno":
        return 0  # Plant.cpp:L4272-4285
    return (p.DOOM_BLAST if op.op == "doom" else p.DEFAULT_BLAST)[1]


def _giants(report, wave, now, t, ops, giants, fronts, snap, imps, throws):
    threats = defaultdict(list)
    for g in giants:
        # Pre-wave effects only reach existing cohorts (Board.cpp:L9715-9727,
        # Plant.cpp:L4249-4255). Never extrapolate movement before spawn.
        if now < g.start:
            continue
        cold = g.row in report.winter_rows
        x = g.advance(now, cold)
        line = fronts[g.row]
        key = wave.wave, t, g.row, g.wave, g.name
        if (line is not None and int(x[0]) <= line
                and (g.smash_line is None or line < g.smash_line)):
            g.smash_line = line
            report._smashes.add(key)
            threats[g.wave, int(x[0]), line].append(f"r{g.row}/{g.name}")
        if g.wave != wave.wave:
            snap["carry"].append(dict(name=g.name, row=g.row, from_wave=g.wave,
                                      hp=max(0, HP[g.name]-g.damage),
                                      max_hp=HP[g.name]-g.guaranteed, **_point(x)))
        for op in ops:
            status = _blast(report.scene, op, g.row, g.name, x)
            if (g.wave != wave.wave and (op.shot or op.op in ASH)
                    and abs(g.row - op.row) <= _blast_reach(op)):
                target = "cob" if op.shot else op.op, op.row, op.col
                report._carry_hits.setdefault(key, {})[target] = status
            # Each bound counts through its own first lethal impact.
            if status != "miss" and g.damage < HP[g.name]:
                g.damage += p.ASH_DAMAGE
            if status == "full" and g.guaranteed < HP[g.name]:
                g.guaranteed += p.ASH_DAMAGE
        # 01:L328,495, Zombie.cpp:L2137-2195. Project conditional throws
        # only after the parent crosses half HP and survives the volley.
        if g.throw is None and HP[g.name]/2 < g.damage < HP[g.name] and x[1] > 400:
            # Plant.cpp:L4249-4255 affects existing zombies only. A giant
            # stops walking during the throw (Zombie.cpp:L3837-3847).
            g.throw = g.start + p.throw_time(now - g.start, cold, g.ice)
            g.origin = x
            imps.append(g)
            throws.append((wave.wave, t, now, g))
    for (source, left, line), names in threats.items():
        report.alert(1, "SMASH_LINE", f"w{source} {', '.join(names)} mX={left} "
                     f"<= {line} px before impact", wave.wave, t, line=line, from_wave=source)
    # A partial hit can close the optimistic damage budget without
    # excluding a survivor. Keep projecting that risk up to first contact.
    giants[:] = [g for g in giants if g.guaranteed < HP[g.name]
                 and (g.damage < HP[g.name] or (g.smash_line is None and fronts[g.row] is not None))]
    for g in imps:
        if g.throw > now and g.damage >= HP[g.name]:
            g.throw = None  # Killed before release, including a cross-wave volley.
    imps[:] = [g for g in imps if g.throw is not None]


def _imp_risks(board, report, throws, blasts):
    """Audit even landed Imps retired from the cross-wave snapshot display."""
    blasts.sort(key=lambda item: item[0])
    for wave, t, trigger, g in throws:
        if g.throw is None or "imp" in report.rear_covered.get(g.row, ()):
            continue
        paths = p.imp_eat_windows(board, g.row, g.origin, g.throw,
                                  winter=g.row in report.winter_rows,
                                  ice=(g.start + hit for hit in g.ice))
        # Each blast need only clear the paths still alive. Report the first
        # unprotected breach, never combine different arcs' x and altitude.
        for path in paths:
            clear = None
            for hit, op in blasts:
                if hit < g.throw or abs(op.row-g.row) > _blast_reach(op):
                    continue
                x, altitude = path.position_at(hit)
                if _blast(board.scene, op, g.row, "imp", (x, x), altitude=altitude) == "full":
                    clear = hit
                    break
            if clear is not None and clear <= path.breach_cs:
                continue
            gap = None if clear is None else clear-g.throw
            overdue = None if clear is None else clear-path.breach_cs
            delay = ("后续无有效拦截" if clear is None else
                     f"{clear} cs 拦截，间隔 {gap} cs，超时 {overdue} cs")
            target = path.target
            label = "玉米炮" if target.plant == "cob" else target.plant
            report.alert(1, "IMP_EAT_WINDOW",
                         f"w{wave}{t:+d} {g.name} 半血，{g.row} 路 {target.col} 列{label}，"
                         f"{g.throw} cs 扔出，{path.breach_cs} cs 啃穿，"
                         f"窗口 {path.safe_window_cs} cs，{delay}",
                         wave, t, from_wave=g.wave, trigger_cs=trigger, name=g.name,
                         row=g.row, col=target.col, plant=target.plant, hp=target.hp,
                         throw_cs=g.throw, landing_cs=path.landing_cs, contact_cs=path.contact_cs,
                         safe_window_cs=path.safe_window_cs, breach_cs=path.breach_cs,
                         next_clear_cs=clear, gap_cs=gap, overdue_cs=overdue)
            break


def _digger_risks(board, report, wave, t, ops, cleared):
    """Check all simultaneous hits together before deciding a lane missed."""
    if "digger" not in wave.zombies or t < 0:
        return
    lo, hi = map(int, p.position("digger", wave.wave, t))
    for row in board.land_rows:
        if row in cleared or "digger" in report.rear_covered.get(row, ()):
            continue
        misses = {}
        covered = []
        for op in ops:
            if not (op.shot or op.op in ASH) or abs(op.row-row) > _blast_reach(op):
                continue
            if op.op == "jalapeno":
                cleared.add(row)
                break
            b = p.digger_tunnel_boundary(board.scene, op.row, row, op.col, t, wave.wave,
                                          False if op.shot else op.op)
            if b["hit_x"] is None:
                continue
            start, end = b["hit_x"]
            if start <= hi and end >= lo:
                covered.append((start, end))
            # M1 geometry._rear audits columns 1..3 for emergence cleanup.
            if b["left_margin_px"] < 0 and (start <= hi or op.col > 3):
                misses[op.row, op.col, op.op] = b
        if row in cleared:
            continue
        if covered:
            # A left-edge save suppresses this volley only. Retire the
            # lane for later blasts only when the union leaves no holes.
            cursor = lo
            for start, end in sorted(covered):
                if start > cursor:
                    break
                cursor = max(cursor, end+1)
            if cursor > hi:
                cleared.add(row)
            if cursor > lo:
                continue
        for (aim, col, kind), b in misses.items():
            miss = -b["left_margin_px"]
            report.alert(1, "DIGGER_TUNNEL_LEFT_MISS",
                         f"r{row} 地下矿工 State=32 左界 x={b['x_left']:.2f}，"
                         f"{kind}({aim},{col}) 超出安全列 {b['max_col']:g}，漏 {miss} px",
                         wave.wave, t, row=row, aim_row=aim, col=col, digger_left_x=b["x_left"],
                         miss_px=miss, **b)


def _positions(wave, board, report, t, start, imps):
    rows = {}
    ice = tuple(op.t for op in wave.ops if op.card == "ice" and 0 <= op.t <= t)
    cache = {}
    for r in range(1, board.rows+1):
        row = rows[str(r)] = {}
        if t < 0:
            continue
        winter = r in report.winter_rows
        profile = (winter, r in board.water_rows, not board.water_rows and r in (1, board.rows))
        if profile in cache:
            row.update(cache[profile])
            continue
        for z in wave.zombies:
            if (r in board.water_rows) != (z == "dolphin"):
                continue
            if z == "dancing" and not board.water_rows and r in (1, board.rows):
                continue
            row[z] = _point(p.position(z, wave.wave, t, winter, ice))
        if "dancing" in wave.zombies and r in board.land_rows:
            rise = p.backup_rise(t, winter, ice)
            if rise is not None:
                row["backup"] = dict(**_point(p.position("backup", wave.wave, t, winter, ice)),
                                     rise_px=rise)
        cache[profile] = row
    active = []
    for parent in imps:
        if parent.throw <= start+t:
            x, low, high = p.imp_envelope(parent.origin, start+t-parent.throw, board.scene in p.ROOF)
            if parent.wave != wave.wave and high <= 0:
                continue
            row = rows[str(parent.row)]
            key = "imp" if "imp" not in row else f"imp_w{parent.wave}_{parent.name}"
            row[key] = dict(**_point(x), altitude=high, altitude_min=low, from_wave=parent.wave)
        active.append(parent)
    imps[:] = active
    return rows


def _coverage(report, wave, ops, snap):
    scene, t = report.scene, snap["t"]
    checked = {}
    for op in ops:
        if not op.shot and op.op not in ASH:
            continue
        # Identical synchronized blasts share geometry, never damage or CD.
        kind = "cob" if op.shot else op.op
        key = kind, op.row, op.col
        if key in checked:
            checked[key]["count"] += 1
            continue
        misses, shifted, clipped = [], [], []
        records = []
        reach = _blast_reach(op)
        for row, enemies in snap["rows"].items():
            r = int(row)
            if abs(r-op.row) > reach:
                continue
            for name, point in enemies.items():
                x, rise = point["x"], point.get("rise_px", 0)
                status = _blast(scene, op, r, name, x, rise, point.get("altitude", 0),
                                point.get("altitude_min"))
                record = dict(row=r, name=name, status=status)
                if "from_wave" in point:
                    record["from_wave"] = point["from_wave"]
                records.append(record)
                if status != "full":
                    misses.append(f"r{r}/{name}={status}")
                if not op.shot:
                    continue
                if name == "backup" and rise and r != op.row:
                    radius = p.horizontal_radius(scene, op.row, r, rise=rise)
                    if radius < p.horizontal_radius(scene, op.row, r):
                        clipped.append(f"{op.row}->{r} rise={rise} radius={radius} px")
                if (wave.wave in (10, 20) and name in wave.zombies and name not in p.SPECIAL
                        and status != "full"):
                    # Does the rightmost shifted spawn exceed this cover?
                    edge = p.blast_center(op.col)[0] + p.horizontal_radius(scene, op.row, r, name)
                    right = int(x[1]) + p.BOX.get(name, p.DEFAULT)[0]
                    if right - p.FLAG_SHIFT <= edge < right and not any(
                            other != op and _blast(scene, other, r, name, (x[1], x[1])) == "full"
                            for other in ops):
                        shifted.append(f"r{r}/{name} right={right} > {edge} px")
        record = dict(op=kind, row=op.row, col=op.col, count=1, checks=records)
        checked[key] = record
        snap["coverage"].append(record)
        if clipped:
            report.alert(1, "PHASE_DANCER_RISING", ", ".join(clipped), wave.wave, t)
        if shifted:
            report.alert(1, "FLAG_SHIFT", "+40 px: " + ", ".join(shifted), wave.wave, t)
        if misses:
            cx = p.blast_center(op.col, not op.shot)[0]
            report.alert(1, "BLAST_COVERAGE", f"{kind}({op.row},{op.col}) cx={cx}: " +
                         ", ".join(misses), wave.wave, t)


def _right_front(report, result, giants, lines, start, t, ops):
    """Advance the long clock to an impact or timeout, retaining survivors.

    A nominal kill may miss a carry on the longer track. Retire a cohort
    only after guaranteed lethal damage or its first projected contact.
    """
    threats = defaultdict(list)
    survivors = []
    for g in giants:
        if start + t < g.start:
            survivors.append(g)
            continue
        x = g.advance(start + t, g.row in report.winter_rows)
        line = lines[g.row]
        if line is not None:
            margin = int(x[0]) - line
            if t == result["max_len"] or margin <= 0:
                result["right_front"].append(dict(t=t, row=g.row, name=g.name, from_wave=g.wave,
                                                   line=line, margin_px=margin, **_point(x)))
            if margin <= 0:
                key = result["wave"], t, g.row, g.wave, g.name
                if key not in report._smashes:
                    threats[g.wave].append(f"r{g.row}/{g.name}")
                continue
        for op in ops:
            if _blast(report.scene, op, g.row, g.name, x) == "full":
                g.guaranteed += p.ASH_DAMAGE
        if g.guaranteed < HP[g.name]:
            survivors.append(g)
    giants[:] = survivors
    for source, names in threats.items():
        report.alert(1, "LATE_REFRESH_SMASH_LINE", f"w{source} {', '.join(names)} 右端触线",
                     result["wave"], t, from_wave=source)


def _lane_output(board, row):
    """Match M1 giant IO analytically, without its per-tick walk.

    analyzer/combat.py:_walk,_giants. Zombie.cpp:L345-352,1148,
    01:L287,394,404-411. M1 uses the left spawn, constant maximum
    speed parameter and sustained half-speed if chilled.
    """
    weapons, chilled = _weapons(board, row)
    stop = front(board, row)["contact_x"]
    stop = stop - GIGA.attack[0] if stop is not None else grid_x(1)
    speed = GIGA.speed / 2 if chilled else GIGA.speed

    def x(t):
        return int(GIGA.spawn - t * speed)

    limit = first_true(int(GIGA.spawn / speed) + 1, lambda t: x(t) <= stop) - 1
    ox, width = GIGA.defense
    static = 0
    for weapon, lo, hi in weapons:
        start = first_true(limit, lambda t: x(t)+ox <= 800 and x(t)+ox < hi)
        end = first_true(limit, lambda t: x(t)+ox+width <= lo)
        static += weapon.total(max(0, end-start))
    io = sum(static + i*p.ASH_DAMAGE >= GIGA.hp for i in range(4))
    return io, weapons, chilled, stop


def _natural(g, lane, duration):
    """Worst firing phase for a single sustained target, conditional on stalls.

    Plant.cpp:L5203-5231, Projectile.cpp:L448-492, 01:L190-214,421-422.
    Reuse M1 row reach and splash share, never peak DPS across a whole
    wave. Fumes/Glooms need overlap before contact. Melons assume a
    maintained target and reserve the 120 cs aim horizon (Plant.cpp:
    L4727-4768). Target selection and crowd dilution remain conditional.
    """
    _, weapons, chilled, stop = lane
    ox, width = GIGA.defense
    # Hold the single target at contact for the sustained-output scenario.
    # Also report the conservative common interval across both motion
    # edges with no stall, separating it from the conditional estimate.
    def edges(t):
        return p.position(g.name, g.wave, t, chilled, g.ice)

    def approach(t):
        # M1 speed parameter with rightmost spawn, allowing ice pauses.
        elapsed = p.walk_time(t, chilled, g.ice, False, sustained=chilled)
        return int(p.spawn(g.name, g.wave)[1] - GIGA.speed * elapsed)

    floor = sustained = 0
    for weapon, lo, hi in weapons:
        def in_range(x):
            return x + ox <= 800 and x + ox < hi

        start = first_true(duration, lambda t: in_range(int(edges(t)[1])))
        end = first_true(duration, lambda t: int(edges(t)[0]) <= stop
                         or int(edges(t)[0])+ox+width <= lo)
        travel = 120 if weapon == SPLASH else 0
        base = weapon.total(max(0, end-start-travel))
        floor += base
        # Short-range sources cannot sustain fire if the target stops
        # beyond their reach. Require positive overlap at the actual front.
        if in_range(stop) and stop + ox + width > lo:
            start = first_true(duration, lambda t: in_range(approach(t)))
            sustained += weapon.total(max(0, duration-start-travel))
        else:
            sustained += base
    return floor, sustained


def _ending(report, result, fresh, lanes, cleanup):
    manual = []
    for g in fresh:
        hp = HP[g.name]
        io = lanes[g.row][0]
        floor, output = _natural(g, lanes[g.row], result["wavelength"])
        gap = max(0, hp - g.damage - output)
        result["ending"].append(dict(row=g.row, name=g.name, damage=g.damage,
                                     guaranteed=g.guaranteed, required=hp, io_level=io,
                                     natural_damage=floor, sustained_damage=output,
                                     remaining_after_output=gap))
        if g.wave == 20 and g.guaranteed + floor < hp and not cleanup:
            manual.append(f"r{g.row}/{g.name}")
        if g.damage < hp:
            remaining = hp - g.damage
            if io or not gap:
                level, code = 1, "ENDING_NATURAL_OUTPUT"
                message = (f"r{g.row} {g.name} IO={io}，余 {remaining} HP，"
                           f"持续输出估计 {output} HP，需核对拖延与索敌")
            else:
                level, code = 0, "ENDING_DAMAGE"
                message = f"r{g.row} {g.name} {g.damage} + {output} < {hp} HP, {gap} HP carryover"
            report.alert(level, code, message, g.wave, row=g.row, io_level=io,
                         damage=g.damage, remaining=remaining, natural_damage=floor,
                         sustained_damage=output, remaining_after_output=gap)
        elif g.guaranteed < hp:
            report.alert(1, "ENDING_PARTIAL", f"r{g.row} {g.name} full coverage only "
                         f"{g.guaranteed} of {g.damage} HP", g.wave)
    if manual:
        report.alert(1, "W20_MANUAL_ENDING", "缺少兜底收尾，需人工确认 " + ", ".join(manual), 20)


def _crush_limits(board, plan, report):
    """Annotate short-track alerts, which may be emitted at later reuse."""
    previous = None
    by_wave = {}
    for spec, result in zip(plan.waves, report.waves, strict=True):
        bound = p.zomboni_wave_upper_bound(board, spec.wave) if "zomboni" in spec.zombies else None
        if bound:
            result.update(bound)
        by_wave[spec.wave] = bound, previous
        if bound and result["min_len"] < spec.wavelength:
            previous = bound
    for issue in report.warnings:
        if not issue["code"].startswith("EARLY_REFRESH_"):
            continue
        bound, prior = by_wave.get(issue["wave"], (None, None))
        # An overrun is local to this wave, unlike FIFO reuse.
        if not bound and issue["code"] != "EARLY_REFRESH_OVERRUN":
            bound = prior or (previous if plan.repeat else None)
        if bound:
            issue.update(bound)
            end = bound["zomboni_upper_bound_cs"]
            cells = ", ".join(f"{r['row']}-{r['col']}" for r in bound["zomboni_rows"]
                              if r["upper_bound_cs"] == end)
            issue["message"] += f"，w{bound['zomboni_wave']} 冰车清除上界 +{end} cs（{cells}）"


def check_plan(plan: WavePlan, *, pressure: str = "auto", jitter_cs: int = 0) -> PlanReport:
    """Check nominal execution and optional pressure/jitter risks offline."""
    if type(jitter_cs) is not int or jitter_cs < 0:
        raise ValueError("jitter_cs must be a nonnegative integer")
    if pressure not in ("auto", "nominal", "GG", "0G", "00"):
        raise ValueError("Invalid pressure profile")
    if pressure in ("0G", "00"):
        absent = {"giga"} if pressure == "0G" else {"giga", "garg"}
        plan = replace(plan, waves=tuple(
            replace(w, zombies=tuple(z for z in w.zombies if z not in absent)) for w in plan.waves))
    board = plan.lineup
    cobs = [(r, c) for r, c, cell in board.items() if cell.plant == COB]
    duration = sum(w.wavelength for w in plan.waves)
    report = PlanReport(board.scene, len(cobs), duration, plan.repeat,
                        sorted(p.winter_rows(board)), plan.sun)
    report.rear_covered = rear_coverage(analyze_geometry(board))
    if plan.repeat and plan.waves[-1].wave == 20 and plan.waves[0].wave == 1:
        report.transition_cs = p.ROUND_TRANSITION_CS
    bounds = {w.wave: _bounds(w, pressure, board.land_rows) for w in plan.waves}
    _resources(plan, report, cobs)
    _probe_resources(plan, report, cobs, bounds, jitter_cs)
    flights = defaultdict(list)
    for e in sorted(report.cob_timeline, key=lambda shot: -shot["fifo_index"]):
        flights[e["wave"], e["t"], e["target"]].append(e["flight_cs"])
    if plan.game_speed > 5:
        report.alert(1, "GAME_SPEED", f"{plan.game_speed:g}x > 5x, scheduling instability")
    # M1 front contact already subtracts 20 px, giant attack ox=-30
    # (Zombie.cpp:L352, Plant.cpp:L5179-5196, 05:L504).
    fronts = {}
    for r in board.land_rows:
        edge = front(board, r)["contact_x"]
        fronts[r] = None if edge is None else edge - GIGA.attack[0]
    # Keep the wave tag: ice on the final tick of w precedes w+1 spawns
    # even when both share an absolute timestamp (Plant.cpp:L4249-4255).
    freezes = []
    start = 0
    for wave in plan.waves:
        freezes.extend((wave.wave, start + op.t) for op in wave.ops if op.card == "ice")
        start += wave.wavelength
    start = 0
    giants, imps, throws, blasts = [], [], [], []
    long_start, long_giants = 0, []
    extended = any(bounds[w.wave][1] > w.wavelength for w in plan.waves)
    lanes = None
    for wave in plan.waves:
        _hygiene(board, wave, report)
        result = dict(wave=wave.wave, start_cs=start, wavelength=wave.wavelength,
                      pressure=pressure, jitter_cs=jitter_cs, min_len=bounds[wave.wave][0],
                      max_len=bounds[wave.wave][1], snapshots=[], ending=[], windows=[], right_front=[])
        report.waves.append(result)
        refills = [e for e in report.ice_schedule if e["wave"] == wave.wave]
        if refills:
            result["ice_schedule"] = refills
        if wave.wave == 20:
            result["min_w20_len_cs"] = report.min_w20_len_cs
        result["pessimistic_cob_margin_cs"] = min(
            (e["pessimistic_margin_cs"] for e in report.cob_timeline
             if e["wave"] == wave.wave and e["pessimistic_margin_cs"] is not None), default=None)
        late = [op.t for op in wave.ops if op.t > result["min_len"]]
        if late:
            report.alert(1, "EARLY_REFRESH_OVERRUN",
                         f"最短波长 {result['min_len']} cs，{len(late)} 项操作可能跨波",
                         wave.wave, late[0])
        # A future ice can interrupt an animation already in progress.
        ice = tuple(sorted(hit - start for w, hit in freezes if w >= wave.wave and hit >= start))
        fresh = [Giant(z, r, wave.wave, start, ice) for r in board.land_rows
                 for z in wave.zombies if z in HP]
        giants.extend(fresh)
        if extended:
            long_giants.extend(replace(g, start=long_start, ice=()) for g in fresh)
            for g in long_giants:
                hits = (long_start + o.t - g.start for o in wave.ops if o.card == "ice")
                g.ice = tuple(sorted((*g.ice, *(hit for hit in hits if hit >= 0))))
        groups = defaultdict(list)
        for op in wave.ops:
            groups[op.t].append(op)
            if op.shot or op.op in ASH:
                blasts.append((start+op.t, op))
        groups.setdefault(wave.wavelength, [])
        cleared_diggers = set()
        lines = fronts.copy()
        for t, ops in groups.items():
            report._ops[wave.wave, t] = tuple(ops)
            events = [op.op for op in ops]
            if t == wave.wavelength:
                events.append("end")
            snap = dict(t=t, events=events, carry=[], coverage=[])
            result["snapshots"].append(snap)
            for op in ops:
                if op.row in lines and op.op == "fodder":
                    edge = grid_x(op.col) + (70 if op.card == "tall_nut" else 50) - GIGA.attack[0]
                    lines[op.row] = max(lines[op.row] or edge, edge)
                elif op.row in lines and op.op == "shovel":
                    lines[op.row] = fronts[op.row]
            active = tuple(g for g in giants if g.start <= start + t)
            _giants(report, wave, start+t, t, ops, giants, lines, snap, imps, throws)
            _digger_risks(board, report, wave, t, ops, cleared_diggers)
            if extended:
                _right_front(report, result, long_giants, lines, long_start, t, ops)
            snap["rows"] = _positions(wave, board, report, t, start, imps)
            _coverage(report, wave, ops, snap)
            add_windows(report, result, wave, snap, start, ops, imps, active, lines,
                        flights, card_lead, jitter_cs)
        assert len(result["windows"]) == sum(
            op.shot or op.op in ASH or op.card == "ice" for op in wave.ops)
        if result["max_len"] > wave.wavelength:
            _right_front(report, result, long_giants, lines, long_start, result["max_len"], ())
        long_start += result["max_len"]
        if fresh and wave.wave in (9, 19, 20):
            if lanes is None:
                lanes = {r: _lane_output(board, r) for r in board.land_rows}
            _ending(report, result, fresh, lanes, any(o.op == "ending_cleanup" for o in wave.ops))
        start += wave.wavelength
    assert not any(flights.values())
    _imp_risks(board, report, throws, blasts)
    if pressure == "00":
        _crush_limits(board, plan, report)
    return report

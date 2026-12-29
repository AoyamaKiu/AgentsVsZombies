"""Event-based plan checks. No process access or frame stepping.

Lawn references are to the pinned source in physics.py. Chapters 01-05
are in docs/knowledge. Policy advice (speed, repair, fodder, cleanup)
uses 05:L497-509 and scripts/pe10_classic_pure.cpp:L48-55,90-145,366-418.
"""
from collections import defaultdict
from dataclasses import dataclass
from math import gcd

from agents_vs_zombies.analyzer.combat import GARG_HP, GIGA, analyze_combat
from agents_vs_zombies.analyzer.geometry import (
    GLOOM, ICE, TALL, analyze_geometry, front, grid_x, rear_coverage,
)
from agents_vs_zombies.parser.lineup import COB
from . import physics as p
from .ir import ASH, WavePlan
from .report import PlanReport

# (cooldown, sun) Plant.cpp:L27,33-34,39-42,45,48,58,60.
# https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Plant.cpp#L27-L60
CARDS = {"puff": (750, 0), "sun_shroom": (750, 25), "lily": (750, 25),
         "ice": (5000, 75), "doom": (5000, 125), "cherry": (5000, 150),
         "jalapeno": (5000, 125), "squash": (3000, 50), "tall_nut": (3000, 125),
         "pot": (750, 25), "coffee": (750, 75)}
HP = {"giga": GIGA.hp, "garg": GARG_HP}  # Zombie.cpp:L347,381
COFFEE_LEAD = 298  # 01:L171-172, PVZ wiki 《精确数据》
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
    stock, demand = len(asleep), len(stored)
    slots, cd = plan.slots.get("ice", 1), CARDS["ice"][0]
    details = dict(stock=stock, demand=demand, slots=slots)
    if (stock and not spare and slots >= 2 and demand > stock and plan.waves[0].wave == 1
            and stored[0][1] > 3 and not any(w <= 3 for _, w, _ in direct)):
        report.alert(2, "ICE_STOCK_IDLE",
                     f"w1-w3 存冰 {stock} 格全满，{slots} 张冰卡闲置，全程需唤醒 {demand} 次",
                     1, **details)

    # Each empty cell and each consumed mushroom permits one refill.
    # The kth refill also needs the card used k-slots refills ago.
    vacancies = [0] * len(spare) + [hit for hit, _, _ in stored]
    refills = []
    for i, (hit, wave, op) in enumerate(stored[stock:]):
        ready = vacancies[i]
        if i >= slots:
            ready = max(ready, refills[i-slots] + cd)
        if ready > hit - COFFEE_LEAD:
            report.alert(1, "STORED_ICE_DEFICIT",
                         f"预存 {stock}，此时最多补冰 {i} 次，第 {stock+i+1} 次唤醒缺冰",
                         wave, op.t, refills=i, **details)
            return
        refills.append(ready)
    # In steady state every stored use must be replaced, and direct ice
    # shares the same cards. Opening stock is not recurring income.
    period = report.duration_cs + report.transition_cs
    if plan.repeat and (demand + len(direct)) * cd > slots * period:
        report.alert(1, "STORED_ICE_DEFICIT",
                     f"每周期需补冰 {demand} 次、现种 {len(direct)} 次，超过 {slots} 张冰卡的补充速率",
                     **details)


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
        _cobs(report, shots, cobs)
    if stored:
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


def _cobs(report, shots, cobs):
    roof = report.scene in p.ROOF
    if not roof:
        # Sort by actual launch, including negative wave-relative times.
        shots.sort(key=lambda e: e[0] - p.flight_cs(report.scene, e[2].row, e[2].col))
    # RoofFire reserves FIFO in request (impact) order. A nonintegral
    # rotation can change tails, hence flights, on subsequent rounds.
    turns = len(cobs) // gcd(len(shots), len(cobs)) if roof and report.repeat else 1
    for i, (hit, wave, op) in enumerate(shots):
        prev = _previous(shots, i, len(cobs), report)
        last = shots[(i - len(cobs)) % len(shots)][2]
        margins = []
        for turn in range(turns):
            cob = cobs[(i + turn * len(shots)) % len(cobs)]
            fire = hit - p.flight_cs(report.scene, op.row, op.col, cob[1])
            if prev is not None:
                ready = prev - p.flight_cs(report.scene, last.row, last.col, cob[1]) + p.COB_CD
                margins.append(fire - ready)
            if turn == 0:
                entry = dict(wave=wave, t=op.t, cob=cob, target=(op.row, op.col),
                             fire_cs=fire, hit_cs=hit, ready_cs=fire+p.COB_CD,
                             margin_cs=margins[0] if margins else None)
                report.cob_timeline.append(entry)
        if margins:
            worst = min(margins)
            entry["min_margin_cs"] = worst
            if report.cob_reuse_margin is None or worst < report.cob_reuse_margin:
                report.cob_reuse_margin = worst
            if worst < 0:
                report.alert(0, "COB_CD", f"FIFO gap {worst+p.COB_CD} < {p.COB_CD} cs",
                             wave, op.t, margin_cs=worst)
    report.cob_timeline.sort(key=lambda e: e["fire_cs"])
    report.alert(2, "COB_SWAP", "If no giants and repair cards are ready, ARMING/LOADING "
                 "swap takes 320 + 625 = 945 cs vs 3475 cs reload")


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


def _giants(report, wave, now, t, ops, giants, fronts, snap, imps):
    threats = defaultdict(list)
    for g in giants:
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
    for (source, left, line), names in threats.items():
        report.alert(1, "SMASH_LINE", f"w{source} {', '.join(names)} mX={left} "
                     f"<= {line} px before impact", wave.wave, t, line=line, from_wave=source)
    # A partial hit can close the optimistic damage budget without
    # excluding a survivor. Keep projecting that risk up to first contact.
    giants[:] = [g for g in giants if g.guaranteed < HP[g.name]
                 and (g.damage < HP[g.name] or (g.smash_line is None and fronts[g.row] is not None))]
    imps[:] = [g for g in imps if g.throw <= now or g.damage < HP[g.name]]


def _positions(wave, board, report, t, start, imps):
    rows = {}
    ice = tuple(op.t for op in wave.ops if op.card == "ice" and op.t <= t)
    cache = {}
    for r in range(1, board.rows+1):
        row = rows[str(r)] = {}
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


def _ending(report, result, fresh, io_levels):
    for g in fresh:
        hp = HP[g.name]
        io = io_levels[g.row]
        result["ending"].append(dict(row=g.row, name=g.name, damage=g.damage,
                                     guaranteed=g.guaranteed, required=hp, io_level=io))
        if g.damage < hp:
            remaining = hp - g.damage
            if io:
                level, code = 1, "ENDING_NATURAL_OUTPUT"
                message = f"r{g.row} {g.name} IO={io}，余 {remaining} HP 需自然输出补足，请核对拖延与垫材"
            else:
                level, code = 0, "ENDING_DAMAGE"
                message = f"r{g.row} {g.name} {g.damage} < {hp} HP, {remaining} HP carryover"
            report.alert(level, code, message, g.wave, row=g.row, io_level=io,
                         damage=g.damage, remaining=remaining)
        elif g.guaranteed < hp:
            report.alert(1, "ENDING_PARTIAL", f"r{g.row} {g.name} full coverage only "
                         f"{g.guaranteed} of {g.damage} HP", g.wave)


def check_plan(plan: WavePlan) -> PlanReport:
    board = plan.lineup
    cobs = [(r, c) for r, c, cell in board.items() if cell.plant == COB]
    duration = sum(w.wavelength for w in plan.waves)
    report = PlanReport(board.scene, len(cobs), duration, plan.repeat,
                        sorted(p.winter_rows(board)), plan.sun)
    report.rear_covered = rear_coverage(analyze_geometry(board))
    if plan.repeat and plan.waves[-1].wave == 20 and plan.waves[0].wave == 1:
        report.transition_cs = p.ROUND_TRANSITION_CS
    _resources(plan, report, cobs)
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
    giants, imps = [], []
    io_levels = None
    for wave in plan.waves:
        _hygiene(board, wave, report)
        result = dict(wave=wave.wave, start_cs=start, wavelength=wave.wavelength,
                      snapshots=[], ending=[])
        report.waves.append(result)
        # A future ice can interrupt an animation already in progress.
        ice = tuple(hit - start for w, hit in freezes if w >= wave.wave)
        fresh = [Giant(z, r, wave.wave, start, ice) for r in board.land_rows
                 for z in wave.zombies if z in HP]
        giants.extend(fresh)
        groups = defaultdict(list)
        for op in wave.ops:
            groups[op.t].append(op)
        groups.setdefault(wave.wavelength, [])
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
            _giants(report, wave, start+t, t, ops, giants, lines, snap, imps)
            snap["rows"] = _positions(wave, board, report, t, start, imps)
            _coverage(report, wave, ops, snap)
        if fresh and wave.wave in (9, 19, 20):
            if io_levels is None:
                io_levels = {r["row"]: r["io_level"] for r in analyze_combat(board)["rows"]}
            _ending(report, result, fresh, io_levels)
        start += wave.wavelength
    return report

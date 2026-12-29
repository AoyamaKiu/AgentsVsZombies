"""Local effect windows on the nominal event track, without tick stepping.

Lawn references use the revision in physics.py. Chapters 01-05 refer to
docs/knowledge. Keep other events fixed, including conditional throw origins.
"""
from functools import lru_cache

from . import physics as p
from .ir import ASH


def first_true(stop, predicate, *, start=0):
    """First true integer in [start, stop), or stop. Predicate is nondecreasing."""
    lo, hi = start, stop
    while lo < hi:
        mid = (lo + hi) // 2
        if predicate(mid):
            hi = mid
        else:
            lo = mid + 1
    return lo


def _edge(t, end, safe, phases):
    """Search outwards from a covered time, splitting at phase changes."""
    sign = 1 if end > t else -1
    for limit in sorted({end, *(x for x in phases if min(t, end) < x < max(t, end))},
                        reverse=sign < 0):
        if not safe(limit):
            gap = first_true(abs(limit - t), lambda i: not safe(t + sign * (i + 1)))
            return t + sign * gap
        t = limit
    return end


def _targets(snap, start, imps, carry, op):
    """Resolve the nominal cohort, including carry and conditional throws."""
    reach = 0 if op.op == "jalapeno" else (p.DOOM_BLAST if op.op == "doom" else p.DEFAULT_BLAST)[1]
    for lane, enemies in snap["rows"].items():
        row = int(lane)
        if abs(row - op.row) > reach:
            continue
        parents = iter(g for g in imps if g.row == row and g.throw <= start + op.t)
        for label in enemies:
            if label.startswith("imp"):
                parent = next(parents)
                yield row, "imp", parent
            else:
                yield row, label, None
    for g in carry:
        if abs(g.row - op.row) <= reach:
            yield g.row, g.name, g


def _covered(scene, wave, start, winter, op, target, t, ice):
    row, name, source = target
    if name == "imp":
        elapsed = start + t - source.throw
        if elapsed < 0:
            return False
        x, low, high = p.imp_envelope(source.origin, elapsed, scene in p.ROOF)
        if op.op == "jalapeno":
            return True
        return p.coverage(scene, op, row, name, x, altitude=high, altitude_min=low) == "full"
    rise = 0
    if source is not None:
        if start + t < source.start:
            return False
        x = source.advance(start + t, row in winter)
    else:
        if t < 0:
            return False
        ice = tuple(hit for hit in ice if 0 <= hit <= t)
        if name == "backup":
            rise = p.backup_rise(t, row in winter, ice)
            if rise is None:
                return False
        x = p.position(name, wave.wave, t, row in winter, ice)
    if op.op == "jalapeno":
        # Plant.cpp:L4272-4283, Zombie.cpp:L8091-8110. Same row,
        # still subject to the board edge for grounded rectangles.
        return (rise or name in ("pole", "dolphin", "digger")
                or int(x[1]) + p.BOX.get(name, p.DEFAULT)[0] <= 800)
    return p.coverage(scene, op, row, name, x, rise) == "full"


def _ice_guard(scene, wave, winter, snap, ice, phases):
    """Preserve nominal full hits on the same wave's spawn envelopes.

    Re-evaluate the freeze integration, including when a shifted activation
    crosses a blast. Conditional throws still use the nominal parent history.
    """
    other = list(ice)
    other.remove(snap["t"])
    checks = []
    for blast in wave.ops:
        if not (blast.shot or blast.op in ASH):
            continue
        phases.add(blast.t)
        for lane, enemies in snap["rows"].items():
            for name in enemies:
                if name.startswith("imp"):
                    continue
                target = int(lane), name, None
                if blast.op == "jalapeno" and blast.row != target[0]:
                    continue
                if _covered(scene, wave, 0, winter, blast, target, blast.t, ice):
                    checks.append((blast, target))

    def preserved(t):
        moved = tuple(sorted((*other, t)))
        return all(_covered(scene, wave, 0, winter, blast, target, blast.t, moved)
                   for blast, target in checks)

    return preserved


def add_windows(report, result, wave, snap, start, ops, imps, active, lines, flights, lead, jitter):
    """Intersect the coverage intervals of all nominally full targets.

    Partial/missed cohorts remain visible in coverage and are never certified.
    The impact delay erodes the right edge, not the FIFO launch gap.
    """
    scene, winter = report.scene, report.winter_rows
    ice = tuple(o.t for o in wave.ops if o.card == "ice")
    carry = [g for g in active if g.wave != wave.wave]
    for op in ops:
        if not (op.shot or op.op in ASH or op.card == "ice"):
            continue
        entry = dict(op=op.op, t=op.t, row=op.row, col=op.col)
        result["windows"].append(entry)
        phases = set(ice)
        if op.shot:
            flight = flights.get((wave.wave, op.t, (op.row, op.col)))
            entry["flight_cs"] = flight.pop() if flight else None
            delay = p.empty_lane_delay(scene, op.row)
        else:
            # 01:L163-173, Plant.cpp:L305,415,4436. Coffee activation
            # depends on update order (298 or 299 cs). IR stores effect t.
            base = lead(scene, op.card)
            delay = 1 if base == 298 else 0
            entry["activation_cs"] = [base, base + delay]
        entry["impact_cs"] = [op.t, op.t + delay]
        # Only explicitly pre-wave effects may probe before spawn.
        begin = op.t - jitter if op.t < 0 else 0
        end = wave.wavelength
        if op.op == "coral_clear" and wave.wave == 20:
            # 01:L359, 02:L277, 04:L258-259. Board.cpp:L4826-4829,5071-5074,
            # Plant.cpp:L4257. Require ice before the pool spawn check.
            if op.shot:
                begin, end = 200, min(end, 200 + 50 - 1)
            else:
                end = min(end, 200 - 1)

        targets = []
        if op.card == "ice":
            preserved = _ice_guard(scene, wave, winter, snap, ice, phases)
            # Plant.cpp:L4249-4255, Zombie.cpp:L8349-8372. Control
            # before the earliest still-live giant reaches the front.
            for g in active:
                line = lines[g.row]
                if line is None:
                    continue
                other = list(g.ice)
                other.remove(start + op.t - g.start)

                def touches(t):
                    x = p.position(g.name, g.wave, start+t-g.start, g.row in winter, other)
                    return int(x[0]) <= line

                # A breach already recorded by SMASH_LINE is not a future
                # deadline. Keep other giants' deadlines and the ice guard.
                if touches(op.t):
                    continue
                end = first_true(end + 1, touches, start=max(begin, op.t)) - 1
        else:
            candidates = list(_targets(snap, start, imps, carry, op))
            for target in candidates:
                if _covered(scene, wave, start, winter, op, target, op.t, ice):
                    targets.append(target)
                    _, name, source = target
                    if name == "imp":
                        release = source.throw - start
                        begin = max(begin, release)
                        phases.update(release + d for d in p.imp_phases(source.origin, scene in p.ROOF))
            entry.update(full_targets=len(targets), unchecked_targets=len(candidates)-len(targets))
            if candidates and not targets and op.op != "coral_clear":
                entry.update(t_min=None, t_max=None, left_margin_cs=None, right_margin_cs=None,
                             status="no_full_target")
                continue

        @lru_cache(None)
        def safe(t):
            if not begin <= t <= end:
                return False
            if op.card == "ice":
                return preserved(t)
            return all(
                _covered(scene, wave, start, winter, op, target, t, ice) for target in targets)

        if not safe(op.t):
            entry.update(t_min=None, t_max=None, left_margin_cs=None, right_margin_cs=None,
                         status="outside")
            continue
        left = _edge(op.t, begin, safe, phases)
        right = _edge(op.t, end, safe, phases) - delay
        a, b = op.t - left, right - op.t
        entry.update(t_min=left, t_max=right, left_margin_cs=a, right_margin_cs=b,
                     status="delay_risk" if b < 0 else "covered" if targets else "timing_only")
        if b < 0:
            report.alert(1, "ACTIVATION_DELAY", f"{op.op} 生效延迟超窗 {-b} cs", wave.wave, op.t)
        if jitter:
            early, late = op.t - jitter, op.t + jitter
            ok = [safe(t) and safe(t + delay) for t in (early, late)]
            entry["jitter_safe"] = ok
            if min(a, b) >= 0 and (min(a, b) < jitter or not all(ok)):
                report.alert(1, "FRAGILE_TIMING",
                             f"{op.op} r{op.row} 窗口 [{left},{right}]，左右余量 {a}/{b} cs",
                             wave.wave, op.t, row=op.row, col=op.col, op=op.op,
                             left_margin_cs=a, right_margin_cs=b, safe_jitter_cs=min(a, b))

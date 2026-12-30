"""Analytical envelopes, in memory pixels and centiseconds.

Lawn files below are local external/PlantsVsZombies-decompilation at
https://github.com/ruslan831/PlantsVsZombies-decompilation/tree/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn
01, 02, 03 refer to the numbered chapters of docs/knowledge.
AvZ2 coordinates and roof timing (already listed in THIRD_PARTY_NOTICES):
https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/src/avz_click.cpp#L46-L53
https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/src/avz_cob_manager.cpp#L30-L49
https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/inc/avz_cob_manager.h#L273-L282
"""
from bisect import insort
from dataclasses import dataclass
from functools import lru_cache
from math import ceil, inf, isqrt, log, sqrt

from agents_vs_zombies.analyzer.geometry import ICE, ROCK, SPIKE, TALL, WINTER, grid_x
from agents_vs_zombies.data import blast, get_entity, initial_speed_range, mechanic, walking_speed
from agents_vs_zombies.parser.lineup import COB

# PVZ wiki 《精确数据》, 03:L121-124.
COB_CD = mechanic("cob_cd")
# Survival repick: Board.cpp:L1233-1235,5461,5486, GameConstants.h:L41,
# 02:L297,461. First observable countdown after the initial decrement.
ROUND_TRANSITION_CS = mechanic("round_transition")
ROOF = ("RE", "ME")
_roof = mechanic("roof_flight_table")
ROOF_FLIGHT = tuple(zip(_roof["threshold"], _roof["flight"], strict=True))
_LAND, _EMPTY = map(int, mechanic("cob_flight")["land"].split("~"))
_POOL = mechanic("cob_flight")["pool"]
# Board.cpp:L9727-9735, Zombie.cpp:L8633-8641. HP from M1.
ASH_DAMAGE = mechanic("ash_damage")
# Plant.cpp:L4354-4371, Projectile.cpp:L613 (radius, row range).
DEFAULT_BLAST = blast("blast_radius_cob")
DOOM_BLAST = blast("blast_radius_doom")
# Plant.cpp:L39,L415,L4436, 01:L94,171-173. Optimistic daytime coffee.
ICE_CD = get_entity("ice_shroom")["cd"]
COFFEE_LEAD = mechanic("coffee_wake") + get_entity("ice_shroom")["lead"] - 1


def stored_ice_schedule(hits, stock, empty_slots, slots, cd=ICE_CD,
                        coffee_lead=COFFEE_LEAD, direct_uses=()):
    """Return one absolute-clock record per wake requiring a refill.

    hits are effect times, direct_uses are fixed planting times. A card
    slot is committed for [plant, plant + cd). A cell stays occupied
    through coffee activation. Carry a late refill forward even if the
    requested wake has already missed its deadline.
    """
    if min(stock, empty_slots, coffee_lead) < 0 or slots < 1 or cd < 1:
        raise ValueError("Invalid ice capacity or timing")
    hits = sorted(hits)
    reservations = sorted(direct_uses)
    vacancies = [0] * empty_slots + hits[:stock]
    schedule = []
    for i, hit in enumerate(hits[stock:]):
        # With no declared storage at all, the requested wake itself
        # is the first possible vacancy (necessarily too late for coffee).
        ready = max(0, vacancies[i] if vacancies else hit)
        # Even future direct plantings reserve capacity. For each block
        # of 'slots' uses inside one CD, skip its open forbidden interval.
        for j in range(len(reservations) - slots + 1):
            first, last = reservations[j], reservations[j+slots-1]
            if last - first < cd and last - cd < ready < first + cd:
                ready = first + cd
        insort(reservations, ready)
        if vacancies:
            vacancies.append(max(hit, ready + coffee_lead))
        needed = hit - coffee_lead
        schedule.append(dict(wake_index=stock+i+1, hit_cs=hit, needed_by_cs=needed,
                             ready_cs=ready, margin_cs=needed-ready,
                             deficit_cs=max(0, ready-needed), empty_slots=empty_slots,
                             idle_card_slots=max(0, slots-empty_slots)))
    assert len(schedule) == max(0, len(hits)-stock)
    return schedule


def empty_lane_delay(scene, row):
    """Projectile.cpp:L548-582, 01:L135-140, 03:L121. Land only."""
    return 0 if scene in ROOF or (scene in ("PE", "FE") and row in (3, 4)) else _EMPTY - _LAND


def flight_cs(scene, row, col, tail=None):
    """Nominal occupied land lane. An empty lane can delay impact by 0..3 cs."""
    if scene in ROOF:
        if tail not in range(1, len(ROOF_FLIGHT) + 1):
            raise ValueError("Roof flight requires a valid cob tail column")
        threshold, base = ROOF_FLIGHT[tail - 1]
        return base + max(0, ceil((threshold - int(80 * col + .5)) / 32))
    return _POOL if scene in ("PE", "FE") and row in (3, 4) else _LAND


# Zombie.cpp:L131,271,285,351,394. ox,oy,width,height (01:L386-399).
DEFAULT = tuple(get_entity("zombie")["hitbox"]["defense"])
BOX = {name: tuple(get_entity(name)["hitbox"]["defense"])
       for name in ("football", "digger", "zomboni", "giga", "garg")}
GIANT = BOX["giga"]


@lru_cache
def blast_center(col, plant=False):
    """Return world x and zero-based grid column used for impact Y.

    Plant.cpp:L4513,4811-4812, Projectile.cpp:L499-508,611-613:
    aim - 47 - 40 sets projectile position, then +80 for the blast.
    Board.cpp:L9013-9035, docs/knowledge/01 《玉米加农炮全生命周期》.
    Cherry/Doom are already centered (Plant.cpp:L4354-4371, 01:L163-164).
    """
    aim = int(80 * col + .5)
    x = aim if plant else aim - 47 - 40 + 80
    return x, max(0, ((aim if plant else x - 80) - 40) // 80)


def _span(scene, row, target, zombie, rise, col, x, plant, altitude, altitude_min=None):
    """Signed gap. Distinguish an exact tangent from no intersection.

    Board.cpp:L9099-9152,9204-9248,9713-9735, Plant.cpp:L93,128,4339-4340.
    Zombie.cpp:L7965,6028-6031,8266-8272: top moves down by -altitude
    during emergence, the bottom stays fixed. Treat an empty clipped
    rect as absent. Projectile.cpp:L613 gates even roof hits by row.
    For thrown Imps both edges shift. Zombie.cpp:L131,601-610,4284,
    6063-6067,7951-7965,8258-8274 and SexyAppFramework/Rect.h:L77,111:
    truncate mY + mBodyY as a sum, including when it crosses zero.
    GameConstants.h:L18, Board.cpp:L9142-9150 give the absolute origin.
    """
    radius, reach = DOOM_BLAST if plant == "doom" else DEFAULT_BLAST
    if abs(row - target) > reach:
        return -1
    _, oy, _, height = BOX.get(zombie, DEFAULT)
    if rise >= height:
        return -1
    pitch = 100 if scene in ("DE", "NE") else 85
    origin = 80 - (10 if scene in ROOF else 0)
    cy = origin + (row - 1) * pitch + 40
    y = origin + (target - 1) * pitch - 30
    if scene in ROOF:
        cy += max(0, 5 - blast_center(col, plant)[1]) * 20
        y += int(max(0, 440 - (x + 40)) * .25)
    top = oy + int(y - altitude)
    # For possible hits take the union of vertical positions. Guaranteed
    # hits are checked separately at both altitude extremes.
    bottom = top + height if altitude_min is None else oy + int(y - altitude_min) + height
    dy = max(0, top + rise - cy, cy - bottom)
    return -1 if dy > radius else isqrt(radius * radius - dy * dy)


def horizontal_radius(scene, row, target, zombie="backup", rise=0, *,
                      col=9, x=720, plant=False, altitude=0):
    """Horizontal blast reach in whole pixels, zero if clipped away."""
    return max(0, _span(scene, row, target, zombie, rise, col, x, plant, altitude))


def coverage(scene, op, row, name, interval, rise=0, altitude=0, altitude_min=None):
    """Classify a left-facing mX interval. Include both sides of the rect."""
    return _coverage(scene, op.row, op.col, False if op.shot else op.op, row,
                     name, int(interval[0]), int(interval[1]), rise, altitude, altitude_min)


def _board_limit(name, rise, altitude):
    # Zombie.cpp:L8091-8110 checks off-ground phases first, then excludes
    # grounded rectangles wholly beyond WIDE_BOARD_WIDTH (01:L33-37).
    return inf if rise or altitude or name in ("pole", "dolphin", "digger") else 800


def _roof_steps(lo, hi):
    while lo <= hi:
        end = hi if lo > 400 else min(hi, lo + (400 - lo) % 4)
        yield lo, end
        lo = end + 1


def cob_margin(scene, row, col, name, interval, rise=0):
    """Signed horizontal slack for full same-row coverage, including board clipping.

    A negative value is the worst overrun. No horizontal margin exists when
    the target is entirely clipped vertically on any part of the interval.
    """
    lo, hi = map(int, interval)
    cx = blast_center(col)[0]
    ox, _, width, _ = BOX.get(name, DEFAULT)
    limit = _board_limit(name, rise, 0)
    steps = _roof_steps(lo, hi) if scene in ROOF else [(lo, hi)]
    margin = inf
    for left, right in steps:
        gap = _span(scene, row, row, name, rise, col, left, False, 0)
        if gap < 0:
            return None
        margin = min(margin, left + ox + width - (cx - gap),
                     min(limit, cx + gap) - (right + ox))
    return margin


@lru_cache(maxsize=4096)
def _coverage(scene, aim, col, plant, row, name, lo, hi, rise, altitude, altitude_min):
    cx, _ = blast_center(col, plant)
    ox, _, width, _ = BOX.get(name, DEFAULT)

    limit = _board_limit(name, rise, altitude)

    def classify(left, right):
        args = scene, aim, row, name, rise, col, left, plant
        gap = _span(*args, altitude)
        if altitude_min is None or altitude_min == altitude:
            return status(left, right, gap)
        if status(left, right, min(gap, _span(*args, altitude_min))) == "full":
            return "full"
        best = _span(*args, altitude, altitude_min)
        return "miss" if status(left, right, best) == "miss" else "partial"

    # Roof height is piecewise constant in integer x. Check both ends of
    # each step (Board.cpp:L9104-9109), never time-step the battlefield.
    def status(left, right, gap):
        edge = min(limit, cx + gap)
        if gap < 0 or left + ox > edge or right + ox + width < cx - gap:
            return "miss"
        if right + ox <= edge and left + ox + width >= cx - gap:
            return "full"
        return "partial"

    if scene not in ROOF or lo >= 400:
        return classify(lo, hi)
    states = set()
    # No roof height can rescue a horizontally out-of-range rectangle.
    radius = (DOOM_BLAST if plant == "doom" else DEFAULT_BLAST)[0]
    left = max(lo, cx - radius - ox - width)
    right = min(hi, cx + radius - ox)
    if left > right:
        return "miss"
    if (left, right) != (lo, hi):
        states.add("miss")
    for start, end in _roof_steps(left, right):
        states.add(classify(start, end))
    return states.pop() if len(states) == 1 else "partial"


# Zombie.cpp:L585,2793-2795,2884-2895,2947-2968, Zombie.h:L28.
# 01:L347,541: 300..311 slide + 42..84 point (winter slows animation).
RISE_CS = mechanic("backup_rise")
SUMMON = mechanic("dancer_summon")
BACKUP_OFFSET = 100  # Zombie.cpp:L2827-2830


def backup_rise(t, winter, ice=()):
    """Largest remaining depth among plausible first summons."""
    latest = 311 + (84 if winter else 42)
    earliest = SUMMON
    # Immobilization stops the leader's phase counter (Zombie.cpp:
    # L4234-4237,8349-8372). Already rising followers are immune (L7999).
    for hit in ice:
        if hit < earliest:
            earliest += _FREEZE[bool(winter)][0] - 1
        if hit < latest:
            latest += _FREEZE[0][1] - 1
    if t < earliest:
        return None
    # Floor division of a fractional cs still yields a float. The clipped
    # hitbox and isqrt in _span require whole pixels.
    return max(0, 200 - int(200 * max(0, t - latest) // RISE_CS))


def winter_rows(board):
    # Same static splash opportunity as analyzer.combat._weapons.
    return {row for r, _, p in board.items() if p.plant_awake and p.plant == WINTER
            and r in board.land_rows for row in board.land_rows if abs(r - row) <= 1}


# Zombie.cpp:L91,162-165,312,350,391, docs/knowledge/02 《3.1 出生点横坐标》.
SPECIAL = {name: tuple(get_entity(name)["spawn"]["x"])
           for name in ("pole", "zomboni", "giga", "garg")}
_SPAWN = get_entity("zombie")["spawn"]["x"]
FLAG_SHIFT = mechanic("flag_offset")


def spawn(name, wave):
    shift = FLAG_SHIFT if wave in (10, 20) else 0
    return SPECIAL.get(name, (_SPAWN[0] + shift, _SPAWN[1] + shift))


# Zombie.cpp:L285,1104-1111,2681-2688,7986-8042, 01:L283,310,334,389.
# Tunneling (State 32) is unaffected by winter or freeze.
DIGGER_SLOW, DIGGER_FAST = initial_speed_range("digger")
DIGGER_TURN = 10


def digger_tunnel_boundary(scene, aim_row, target_row, col, t, wave=1, plant=False):
    """Bounds at wave-relative t. Only certify State 32 while the fast
    edge is still underground. Return None margins outside blast reach
    or after that edge starts rising. plant is False, 'cherry' or 'doom'.

    Board.cpp:L9729, Projectile.cpp:L613, 01:L154,389. Invert blast_center
    at an integer pixel (the column denotes the centre of its rounding bin).
    """
    lo, hi = spawn("digger", wave)
    left, right = lo - DIGGER_FAST*t, hi - DIGGER_SLOW*t
    underground = t >= 0 and left >= DIGGER_TURN
    gap = _span(scene, aim_row, target_row, "digger", 0, col, int(left), plant, 0)
    cx = blast_center(col, plant)[0]
    ox, _, width, _ = BOX["digger"]
    limit = int(left) + ox + width + gap if underground and gap >= 0 else None
    # On a flat board the radius is constant across the lane. Keep both
    # inclusive mX limits so simultaneous blasts can cover it jointly.
    hit_x = (cx-gap-ox-width, cx+gap-ox) if limit is not None else None
    return dict(underground=underground, state=32 if underground else None, hit_x=hit_x,
                x_left=left, x_right=right, horizontal_radius=max(0, gap), cx=cx,
                max_cx=limit, max_col=None if limit is None else (limit-blast_center(0, plant)[0])/80,
                left_margin_px=None if limit is None else limit-cx)


_VEHICLE_MIN, _VEHICLE_MAX = initial_speed_range("zomboni")


def _zomboni(x, t):
    # Zombie.cpp:L3909-3918, 01:L298-302. Solve x' = .9995*x + .1
    # as a geometric progression until x <= 400, then coast.
    flat = (x - 700) / _VEHICLE_MAX
    if t <= flat:
        return x - _VEHICLE_MAX * t
    t -= flat
    curve = min(t, ceil(log(.4) / log(.9995)))
    return 200 + 500 * .9995 ** curve - _VEHICLE_MIN * (t - curve)


def zomboni_crush_time(contact_x, wave=1):
    """First integer cs of contact from the fastest spawn, relative to spawn.

    Zombie.cpp:L395,3909-3918,6344,7986-8042, Plant.cpp:L5179-5196.
    Truncate before testing the attack offset, including on the curve.
    """
    x = spawn("zomboni", wave)[0]
    lo, hi = 0, 1
    while int(_zomboni(x, hi)) + 10 > contact_x:
        hi *= 2
    while lo < hi:
        mid = (lo + hi) // 2
        if int(_zomboni(x, mid)) + 10 <= contact_x:
            hi = mid
        else:
            lo = mid + 1
    return lo


# SeedType IDs (also used in parser.lineup and analyzer.geometry):
# https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/ConstEnums.h#L1012-L1059
# Plant.cpp:L115,267,280,286,380,
# L5179-5196, Zombie.cpp:L6344. 01:L86-105,404-411. Both edges below
# include the 20 px overlap requirement. A cob is anchored at its tail.
@dataclass(frozen=True)
class PlantTarget:
    col: int
    plant: str
    left_x: int
    contact_x: int
    hp: int


def _targets(board, row, *, crush=False):
    for col in range(board.cols, 0, -1):
        cell = board.cell(row, col)
        seed, x = cell.plant, grid_x(col)
        if cell.pumpkin:
            if crush or not cell.ladder:
                yield PlantTarget(col, "pumpkin", x+20, x+80, 4000)
            continue
        if seed is None and (board.cob_anchor(row, col) or not cell.occupied):
            continue
        # 01:L337,339, Zombie.cpp:L6279-6293,6969. Ignore plants
        # skipped by the vehicle, and ground spikes for ordinary bites.
        if crush and (seed in (2, 17, 20, 27) or (seed in (ICE, 15) and cell.plant_awake)):
            continue
        if not crush and (seed in (ROCK, SPIKE) or cell.ladder):
            continue
        if seed == COB:
            yield PlantTarget(col, "cob", x+20, x+120, 300)
        elif seed == TALL:
            yield PlantTarget(col, "tall_nut", x+30, x+70, 8000)
        elif seed == 3:
            yield PlantTarget(col, "wall_nut", x+30, x+50, 4000)
        else:
            name = f"seed_{seed}" if seed is not None else cell.base
            yield PlantTarget(col, name, x+30, x+50, 400 if seed == 36 else 300)


def zomboni_wave_upper_bound(board, wave=1):
    """Earliest contact and per-land-lane limits for an unimpeded vehicle."""
    rows = []
    for row in board.land_rows:
        target = next(_targets(board, row, crush=True), None)
        if target:
            rows.append(dict(row=row, col=target.col, plant=target.plant,
                             contact_x=target.contact_x,
                             upper_bound_cs=zomboni_crush_time(target.contact_x, wave)))
    if not rows:
        return None
    return dict(zomboni_wave=wave, zomboni_rows=rows,
                zomboni_upper_bound_cs=min(r["upper_bound_cs"] for r in rows))


# Plant.cpp:L4249-4255, Zombie.cpp:L4508-4524,7461-7478,8349-8372,
# docs/knowledge/01 《速度模型与减速免疫》. Counters run concurrently.
CHILL_CS = mechanic("ice_chill_total") - 1
_FREEZE = (mechanic("ice_freeze_first"), mechanic("ice_freeze_second"))
_THROW_CS = mechanic("imp_throw")[0]
THROW_X = 400  # Zombie.cpp:L2211, mechanics.json imp_throw


def _motion_windows(winter, ice, slow, sustained, *, cold=0):
    """Unfrozen intervals with their movement or animation speed factor."""
    thaw = 0
    for hit in (*ice, inf):
        if thaw < hit:
            if sustained:
                yield thaw, hit, .5
            else:
                if thaw < cold:
                    yield thaw, min(cold, hit), .5
                if cold < hit:
                    yield max(thaw, cold), hit, 1
        second = hit < cold or (winter and not slow)
        duration = _FREEZE[second][slow]
        thaw, cold = hit + duration - 1, hit + CHILL_CS


def throw_time(trigger, winter, ice):
    """Earliest release on the giant's clock, including mid-throw ice.

    Zombie.cpp:L2141,2208-2214,6553-6575, 01:L495. Accumulate 105 cs
    of animation at normal speed, half speed when chilled, zero frozen.
    """
    remaining = _THROW_CS
    for start, end, rate in _motion_windows(winter, ice, False, winter):
        start = max(start, trigger)
        if end <= start:
            continue
        if remaining <= (end - start) * rate:
            return start + ceil(remaining / rate)
        remaining -= (end - start) * rate


@lru_cache(maxsize=512)
def walk_time(t, winter, ice, slow, *, sustained=False):
    """Equivalent unchilled walking time, integrating disjoint freeze windows.

    Zombie.cpp:L8349-8372, docs/knowledge/01 《速度模型与减速免疫》.
    Fast edge does not rely on Winter splash. A pre-chilled target can
    thaw sooner. Slow edge assumes sustained Winter splash where available.
    """
    if not ice:
        return t / 2 if sustained or (winter and slow) else t
    total = 0
    for start, end, rate in _motion_windows(winter, ice, slow, sustained or (winter and slow)):
        if start >= t:
            break
        total += (min(end, t) - start) * rate
    return total


# 01:L266-312, Zombie.cpp:L1096-1158,3998-4040,
# PVZ wiki 《僵尸速度》.
# Left edge uses M1's pessimistic speed parameter. Right edge uses
# slowest cycle mean v*.47*(N+1)/N. No animation-phase guarantee.
SPEED = {name: walking_speed(name) for name in ("pole", "football", "garg", "giga")}
_DOLPHIN = walking_speed("dolphin")


def position(name, wave, t, winter=False, ice=()):
    """Unobstructed mX envelope, conditional on survival. No tick loops."""
    lo, hi = spawn(name, wave)
    return _position(name, lo, hi, t, winter, tuple(ice))


@lru_cache(maxsize=1024)
def _position(name, lo, hi, t, winter, ice):
    if name == "zomboni":
        return _zomboni(lo, t), _zomboni(hi, t)
    if name == "digger":
        # Zombie.cpp:L2681-2688,2766-2773,1104-1111, 01:L284,310.
        turn = (lo - DIGGER_TURN) / DIGGER_FAST
        return (max(9, lo - DIGGER_FAST * t),
                max(hi - DIGGER_SLOW * t, DIGGER_TURN + .12 * max(0, t - turn - 130 - 350)))
    if name == "dolphin":
        # Zombie.cpp:L1764-1789, 01:L289,312,344,536. Free swim,
        # jump-in pause then -70. Pool entry itself cannot freeze.
        def swim(x, v, pause, ride):
            entry = (x - 720) / v
            if t < entry:
                return x - t * v
            return 720 if t < entry + pause else 650 - (t - entry - pause) * ride
        vmin, vmax, n = _DOLPHIN
        slow = vmin * .47 * (n + 1) / n
        if not winter and not ice:
            return swim(lo, vmax, 282, vmax), swim(hi, slow, 282, vmin)
        # Allow a full pool freeze per Ice-shroom on the delayed edge
        # (Zombie.cpp:L8361-8364). Fast edge allows immune jump timing.
        return (swim(lo, vmax, 282, vmax),
                swim(hi, slow / 2, 563 + (_FREEZE[1][0] - 1) * len(ice), vmin * .4))
    fast = walk_time(t, winter, ice, False)
    slow = walk_time(t, winter, ice, True)
    if name in ("dancing", "backup"):
        # 01:L292,347,541. Earliest forward motion after 200 cs hold.
        left = lo - .5 * min(fast, 311) - .45 * max(0, fast - SUMMON - 200)
        right = hi - .5 * .47 * 27 / 26 * min(slow, 300 / (2 if winter else 1))
        if name == "backup":
            return left - BACKUP_OFFSET, right + BACKUP_OFFSET
        return left, right
    vmin, vmax, n = SPEED[name]
    return lo - vmax * fast, hi - vmin * .47 * (n + 1) / n * slow


def _imp_arcs(parent, roof):
    # Zombie.cpp:L2137-2195,2252-2268, Zombie.h:L32, 01:L288,328.
    for x in parent:
        distance = max(-140, x - 360 - 180) if roof else max(40, x - 360)
        for d in (distance, distance - 100 if distance > 140 else distance):
            v = .5 * d / 3 * .05
            b = v - .05 / 2
            end = ceil((b + sqrt(b*b + 2 * .05 * 88)) / .05)
            yield x, v, end


def imp_phases(parent, roof):
    """Adjacent integer apex and landing times of the bounding arcs."""
    for _, v, end in _imp_arcs(parent, roof):
        apex = int(v / .05)
        yield from (apex, apex + 1, end - 1, end)


@lru_cache(maxsize=512)
def imp_envelope(parent, elapsed, roof=False):
    """Thrown Imp envelope from parent x at release. Return x and altitude bounds.

    Zombie.cpp:L2137-2195,2252-2268, Zombie.h:L32, 01:L288,328.
    Solve h=88+v*t-g*t*(t+1)/2. After landing allow rest or walking.
    Roof uses flat flight (no in-flight change to local ground).
    """
    points = []
    for x, v, end in _imp_arcs(parent, roof):
        t = min(end, elapsed)
        pos, h = _imp_flight(x, v, t)
        points.append((pos - IMP_SPEED * (elapsed - t), pos, h))
    bounds = min(p[0] for p in points), max(p[1] for p in points)
    return bounds, min(p[2] for p in points), max(p[2] for p in points)


def imp_position(parent, elapsed, roof=False):
    """Return horizontal bounds and peak altitude at the requested time."""
    x, _, high = imp_envelope(parent, elapsed, roof)
    return x, high


# 01:L288,318,325,386. Zombie.cpp:L140-141,6344,7015-7027,
# Zombie.h:L31-32. Four damage per four normal (eight chilled) cs.
IMP_SPEED = walking_speed("imp")[1]
IMP_OX, IMP_WIDTH = get_entity("imp")["hitbox"]["attack"][::2]
EAT_DAMAGE = EAT_TICKS = 4


@dataclass(frozen=True)
class ImpEatWindow:
    """One bounding throw and its first reachable plant, absolute cs."""
    target: PlantTarget
    throw_cs: int
    landing_cs: int
    contact_cs: int
    breach_cs: int
    origin: float
    velocity: float
    motion: tuple

    @property
    def safe_window_cs(self):
        return self.breach_cs - self.throw_cs

    def position_at(self, now):
        """Return (mPosX, altitude), holding still while eating the target."""
        if now < self.throw_cs:
            raise ValueError("Imp has not been thrown")
        t = min(now, self.landing_cs) - self.throw_cs
        x, altitude = _imp_flight(self.origin, self.velocity, t)
        if now < self.landing_cs:
            return x, altitude
        # Resume unobstructed motion after the first breach for late clears.
        walk = sum(rate * (max(0, min(end, now, self.contact_cs) - start)
                           + max(0, min(end, now) - max(start, self.breach_cs)))
                   for start, end, rate in self.motion)
        return x - IMP_SPEED * walk, 0


def _imp_flight(x, v, t):
    # Zombie.cpp:L2137-2195,2252-2268, 01:L328. Gravity acts first.
    return x - 133 - 3*t, max(0, 88 + v*t - .05*t*(t+1)/2)


def _imp_contact(motion, x, target):
    """Integrate the same event intervals as walk_time, rounding at contact."""
    contact = None
    remaining = ceil(target.hp / EAT_DAMAGE) * EAT_TICKS
    for start, end, rate in motion:
        if contact is None:
            # int(x) + ox <= contact_x iff x < contact_x - ox + 1
            # for nonnegative board coordinates. Check the actual truncation
            # on equality to avoid a floating-point boundary off by one.
            threshold = target.contact_x - IMP_OX
            delta = max(0, ceil((x - threshold - 1) / (IMP_SPEED * rate)))
            if int(x - IMP_SPEED * rate * delta) > threshold:
                delta += 1
            if start + delta > end:
                x -= IMP_SPEED * rate * (end-start)
                continue
            contact = start + delta
            start = contact
        if remaining <= (end-start)*rate:
            return contact, start + ceil(remaining/rate)
        remaining -= (end-start)*rate
    raise AssertionError("Motion must end in an unbounded interval")


def imp_eat_windows(board, row, parent, throw_cs, *, winter=False, ice=()):
    """First bites on each bounding arc, sorted by earliest breach.

    parent is the giant's mPosX interval at release. ice contains absolute
    Ice-shroom effect times over the giant's and Imp's lifetimes, on the
    same clock as throw_cs. The Imp inherits the giant's remaining chill
    at release (Zombie.cpp:L2192). Airborne Imps can chill but cannot
    freeze (01:L318, Zombie.cpp:L7986-8042). winter models sustained slow.
    The empty tuple means no edible target on any of the modeled paths.
    """
    targets = tuple(_targets(board, row))
    # Zombie.cpp:L2192: aZombieImp->mChilledCounter = mChilledCounter.
    # Keep pre-throw hits. The inherited counter keeps ticking in flight.
    hits = sorted(ice)
    paths = []
    # 01:L328, Zombie.cpp:L2211. A wide late-wave envelope can include
    # giants already too far left to throw. Use the limiting origin at 400.
    if max(parent) <= THROW_X:
        return ()
    origins = tuple(max(x, THROW_X) for x in parent)
    for x, v, duration in dict.fromkeys(_imp_arcs(origins, board.scene in ROOF)):
        land = throw_cs + duration
        pos, _ = _imp_flight(x, v, duration)
        target = next((p for p in targets if int(pos)+IMP_OX+IMP_WIDTH >= p.left_x), None)
        if target is None:
            continue
        cold = max([0] + [hit + CHILL_CS - land for hit in hits if hit < land])
        ground = tuple(hit-land for hit in hits if hit >= land)
        motion = tuple((land+a, land+b, rate) for a, b, rate in
                       _motion_windows(winter, ground, False, winter, cold=cold))
        contact, breach = _imp_contact(motion, pos, target)
        paths.append(ImpEatWindow(target, throw_cs, land, contact, breach, x, v, motion))
    return tuple(sorted(paths, key=lambda path: path.breach_cs))

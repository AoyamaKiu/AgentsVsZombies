"""Analytical envelopes, in memory pixels and centiseconds.

Lawn files below are local external/PlantsVsZombies-decompilation at
https://github.com/ruslan831/PlantsVsZombies-decompilation/tree/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn
01, 02, 03 refer to the numbered chapters of docs/knowledge.
AvZ2 coordinates and roof timing (already listed in THIRD_PARTY_NOTICES):
https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/src/avz_click.cpp#L46-L53
https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/src/avz_cob_manager.cpp#L30-L49
https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/inc/avz_cob_manager.h#L273-L282
"""
from functools import lru_cache
from math import ceil, inf, isqrt, log, sqrt

from agents_vs_zombies.analyzer.geometry import WINTER

# PVZ wiki 《精确数据》, 03:L121-124.
COB_CD = 3475
# Survival repick: Board.cpp:L1233-1235,5461,5486, GameConstants.h:L41,
# 02:L297,461. First observable countdown after the initial decrement.
ROUND_TRANSITION_CS = 600 - 1
ROOF = ("RE", "ME")
ROOF_FLIGHT = ((515, 359), (499, 362), (515, 364), (499, 367),
               (515, 369), (499, 372), (511, 373), (511, 373))
# Board.cpp:L9727-9735, Zombie.cpp:L8633-8641. HP from M1.
ASH_DAMAGE = 1800
# Plant.cpp:L4354-4371, Projectile.cpp:L613 (radius, row range).
DEFAULT_BLAST = (115, 1)
DOOM_BLAST = (250, 3)


def empty_lane_delay(scene, row):
    """Projectile.cpp:L548-582, 01:L135-140, 03:L121. Land only."""
    return 0 if scene in ROOF or (scene in ("PE", "FE") and row in (3, 4)) else 3


def flight_cs(scene, row, col, tail=None):
    """Nominal occupied land lane. An empty lane can delay impact by 0..3 cs."""
    if scene in ROOF:
        if tail not in range(1, len(ROOF_FLIGHT) + 1):
            raise ValueError("Roof flight requires a valid cob tail column")
        threshold, base = ROOF_FLIGHT[tail - 1]
        return base + max(0, ceil((threshold - int(80 * col + .5)) / 32))
    return 378 if scene in ("PE", "FE") and row in (3, 4) else 373


# Zombie.cpp:L131,271,285,351,394. ox,oy,width,height (01:L386-399).
DEFAULT = (36, 0, 42, 115)
GIANT = (-17, -38, 125, 154)
BOX = {"football": (50, 0, 57, 115), "digger": (50, 0, 28, 115),
       "zomboni": (0, -13, 153, 140), "giga": GIANT, "garg": GIANT}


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


@lru_cache(maxsize=4096)
def _coverage(scene, aim, col, plant, row, name, lo, hi, rise, altitude, altitude_min):
    cx, _ = blast_center(col, plant)
    ox, _, width, _ = BOX.get(name, DEFAULT)

    # Zombie.cpp:L8091-8110 checks off-ground phases first, then excludes
    # grounded rectangles wholly beyond WIDE_BOARD_WIDTH (01:L33-37).
    airborne = rise or altitude or name in ("pole", "dolphin", "digger")
    limit = hi + ox if airborne else 800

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
    lo, hi = left, right
    while lo <= hi:
        end = hi if lo > 400 else min(hi, lo + (400 - lo) % 4)
        states.add(classify(lo, end))
        lo = end + 1
    return states.pop() if len(states) == 1 else "partial"


# Zombie.cpp:L585,2793-2795,2884-2895,2947-2968, Zombie.h:L28.
# 01:L347,541: 300..311 slide + 42..84 point (winter slows animation).
RISE_CS = 150
SUMMON = 300 + 42
BACKUP_OFFSET = 100  # Zombie.cpp:L2827-2830


def backup_rise(t, winter, ice=()):
    """Largest remaining depth among plausible first summons."""
    latest = 311 + (84 if winter else 42)
    earliest = SUMMON
    # Immobilization stops the leader's phase counter (Zombie.cpp:
    # L4234-4237,8349-8372). Already rising followers are immune (L7999).
    for hit in ice:
        if hit < earliest:
            earliest += 299 if winter else 399
        if hit < latest:
            latest += 599
    if t < earliest:
        return None
    return max(0, 200 - 200 * max(0, t - latest) // RISE_CS)


def winter_rows(board):
    # Same static splash opportunity as analyzer.combat._weapons.
    return {row for r, _, p in board.items() if p.plant_awake and p.plant == WINTER
            and r in board.land_rows for row in board.land_rows if abs(r - row) <= 1}


# Zombie.cpp:L91,162-165,312,350,391, docs/knowledge/02 《3.1 出生点横坐标》.
SPECIAL = {"pole": (870, 879), "zomboni": (800, 809),
           "giga": (845, 854), "garg": (845, 854)}
FLAG_SHIFT = 40


def spawn(name, wave):
    shift = FLAG_SHIFT if wave in (10, 20) else 0
    return SPECIAL.get(name, (780 + shift, 819 + shift))


def _zomboni(x, t):
    # Zombie.cpp:L3909-3918, 01:L298-302. Solve x' = .9995*x + .1
    # as a geometric progression until x <= 400, then coast.
    flat = (x - 700) * 4
    if t <= flat:
        return x - .25 * t
    t -= flat
    curve = min(t, ceil(log(.4) / log(.9995)))
    return 200 + 500 * .9995 ** curve - .1 * (t - curve)


# Plant.cpp:L4249-4255, Zombie.cpp:L4508-4524,7461-7478,8349-8372,
# docs/knowledge/01 《速度模型与减速免疫》. Counters run concurrently.
CHILL_CS = 2000 - 1


def _motion_windows(winter, ice, slow, sustained):
    """Unfrozen intervals with their movement or animation speed factor."""
    thaw = cold = 0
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
        duration = (400 if slow else 300) if second else (600 if slow else 400)
        thaw, cold = hit + duration - 1, hit + CHILL_CS


def throw_time(trigger, winter, ice):
    """Earliest release on the giant's clock, including mid-throw ice.

    Zombie.cpp:L2141,2208-2214,6553-6575, 01:L495. Accumulate 105 cs
    of animation at normal speed, half speed when chilled, zero frozen.
    """
    remaining = 105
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
SPEED = {"pole": (.66, .68, 36), "football": (.66, .68, 29),
         "garg": (.23, .37, 48), "giga": (.23, .37, 48)}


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
        turn = (lo - 10) / .68
        return (max(9, lo - .68 * t),
                max(hi - .66 * t, 10 + .12 * max(0, t - turn - 130 - 350)))
    if name == "dolphin":
        # Zombie.cpp:L1764-1789, 01:L289,312,344,536. Free swim,
        # jump-in pause then -70. Pool entry itself cannot freeze.
        def swim(x, v, pause, ride):
            entry = (x - 720) / v
            if t < entry:
                return x - t * v
            return 720 if t < entry + pause else 650 - (t - entry - pause) * ride
        slow = .89 * .47 * 39 / 38
        if not winter and not ice:
            return swim(lo, .91, 282, .91), swim(hi, slow, 282, .89)
        # Allow a full pool freeze per Ice-shroom on the delayed edge
        # (Zombie.cpp:L8361-8364). Fast edge allows immune jump timing.
        return (swim(lo, .91, 282, .91),
                swim(hi, slow / 2, 563 + 299 * len(ice), .89 * .4))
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
        pos = x - 133 - 3 * t
        h = max(0, 88 + v*t - .05*t*(t+1)/2)
        points.append((pos - .37 * (elapsed - t), pos, h))
    bounds = min(p[0] for p in points), max(p[1] for p in points)
    return bounds, min(p[2] for p in points), max(p[2] for p in points)


def imp_position(parent, elapsed, roof=False):
    """Return horizontal bounds and peak altitude at the requested time."""
    x, _, high = imp_envelope(parent, elapsed, roof)
    return x, high

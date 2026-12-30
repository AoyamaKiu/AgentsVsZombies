"""Single-target, worst initial firing phase model. All times in cs.

01 = docs/knowledge/01-entities-and-numbers.md
02 = docs/knowledge/02-spawning-refresh-and-board.md
04 = docs/knowledge/04-endless-tactics-and-defense.md
X denotes mPosX. We use maximum speed parameters directly as px/cs
(the requested pessimistic envelope, not the walking animation mean).
Melons use a steady splash opportunity on all eligible rows, with launch
delay but no projectile flight/target selection or crowd dilution model.
No extra damage window for throwing an imp, head loss or dying animation.
"""

from dataclasses import dataclass

from agents_vs_zombies.data import get_entity, initial_speed_range, mechanic, zombie_hp
from agents_vs_zombies.parser.lineup import Lineup
from .geometry import FUME, GLOOM, MELON, WINTER, front, grid_x


@dataclass(frozen=True)
class Enemy:
    hp: int
    spawn: int
    speed: float
    defense: tuple[int, int]  # left offset, width
    attack: tuple[int, int]


# Ordinary wave, leftmost spawn (02:125-135, PVZ wiki 《出怪机制》).
# HP 01:243,247,258-259. Boxes 01:387,394,399 and Zombie.cpp:L167,L270-274,
# L345-353,L381,L388-395 https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/master/Lawn/Zombie.cpp
# Speed 01:269,281,287,293,298-302,308, PVZ wiki 《僵尸速度》
def _enemy(slug):
    row = get_entity(slug)
    box = row["hitbox"]
    speed = initial_speed_range(slug)[1]
    return Enemy(zombie_hp(slug), row["spawn"]["x"][0], speed,
                 tuple(box["defense"][::2]), tuple(box["attack"][::2]))


ZOMBONI = _enemy("zomboni")
FOOTBALL = _enemy("football")
GIGA = _enemy("giga")
GARG_HP = zombie_hp("garg")
ASH_DAMAGE = mechanic("ash_damage")
_ICE_BUDGET = mechanic("ice_freeze_first")[0]

# docs/knowledge/01-entities-and-numbers.md:L490,L494,L501
# Zombie_gargantuar.reanim.compiled (anim_smash, 71/33 @ 16/8 fps),
# Zombie.cpp:L2034,L2247. Count the full cycle until walking resumes.
SMASH_CS, CHILLED_SMASH_CS = mechanic("giant_smash")

# 01:190-196,208,212,214,421-422,448; 04:210,215,220.
# https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/master/Lawn/Projectile.cpp#L448-L492
# PVZ wiki 《精确数据》
# PVZ wiki 《冰杀小偷定性分析》
@dataclass(frozen=True)
class Weapon:
    damage: int
    period: int
    delays: tuple[int, ...]

    @property
    def dps(self):
        return 100 * self.damage * len(self.delays) / self.period

    def total(self, ticks):
        # Wait a complete maximum period before first trigger. Retain all
        # four hit times instead of awarding a full burst on entering range.
        return self.damage * sum(max(0, (ticks - delay) // self.period) for delay in self.delays)


_fume = get_entity("fume_shroom")
_gloom = get_entity("gloom_shroom")
_melon = get_entity("winter_melon")
SPRAY = Weapon(_fume["dmg"], _fume["interval"], (_fume["lead"],))
BURST = Weapon(_gloom["dmg"], _gloom["interval"], (_gloom["lead"], 102, 130, 158))
SPLASH = Weapon(26, _melon["interval"], (_melon["lead"],))


def _weapons(lineup, row):
    weapons = []
    chilled = False
    for r, c, cell in lineup.items():
        if not cell.plant_awake or abs(r - row) > 1:
            continue
        x = grid_x(c)
        if cell.plant == GLOOM:  # Includes adjacent pool rows.
            weapons.append((BURST, x - 80, x + 160))
        elif cell.plant == FUME and r == row:
            weapons.append((SPRAY, x + 60, x + 400))
        elif cell.plant in (MELON, WINTER) and r in lineup.land_rows:
            weapons.append((SPLASH, -float("inf"), float("inf")))
            chilled |= cell.plant == WINTER
    return weapons, chilled


def _column(x):
    return min(9, max(1, int((x - grid_x(1)) // 80) + 1))


def _walk(enemy, weapons, chilled, contact):
    """Sample before each movement. Never credit a hit on the contact tick.

    Each source has one contiguous firing window on a monotone walk.
    Group identical active sources into a spatial profile for peak stalls.
    """
    # 01:36,371-377,404-411, PVZ wiki 《精确数据》
    # Contact occurs on >=20 overlap. All three attack widths are >=20.
    # An empty row is measured to the lawn edge, with no fictitious plant.
    stop = contact - enemy.attack[0] if contact is not None else grid_x(1)
    x = float(enemy.spawn)
    speed = enemy.speed * (.5 if chilled and enemy != ZOMBONI else 1)
    ticks = [0] * len(weapons)
    profile = []
    elapsed = 0
    while int(x) > stop:
        if enemy == ZOMBONI and x > 400:
            speed = ZOMBONI.speed - max(0, 700 - x) * .0005
        after = x - speed
        if int(after) <= stop:
            break
        elapsed += 1
        left = int(x) + enemy.defense[0]
        right = left + enemy.defense[1]
        active = tuple(i for i, (_, lo, hi) in enumerate(weapons)
                       if left <= 800 and left < hi and right > lo)
        if not profile or profile[-1]["active"] != active:
            dps = sum(weapons[i][0].dps for i in active)
            profile.append(dict(active=active, right_x=x, dps=dps))
        profile[-1]["left_x"] = x
        for i in active:
            ticks[i] += 1
        x = after
        if enemy != GIGA and _damage(weapons, ticks) >= enemy.hp:
            return dict(killed_before_front=True, death_x=round(x, 3),
                        death_col=_column(x), time_cs=elapsed, boundary_x=stop)
    if enemy != GIGA:
        return dict(killed_before_front=False, remaining_hp_at_front=enemy.hp - _damage(weapons, ticks),
                    boundary_x=stop)
    return ticks, profile, stop


def _damage(weapons, ticks):
    return sum(weapon.total(t) for (weapon, _, _), t in zip(weapons, ticks))


def _giants(weapons, chilled, contact):
    ticks, profile, stop = _walk(GIGA, weapons, chilled, contact)
    peak = max(profile, key=lambda zone: zone["dps"])
    peak_x = (peak["left_x"] + peak["right_x"]) / 2 if peak["dps"] else None
    stall = CHILLED_SMASH_CS if chilled else SMASH_CS

    def damage_at(extra):
        # Extend only firing windows covering the chosen stop. Keeping
        # partial bursts across ice and fodder avoids resetting their phase.
        return _damage(weapons, [t + (extra if i in peak["active"] else 0)
                                 for i, t in enumerate(ticks)])

    def needed_time(hp):
        if damage_at(0) >= hp:
            return 0
        if not peak["active"]:
            return None
        lo, hi = 0, 1
        while damage_at(hi) < hp:
            hi *= 2
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            if damage_at(mid) >= hp:
                hi = mid
            else:
                lo = mid
        return hi

    # 01:154, Board.cpp:L9729-L9732, Zombie.cpp:L8633-L8641 (upstream above).
    # 01:18, PVZ wiki 《精确数据》: use requested
    # 400 cs timer budget per ice, not actual first-frame decrement (399).
    # 04:289, PVZ wiki 《无炮研究》 (IO).
    matrix = []
    for ash in range(4):
        hp = GIGA.hp - ASH_DAMAGE * ash
        required = needed_time(hp)
        for ice in range(4):
            freeze = ice * _ICE_BUDGET
            damage = damage_at(freeze)
            extra = None if required is None else max(0, required - freeze)
            matrix.append(dict(ash_count=ash, ice_count=ice,
                               remaining_hp_at_front=max(0, hp - damage),
                               gargantuar_remaining_hp=max(0, GARG_HP - ASH_DAMAGE * ash - damage),
                               stall_cs_needed=extra,
                               fodder_needed=None if extra is None else (extra + stall - 1) // stall))
    minimum = min((m["ash_count"] for m in matrix
                   if m["ice_count"] == 0 and m["fodder_needed"] == 0), default=4)
    return dict(applicable=True, boundary_x=stop, natural_damage=damage_at(0), io_level=4 - minimum,
                stall_cs=stall, stall_basis="reanim_smash_exact",
                peak_dps_x=round(peak_x, 3) if peak_x is not None else None,
                peak_dps_col=_column(peak_x) if peak_x is not None else None,
                peak_dps=peak["dps"], matrix=matrix,
                profile=[dict(left_x=round(z["left_x"], 3), right_x=round(z["right_x"], 3),
                              dps=z["dps"]) for z in profile])


def analyze_combat(lineup: Lineup) -> dict:
    rows = []
    for row in lineup.land_rows:
        weapons, chilled = _weapons(lineup, row)
        edge = front(lineup, row)
        contact = edge["contact_x"]
        giga = _giants(weapons, chilled, contact)
        result = dict(row=row, front_col=edge["front_col"], chilled=chilled, giga=giga,
                      io_level=giga["io_level"])
        for name, enemy in (("football", FOOTBALL), ("zomboni", ZOMBONI)):
            # https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Challenge.cpp#L2522-L2526
            # Roof bans Digger/Dancer. Giga's flag gate is independent of scene.
            if enemy == ZOMBONI and lineup.scene == "NE":
                result[name] = dict(applicable=False, reason="scene_banned")
            else:
                result[name] = dict(applicable=True, front_col=edge["front_col"],
                                    **_walk(enemy, weapons, chilled, contact))
        rows.append(result)
    worst = min(row["io_level"] for row in rows)
    return dict(rows=rows, worst_io_level=worst,
                worst_rows=[r["row"] for r in rows if r["io_level"] == worst])

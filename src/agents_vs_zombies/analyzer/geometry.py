"""Static coverage, not a guarantee of kills or available timing.

01 = docs/knowledge/01-entities-and-numbers.md
04 = docs/knowledge/04-endless-tactics-and-defense.md
SeedType IDs: https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/ConstEnums.h#L1012-L1059
Lawn/*.cpp citations refer to the verified snapshot at
https://github.com/ruslan831/PlantsVsZombies-decompilation/tree/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn
"""

from fractions import Fraction

from agents_vs_zombies.parser.lineup import COB, COLS, Lineup

SUNFLOWER, SUNSHROOM, GRAVEBUSTER = 1, 9, 11
FUME, ICE, SPIKE, TALL, SPLIT, STAR = 10, 14, 21, 23, 28, 29
UMBRELLA, MELON, TWIN, GLOOM, WINTER, ROCK = 37, 39, 41, 42, 44, 46
# docs/knowledge/04 《蹦极僵尸与冰杀定性分析》
BUNGEE_UNITS = 22.5
FREEZE_LOSS_CS = 100
NAMES = {FUME: "fume", GLOOM: "gloom", WINTER: "winter_melon", MELON: "melon",
         UMBRELLA: "umbrella", SPIKE: "spikeweed", ROCK: "spikerock",
         STAR: "starfruit", SPLIT: "split_pea", 5: "snow_pea"}


def grid_x(col: int) -> int:
    # 01:24-31, PVZ wiki 《精确数据》
    return 40 + (col - 1) * 80


def front(lineup: Lineup, r: int) -> dict:
    # 01:404-411, PVZ wiki 《精确数据》.
    # x is the grid origin of the rightmost occupied column. Contact uses
    # the plant's actual right edge minus 20, measured from the cob tail.
    for c in range(COLS, 0, -1):
        cell = lineup.cell(r, c)
        if not lineup.occupied(r, c):
            continue
        anchor = lineup.cob_anchor(r, c)
        x = grid_x(c)
        edge = grid_x(anchor[1]) + 120 if anchor else x + (70 if cell.plant == TALL else 50)
        if cell.pumpkin:
            edge = max(edge, x + 80)
        return dict(row=r, front_col=c, front_x=x, contact_x=edge)
    return dict(row=r, front_col=None, front_x=None, contact_x=None)


def _bungee_target(lineup, r, c, cell):
    # Board.cpp:L2202-L2241,L2265-L2271 covers both cob halves. Coffee
    # (Plant.cpp:L5159-L5162) precedes a main plant, then pumpkin and support.
    # Zombie.cpp:L1031-L1057,L1163-L1177. No live target locks in a lineup.
    if lineup.cob_anchor(r, c):
        return "cob_immune"
    if cell.base == "grave" or (not cell.coffee and cell.plant == GRAVEBUSTER):
        return "ineligible"
    # Plant.cpp:L988-L991 (MakesSun includes sleeping Sun-shrooms).
    if not cell.coffee and cell.plant in (SUNFLOWER, SUNSHROOM, TWIN):
        return "sun"
    return "non_sun"


def _bungee(lineup, r, c, sources, target, has_non_sun):
    # 01:178,421-423; 04:203-245,420-421 (AUD-14/15).
    # docs/knowledge/04 《蹦极僵尸与冰杀定性分析》 (bungee grab windows).
    # docs/knowledge/04 《蹦极僵尸与冰杀定性分析》 for worst-case kill margins.
    # Non-target plants keep firing during the 125 cs grab. A grabbed
    # Gloom + one free Gloom is only 9+12+1=22 units. Never round this up.
    umbrellas, attackers, chill = [], [], []
    units = second = 1  # Ice-shroom itself
    winter_units = winter_late = 0
    glooms = 0
    land_rows = lineup.land_rows
    for sr, sc, seed in sources:
        if seed in (MELON, WINTER) and sr not in land_rows:
            continue
        dr, dc = abs(sr - r), c - sc
        grabbed = not dr and not dc
        if seed == UMBRELLA and max(dr, abs(dc)) <= 1:
            umbrellas.append([sr, sc])
        if (seed == WINTER and dr <= 1) or (seed == 5 and not dr and dc >= 0):
            chill.append([sr, sc])
        # Counts at 699/824 cs and 599/724 cs from 04:208,215,219-220.
        if seed == GLOOM and dr <= 1 and abs(dc) <= 2:
            glooms += 1
            first, late = (9, 8) if grabbed else (12, 10)
        elif seed == FUME and not dr and 0 <= dc <= 4:
            first, late = (4, 3) if grabbed else (5, 4)
        elif seed == ROCK and grabbed:
            first, late = 14, 12
        elif seed in (MELON, WINTER) and not dr and dc > 0:
            # Bungee only, not the walking-target splash model. At long
            # range 335 + 144 and 635 + 144 fit in 824 but not both in 724
            # (04:210,217,235-238). Never assume adjacent-row direct hits.
            first, late = 8, 4
            if seed == WINTER:
                winter_units += first
                winter_late += late
        elif seed == SPLIT and grabbed:
            # 04:221,235 verifies 320 HP in the English original. For a
            # shorter second freeze give no credit beyond the verified case.
            first, late = 16, 0
        else:
            continue
        attackers.append(dict(plant=NAMES[seed], row=sr, col=sc, units=first, late_units=late))
        units += first
        second += late
    if target in ("cob_immune", "ineligible"):
        tier = target
    elif umbrellas:
        tier = "umbrella_protected"
    elif units > BUNGEE_UNITS:
        tier = "ice_killable"
    elif target == "sun" and has_non_sun:
        # Static alternate-target heuristic. Zombie.cpp:L995-L1020,L1040-L1043
        # actually reserves the last unlocked producer (Board.cpp:L2286-L2298).
        tier = "sun_shielded"
    else:
        tier = "blind_spot"
    # AUD-15: separate the shortened window from failure to meet the threshold.
    # Keep both estimates even on immune cells for inspecting coverage.
    critical = lineup.cell(r, c).plant is not None or target == "cob_immune"
    second_ok = second > BUNGEE_UNITS
    return dict(row=r, col=c, tier=tier, critical=critical, umbrellas=umbrellas,
                providers=attackers, ice_units=units, second_ice_units=second,
                six_gloom=glooms >= 6, chill_sources=chill,
                ice_requires_winter_melon=units > BUNGEE_UNITS >= units - winter_units,
                second_ice_requires_winter_melon=second > BUNGEE_UNITS >= second - winter_late,
                second_ice_sufficient=second_ok,
                secondary_freeze_risk=bool(chill) and tier == "ice_killable" and not second_ok)


def _rear(lineup, r, sources):
    # 04:73,114-115,139-147,198,417-418 (AUD-11/12).
    # docs/knowledge/04 《空间防御分区模型》 (rear-zone audit criteria).
    # PVZ wiki 《精确数据》
    roof = lineup.scene in ("RE", "ME")
    drops, cleanup, digger = [], [], []
    for c in range(1, 7 if roof else 5):
        cell = lineup.cell(r, c)
        seed = COB if lineup.cob_anchor(r, c) else cell.plant
        occupied = lineup.occupied(r, c)
        glooms = [[sr, sc] for sr, sc, s in sources
                  if s == GLOOM and max(abs(r - sr), abs(c - sc)) <= 1]
        fumes = [[sr, sc] for sr, sc, s in sources if s == FUME and sr == r and 1 <= c - sc <= 4]
        fire = dict(col=c, glooms=glooms, fumes=fumes, covered=bool(glooms or fumes))
        if c <= 4:
            cleanup.append(fire)
        if c >= 2 and occupied:
            armor = "exposed"
            if cell.pumpkin and seed != COB:
                armor = "ladder_pumpkin" if cell.ladder else "normal_pumpkin"
            drops.append(dict(**fire, plant=seed, armor=armor,
                              c2_gap=bool(glooms) and all(sc == 2 for _, sc in glooms)
                              and armor != "ladder_pumpkin"))
        if c <= 3:
            reverse = [dict(plant=NAMES[s], col=sc) for sr, sc, s in sources if sr == r
                       and ((s in (STAR, SPLIT) and sc > c) or (s in (SPIKE, ROCK) and sc == c))]
            covered = bool(glooms or reverse)
            digger.append(dict(col=c, plant=seed, covered=covered, glooms=glooms, reverse=reverse,
                               exposed=not roof and occupied and not covered,
                               priority=seed in (COB, WINTER, TWIN) or (seed == ICE and not cell.plant_awake)))
    return (dict(row=r, primary_cols=[4, 5] if roof else [3], zone=drops, cleanup=cleanup),
            dict(row=r, applicable=not roof, rear=digger))


def rear_coverage(geometry: dict) -> dict[int, list[str]]:
    """Rows passing the M1 rear audit (04, rear-zone defense)."""
    covered = {}
    for lane in geometry["digger"]:
        if lane["applicable"] and lane["rear"] and not any(c["exposed"] for c in lane["rear"]):
            covered.setdefault(lane["row"], []).append("digger")
    for lane in geometry["imp"]:
        cleanup = {c["col"] for c in lane["cleanup"] if c["covered"]}
        if cleanup >= {1, 2, 3, 4} and all(
                c["armor"] != "exposed" and not c["c2_gap"] for c in lane["zone"]):
            covered.setdefault(lane["row"], []).append("imp")
    return covered


def _grave_audit(lineup: Lineup) -> dict:
    # AUD-19. Challenge.cpp:L2959-L2982,L3017-L3025 and Board.cpp:L419-L438.
    # Only graves and ladders are encoded among the excluded grid items.
    total_graves = sum(cell.base == "grave" for _, _, cell in lineup.items())
    graves = empty = occupied = eligible_empty = eligible_occupied = 0
    for r, c, cell in lineup.items():
        if c < 5:
            continue
        if cell.base == "grave":
            graves += 1
        elif lineup.occupied(r, c):
            occupied += 1
            eligible_occupied += not cell.ladder
        else:
            empty += 1
            eligible_empty += not cell.ladder
    weight = 100_000 * eligible_empty + eligible_occupied
    spawn = total_graves < 12 and weight > 0
    probability = Fraction(eligible_occupied, weight) if spawn else Fraction(0)
    return dict(empty_c5_c9=empty, graves_c5_c9=graves, occupied_c5_c9=occupied,
                eligible_empty=eligible_empty, eligible_occupied=eligible_occupied,
                spawns_at_w20=spawn, overwrite_probability=float(probability),
                overwrite_fraction=str(probability), high_risk=probability == 1)


def analyze_geometry(lineup: Lineup) -> dict:
    sources = [(r, c, cell.plant) for r, c, cell in lineup.items()
               if cell.plant_awake and cell.plant in NAMES]
    inventory = {NAMES[s]: [[r, c] for r, c, seed in sources if seed == s]
                 for s in (WINTER, MELON, GLOOM, FUME)}
    cobs, imp, digger = [], [], []
    land_rows = lineup.land_rows
    targets = {}
    for r, c, cell in lineup.items():
        if cell.plant == COB:
            cobs.append([r, c])
        if lineup.occupied(r, c):
            targets[r, c] = _bungee_target(lineup, r, c, cell)
    has_non_sun = "non_sun" in targets.values()
    bungee = [_bungee(lineup, r, c, sources, target, has_non_sun)
              for (r, c), target in targets.items()]
    for r in land_rows:
        i, d = _rear(lineup, r, sources)
        imp.append(i)
        digger.append(d)
    result = dict(fronts=[front(lineup, r) for r in range(1, lineup.rows + 1)],
                  bungee_rules=dict(sun_shield_model="static_non_sun_target",
                                    kill_units_exclusive=BUNGEE_UNITS, freeze_loss_cs=FREEZE_LOSS_CS),
                  cobs=cobs, inventory=inventory, bungee=bungee, imp=imp, digger=digger)
    if lineup.scene == "NE":
        result["grave_audit"] = _grave_audit(lineup)
    return result

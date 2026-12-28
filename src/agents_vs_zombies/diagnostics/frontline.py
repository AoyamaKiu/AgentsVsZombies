"""Static M1 core defense rectangle vs. live regular zombie abscissae.

SeedType and ZombieType:
https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/ConstEnums.h#L1012-L1059
https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/ConstEnums.h#L1315-L1351
"""

from collections.abc import Iterable

from agents_vs_zombies.analyzer.geometry import TALL, grid_x
from agents_vs_zombies.parser.lineup import COB, Lineup, parse_lineup
from .hp_chunk import Zombie

# Match Layer, Operation and Ash in cpp/harness/telemetry.cpp.
_TEMPORARY = {2, 4, 8, 9, 11, 14, 15, 17, 19, 20, 24, 27, 35}
ADIGGER_ZOMBIE, ABUNGEE_ZOMBIE, AIMP = 17, 20, 24
ABALLOON_ZOMBIE = 16
# https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/ConstEnums.h#L1291-L1293
PHASE_BALLOON_FLYING, PHASE_BALLOON_POPPING, PHASE_BALLOON_WALKING = 73, 74, 75


def regular_approach(z: Zombie) -> bool:
    if z.type in (ADIGGER_ZOMBIE, AIMP, ABUNGEE_ZOMBIE):
        return False
    return not (z.type == ABALLOON_ZOMBIE and z.phase in (PHASE_BALLOON_FLYING, PHASE_BALLOON_POPPING))


def low_altitude_balloons(zombies: Iterable, threshold_x: float = 240.0) -> list[Zombie]:
    """The x threshold is a diagnostic warning distance in pixels."""
    return [z for z in map(Zombie.from_sample, zombies)
            if z.type == ABALLOON_ZOMBIE and z.phase == PHASE_BALLOON_FLYING and z.x < threshold_x]


def fixed_core_edges(lineup: Lineup | str) -> dict[int, int]:
    if isinstance(lineup, str):
        lineup = parse_lineup(lineup)
    edges = {}
    for row, col, cell in lineup.items():
        if cell.plant is None or cell.plant in _TEMPORARY:
            continue
        # GetPlantRect: actual right edge, before contact overlap adjustment.
        # https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Plant.cpp#L5179-L5201
        edge = grid_x(col) + {COB: 140, TALL: 90}.get(cell.plant, 70)
        edges[row] = max(edges.get(row, edge), edge)
    return edges


def frontline_clearance(lineup: Lineup | str | dict[int, int], zombies: Iterable) -> dict[int, float]:
    """Omit rows without either a fixed core or a regular zombie."""
    edges = lineup if isinstance(lineup, dict) else fixed_core_edges(lineup)
    clearance = {}
    for z in map(Zombie.from_sample, zombies):
        if z.row in edges and regular_approach(z):
            gap = z.x - edges[z.row]
            clearance[z.row] = min(clearance.get(z.row, gap), gap)
    return clearance

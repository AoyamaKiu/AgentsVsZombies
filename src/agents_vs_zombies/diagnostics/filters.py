"""Offline display policies. Thresholds are diagnostic choices, not game rules.

ZombieType:
https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/ConstEnums.h#L1315-L1351
"""

from dataclasses import dataclass
from math import isfinite

from agents_vs_zombies.analyzer import analyze_combat, analyze_geometry
from agents_vs_zombies.parser.lineup import Lineup, parse_lineup
from .frontline import ADIGGER_ZOMBIE, AIMP, fixed_core_edges, regular_approach
from .hp_chunk import Zombie, zombie_type_id

_DEFAULT = frozenset({0, 1, 2, 5, 10})
_HIGH_RISK = frozenset({8, 9, 12, 15, 16, 20, 22, 23, 32})


@dataclass(frozen=True, slots=True)
class DiagnosticFilterConfig:
    enabled: bool = True
    density_threshold: int = 15
    use_default_blacklist: bool = True
    extra_blacklist: frozenset[int] = frozenset()
    unblacklist: frozenset[int] = frozenset()
    auto_rear_blacklist: bool = True
    auto_firezone_filter: bool = True
    frontline_safety_px: float = 80.0

    def __post_init__(self):
        for key in ("enabled", "use_default_blacklist", "auto_rear_blacklist", "auto_firezone_filter"):
            if type(getattr(self, key)) is not bool:
                raise ValueError(f"{key} must be a boolean")
        if type(self.density_threshold) is not int or self.density_threshold < 0:
            raise ValueError("density_threshold must be a non-negative integer")
        px = self.frontline_safety_px
        if type(px) not in (int, float) or not isfinite(px) or px < 0:
            raise ValueError("frontline_safety_px must be a finite non-negative number")
        for key in ("extra_blacklist", "unblacklist"):
            items = getattr(self, key)
            if not isinstance(items, (list, tuple, set, frozenset)):
                raise ValueError(f"{key} must be an array of zombie IDs or names")
            object.__setattr__(self, key, frozenset(map(zombie_type_id, items)))

    @classmethod
    def from_dict(cls, data: dict):
        if not isinstance(data, dict):
            raise ValueError("diagnostics must be a JSON object")
        try:
            return cls(**data)
        except TypeError as exc:
            raise ValueError(f"Invalid diagnostics configuration: {exc}") from exc


def _rear_blacklist(lineup: Lineup) -> set[tuple[int, int]]:
    geometry = analyze_geometry(lineup)
    covered = set()
    for lane in geometry["digger"]:
        if lane["applicable"] and lane["rear"] and not any(c["exposed"] for c in lane["rear"]):
            covered.add((lane["row"], ADIGGER_ZOMBIE))
    for lane in geometry["imp"]:
        cleanup = {c["col"] for c in lane["cleanup"] if c["covered"]}
        # M1 rear audit: docs/knowledge/04 《空间防御分区模型》
        if cleanup >= {1, 2, 3, 4} and all(
                c["armor"] != "exposed" and not c["c2_gap"] for c in lane["zone"]):
            covered.add((lane["row"], AIMP))
    return covered


# Same pessimistic px/cs envelope as M1. Use the fastest possible state
# (e.g. newspaper lost). Skip unsupported movement rather than extrapolate.
# PVZ wiki 《僵尸速度》 per-zombie speed sections; see docs/knowledge/01
# 《速度模型与减速免疫》 for the integrated speed table.
_SPEED = {0: .37, 1: .45, 2: .37, 3: .68, 4: .37, 5: .91, 6: .37, 7: .68, 8: .50,
          9: .45, 10: .37, 11: .68, 12: .25, 13: .60, 14: .91, 15: .68, 16: .37,
          18: .45, 19: .80, 21: .81, 22: .37, 23: .37, 32: .37}


def _damage(lane: dict, z: Zombie, *, require_active: bool) -> float:
    speed = _SPEED.get(z.type)
    if speed is None or not regular_approach(z):
        return 0
    # Zomboni and sledding are chill-immune. Avoid crediting slow even after dismount.
    # https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Zombie.cpp#L4005-L4025
    if lane["chilled"] and z.type not in (12, 13):
        speed *= .5
    giga = lane["giga"]
    active = False
    damage = 0.0
    for zone in giga["profile"]:
        if zone["dps"] <= 0:
            continue
        left = max(zone["left_x"], giga["boundary_x"])
        right = zone["right_x"]
        active |= left <= z.x <= right
        distance = max(0, min(z.x, right) - left)
        damage += distance / speed / 100 * zone["dps"]
    return damage if active or not require_active else 0


class DiagnosticContext:
    """Compute lineup-dependent inputs only once per session."""

    def __init__(self, lineup: Lineup | str | None, config: DiagnosticFilterConfig):
        self.config = config
        board = parse_lineup(lineup) if isinstance(lineup, str) else lineup
        self.edges = fixed_core_edges(board) if board is not None else {}
        self.rear = set()
        self.lanes = {}
        if board is not None:
            if config.enabled and config.auto_rear_blacklist:
                self.rear = _rear_blacklist(board)
            # Head merging uses the same profile even when exclusion is off.
            self.lanes = {r["row"]: r for r in analyze_combat(board)["rows"]}

    def protected(self, z: Zombie) -> bool:
        edge = self.edges.get(z.row)
        # Eating bit: cpp/harness/telemetry.cpp, enum Status.
        return bool(z.flags & 4) or (edge is not None and regular_approach(z)
                                    and z.x - edge <= self.config.frontline_safety_px)

    def has_output(self, first: Zombie, hp_max: int, max_eff_hp: int) -> bool:
        """Can natural damage finish a low-HP head? See workspaces/README.md."""
        lane = self.lanes.get(first.row)
        # Diagnostic limits only. Compare the 35% cap exactly, including ties.
        if not lane or hp_max <= 0 or 100 * hp_max > 35 * max_eff_hp:
            return False
        remaining_dmg = _damage(lane, first, require_active=False)
        io_level = lane["io_level"]
        # A short walk can understate the final hits. Only grant the IO
        # allowance to ground approaches for which we model movement.
        if io_level >= 1 and first.type in _SPEED and regular_approach(first):
            return hp_max <= max(remaining_dmg, 200 * io_level)
        return hp_max <= remaining_dmg

    def exclusion(self, z: Zombie, raw_count: int) -> str | None:
        cfg = self.config
        if not cfg.enabled or z.type in cfg.unblacklist or self.protected(z):
            return None
        if z.type in cfg.extra_blacklist:
            return "extra_blacklist"
        if cfg.use_default_blacklist and raw_count >= cfg.density_threshold and z.type in _DEFAULT:
            return "default_blacklist"
        if (z.row, z.type) in self.rear:
            return "rear_auto_blacklist"
        lane = self.lanes.get(z.row)
        if cfg.auto_firezone_filter and lane and z.type not in _HIGH_RISK:
            damage = _damage(lane, z, require_active=True)
            if damage > 0 and damage >= z.eff_hp:
                return "firezone_fodder"
        return None

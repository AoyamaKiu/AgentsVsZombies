"""Effect-time plan IR. All wave, row and column indices are one-based.

20 waves: docs/knowledge/02 《1. 基础约定与术语》. Scene restrictions:
https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Challenge.cpp#L2522-L2526
Coordinate bounds and cob footprints come from parser.lineup (RFC 1437).
"""
from dataclasses import dataclass
import json
import math
import re

from agents_vs_zombies.analyzer.geometry import ICE
from agents_vs_zombies.parser.lineup import Lineup, parse_lineup

SHOTS = {"cob", "ending_cleanup"}
ASH = {"cherry", "doom", "jalapeno"}
FODDER = {"puff", "sun_shroom", "lily", "pot", "squash", "tall_nut"}
KINDS = SHOTS | ASH | {"ice", "coral_clear", "fodder", "shovel"}
ENEMIES = ("pole", "zomboni", "dancing", "dolphin", "football", "garg", "giga", "digger")


@dataclass(frozen=True, slots=True)
class PlanOp:
    op: str
    t: int
    row: int | None = None
    col: float | None = None
    card: str | None = None
    targets: tuple[str, ...] = ()
    passive: bool = True
    stored: bool = False

    @property
    def shot(self):
        return self.op in SHOTS or (self.op == "coral_clear" and self.card == "cob")


@dataclass(frozen=True, slots=True)
class WaveSpec:
    wave: int
    wavelength: int
    ops: tuple[PlanOp, ...]
    zombies: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class WavePlan:
    lineup: Lineup
    waves: tuple[WaveSpec, ...]
    slots: dict[str, int]
    game_speed: float
    sun: int | None
    repeat: bool

    @classmethod
    def from_json(cls, raw: str, lineup: str | None = None):
        def unique(pairs):
            obj = dict(pairs)
            if len(obj) != len(pairs):
                raise ValueError("Duplicate JSON key")
            return obj
        return cls.from_dict(json.loads(raw, object_pairs_hook=unique), lineup)

    @classmethod
    def from_dict(cls, data: dict, lineup: str | None = None):
        _keys(data, "lineup scene wavelength waves zombies slots game_speed sun repeat")
        board = parse_lineup(data.get("lineup") if lineup is None else lineup)
        if data.get("scene", board.scene) != board.scene:
            raise ValueError("Lineup scene mismatch")
        speed = data.get("game_speed", 1)
        if type(speed) not in (int, float) or not math.isfinite(speed) or speed <= 0:
            raise ValueError("Invalid game_speed")
        sun = data.get("sun")
        if sun is not None:
            _integer(sun, "sun", 0)
        slots = data.get("slots", {})
        _keys(slots, " ".join(sorted(FODDER | ASH | {"ice", "coffee"})))
        for card, count in slots.items():
            _integer(count, card, 1)
        defaults = [z for z in ENEMIES if _allowed(z, board)]
        enemies = _enemies(data.get("zombies", defaults), board)
        specs = {}
        for group in _array(data.get("waves"), "waves"):
            _keys(group, "waves wavelength ops cycle zombies")
            if ("ops" in group) == ("cycle" in group):
                raise ValueError("Supply either ops or cycle")
            pattern = _array(group.get("cycle", [{}]), "cycle")
            numbers = _numbers(group.get("waves"))
            if not pattern:
                raise ValueError("Empty cycle")
            used = set()
            for i, n in enumerate(numbers):
                if not i or numbers[i-1] != n-1:
                    first = i
                if n in specs:
                    raise ValueError(f"Duplicate wave {n}")
                index = (i-first) % len(pattern)
                used.add(index)
                step = pattern[index]
                _keys(step, "ops wavelength zombies")
                spec = {**group, **step}
                length = _integer(spec.get("wavelength", data.get("wavelength")), "wavelength", 1)
                ops = [op for item in _array(spec.get("ops"), "ops")
                       for op in _expand(item, board, length)]
                roster = _enemies(spec["zombies"], board) if "zombies" in spec else enemies
                specs[n] = WaveSpec(n, length, tuple(sorted(ops, key=lambda x: x.t)), roster)
            if len(used) != len(pattern):
                raise ValueError("Unused cycle steps")
        if not specs or len(specs) != max(specs) - min(specs) + 1:
            raise ValueError("Expected a non-empty contiguous wave range")
        repeat = data.get("repeat", len(specs) == 20)
        if type(repeat) is not bool or (len(specs) == 20 and not repeat):
            raise ValueError("Full rounds require wrap-around checks")
        return cls(board, tuple(specs[n] for n in sorted(specs)), slots.copy(), speed, sun, repeat)


def _keys(obj, names):
    if not isinstance(obj, dict) or set(obj).difference(names.split()):
        raise ValueError(f"Expected object with fields from [{names}], got {obj!r}")


def _array(value, name):
    if not isinstance(value, list):
        raise ValueError(f"Expected array for {name}")
    return value


def _integer(value, name, minimum):
    if type(value) is not int or value < minimum:
        raise ValueError(f"Expected integer {name} >= {minimum}")
    return value


def _numbers(value):
    numbers = []
    for part in str(value).split(","):
        if not re.fullmatch(r"[0-9]+(-[0-9]+)?", part):
            raise ValueError("Expected waves like 1-8,11-18")
        ends = list(map(int, part.split("-")))
        if not 1 <= ends[0] <= ends[-1] <= 20:
            raise ValueError("Wave outside 1..20 or reversed")
        numbers.extend(range(ends[0], ends[-1] + 1))
    return numbers


def _allowed(z, board):
    # docs/knowledge/02 §3 L163-167,259, Challenge.cpp:L2522-2526
    return not ((z == "dolphin" and not board.water_rows)
                or (z in ("digger", "dancing") and board.scene in ("RE", "ME"))
                or (z == "zomboni" and board.scene == "NE"))


def _enemies(value, board):
    items = _array(value, "zombies")
    if any(z not in ENEMIES or not _allowed(z, board) for z in items) or len(set(items)) != len(items):
        raise ValueError("Unknown, duplicate or scene-incompatible zombie")
    return tuple(items)


def _expand(item, board, length):
    _keys(item, "op t row rows col card targets passive stored")
    kind = item.get("op")
    if not isinstance(kind, str) or kind not in KINDS:
        raise ValueError(f"Unknown operation {kind!r}")
    t = _integer(item.get("t"), "t", 0)
    if t > length:
        raise ValueError("Effect time exceeds wavelength")
    card = item.get("card", {"coral_clear": "ice", "fodder": "puff", "shovel": "puff"}.get(kind, kind))
    allowed = {"fodder": FODDER, "shovel": FODDER, "coral_clear": {"ice", "cob"}}
    if not isinstance(card, str) or card not in allowed.get(kind, {kind}):
        raise ValueError("Incompatible card")
    if kind == "coral_clear" and not board.water_rows:
        raise ValueError("Coral requires a pool")
    passive, stored = item.get("passive", True), item.get("stored", False)
    if (type(passive) is not bool or type(stored) is not bool
            or ("passive" in item and kind != "fodder")
            or ("stored" in item and card != "ice")):
        raise ValueError("Invalid passive/stored option")
    if stored and board.scene not in ("DE", "PE", "RE"):
        raise ValueError("Stored ice requires daytime coffee")
    targets = _array(item.get("targets", []), "targets")
    if ("targets" in item and kind != "ending_cleanup") or any(
            z not in (*ENEMIES, "ADIGGER_ZOMBIE", "imp", "backup") for z in targets):
        raise ValueError("Invalid cleanup targets")
    rows = _array(item.get("rows", [item.get("row")]), "rows")
    if not rows or ("row" in item and "rows" in item):
        raise ValueError("Specify row or nonempty rows")
    col = item.get("col")
    shot = card == "cob" or kind == "ending_cleanup"
    for r in rows:
        if not (card == "ice" and r is None and col is None):
            if (type(r) is not int or not 1 <= r <= board.rows or type(col) not in (int, float)
                    or not 1 <= col <= board.cols or (not shot and type(col) is not int)):
                raise ValueError(f"Invalid coordinate {r},{col}")
            if kind == "coral_clear" and shot and r not in board.water_rows:
                raise ValueError("Coral shot must target water")
            if not shot:
                cell = board.cell(r, col)
                if (board.cob_anchor(r, col) or cell.base == "grave" or
                        (cell.plant is not None and kind != "shovel" and
                         not (stored and cell.plant == ICE and not cell.plant_awake))):
                    raise ValueError(f"Blocked planting cell {r},{col}")
                if card == "lily" and r not in board.water_rows:
                    raise ValueError("Lily requires water")
                if card == "pot" and r in board.water_rows:
                    raise ValueError("Pot requires land")
        yield PlanOp(kind, t, r, col, card, tuple(targets), passive, stored)

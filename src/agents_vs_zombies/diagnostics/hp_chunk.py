"""Batch A live snapshots (cpp/README.md). Thresholds are ADR-0005
diagnostic heuristics. The legacy format cannot separate shield from helm.
https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Zombie.h#L131-L140
ZombieType order:
https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/ConstEnums.h#L1315-L1351
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from .filters import DiagnosticContext


_NAMES = (
    "普通僵尸", "旗帜", "路障", "撑杆", "铁桶", "读报", "铁门", "橄榄球", "舞王", "伴舞",
    "鸭子救生圈", "潜水", "冰车", "雪橇", "海豚", "小丑", "气球", "矿工", "跳跳", "雪人",
    "蹦极", "扶梯", "投篮", "白眼巨人", "小鬼", "僵王", "豌豆头", "坚果头", "辣椒头",
    "机枪头", "窝瓜头", "高坚果头", "红眼巨人",
)
# cpp/harness/telemetry.cpp, enum Status
_FLAGS = ("减速", "冻结", "啃食", "升起", "投掷", "碾压", "魅惑")
_MAX_GAP = 120


def zombie_name(kind: int) -> str:
    return _NAMES[kind] if 0 <= kind < len(_NAMES) else f"僵尸#{kind}"


def zombie_type_id(value: int | str) -> int:
    if type(value) is int and 0 <= value < len(_NAMES):
        return value
    if isinstance(value, str):
        name = value.strip().removesuffix("僵尸")
        for i, label in enumerate(_NAMES):
            if name == label.removesuffix("僵尸") or name == label.removesuffix("巨人"):
                return i
    raise ValueError(f"Unknown zombie type {value!r}")


class Zombie(NamedTuple):
    id: int
    row: int
    type: int
    hp: int
    max_hp: int
    x: float
    from_wave: int
    phase: int
    flags: int
    one_hp: int
    one_max_hp: int = 0
    two_hp: int = 0
    two_max_hp: int = 0

    @classmethod
    def from_sample(cls, sample) -> Zombie:
        if isinstance(sample, cls):
            return sample
        if len(sample) not in (10, 13):
            raise ValueError(f"Expected 10 or 13 zombie fields, got {len(sample)}")
        return cls(*sample)

    @property
    def eff_hp(self) -> int:
        return self.hp + self.one_hp

    @property
    def eff_max_hp(self) -> int:
        if self.one_max_hp > 0:
            return self.max_hp + self.one_max_hp
        return max(self.max_hp, self.eff_hp)

    @property
    def total_hp(self) -> int:
        return self.eff_hp + self.two_hp


@dataclass(frozen=True, slots=True)
class HpChunk:
    row: int
    zombie_type: int
    zombie_name: str
    from_wave: int
    count: int
    hp_mean: float
    hp_min: int
    hp_max: int
    x_left: float
    x_mean: float
    x_right: float
    flags_summary: dict[str, int]
    zombie_ids: tuple[int, ...]
    shield_mean: float = 0
    shield_min: int = 0
    shield_max: int = 0
    dying_head: bool = False


def chunk_order(c: HpChunk) -> tuple:
    return c.row, c.x_left, -c.hp_mean, c.zombie_type, c.from_wave


def _chunk(group: list[Zombie], *, dying_head: bool = False) -> HpChunk:
    first = group[0]
    hp = [z.eff_hp for z in group]
    shields = [z.two_hp for z in group]
    xs = [z.x for z in group]
    flags = {label: n for i, label in enumerate(_FLAGS)
             if (n := sum(bool(z.flags & (1 << i)) for z in group))}
    count = len(group)
    return HpChunk(first.row, first.type, zombie_name(first.type), first.from_wave,
                   count, sum(hp) / count, min(hp), max(hp), min(xs), sum(xs) / count,
                   max(xs), flags, tuple(z.id for z in group),
                   sum(shields) / count, min(shields), max(shields), dying_head)


def _split(group, gap):
    start = 0
    for i, (a, b) in enumerate(zip(group, group[1:]), 1):
        if gap(a, b):
            yield group[start:i]
            start = i
    yield group[start:]


def hp_tolerance(max_hp: int) -> float:
    """ADR-0005 effective HP tier threshold for live and projected groups."""
    return max(200, 0.15 * max_hp)


def _hp_gap(a: Zombie, b: Zombie) -> bool:
    return b.eff_hp - a.eff_hp > hp_tolerance(max(a.eff_max_hp, b.eff_max_hp))


def _cohort(group: list[Zombie], context: DiagnosticContext | None):
    group.sort(key=lambda z: (z.x, z.id))
    blocks = []
    for band in _split(group, lambda a, b: b.x - a.x > _MAX_GAP):
        band.sort(key=lambda z: (z.eff_hp, z.x, z.id))
        blocks.extend(_split(band, _hp_gap))

    # Only the leading fragment can join a main force (at least four).
    # Retain the actual members so all aggregates can be recomputed.
    blocks.sort(key=lambda block: min(z.x for z in block))
    mark = context is not None and _handle_head(blocks, context)
    for i, block in enumerate(blocks):
        yield _chunk(block, dying_head=mark and i == 0)


def _handle_head(blocks: list[list[Zombie]], context: DiagnosticContext) -> bool:
    """Merge a leading fragment in place. Return whether to mark it instead."""
    head = blocks[0]
    if len(head) >= 4:
        return False
    first = min(head, key=lambda z: z.x)
    hp_max = max(z.eff_hp for z in head)
    max_eff_hp = max(z.eff_max_hp for z in head)
    if not context.has_output(first, hp_max, max_eff_hp):
        return False
    if any(context.protected(z) for z in head):
        return True
    for main in blocks[1:]:
        if len(main) >= 4 and min(z.x for z in main) > first.x:
            # Never absorb a higher-HP head or skip past a weaker main force.
            if hp_max <= min(z.eff_hp for z in main):
                main.extend(head)
                blocks.pop(0)
            break
    return False


def cluster_hp_chunks(zombies: Iterable, *, context: DiagnosticContext | None = None) -> list[HpChunk]:
    """Partition each cohort by space before splitting by effective HP."""
    groups = defaultdict(list)
    for z in map(Zombie.from_sample, zombies):
        groups[z.row, z.type, z.from_wave].append(z)
    chunks = [c for group in groups.values() for c in _cohort(group, context)]
    assert Counter(i for c in chunks for i in c.zombie_ids) == Counter(
        z.id for group in groups.values() for z in group)
    return sorted(chunks, key=chunk_order)


def main_chunk(chunks: Iterable[HpChunk], c: HpChunk) -> HpChunk | None:
    """Find the largest nearby lower-HP block that explains an outlier."""
    if c.dying_head:
        return None
    peers = (m for m in chunks if not m.dying_head
             and (m.row, m.zombie_type, m.from_wave) == (c.row, c.zombie_type, c.from_wave)
             and m.count > c.count and m.hp_max < c.hp_min
             and m.x_left <= c.x_right + _MAX_GAP and c.x_left <= m.x_right + _MAX_GAP)
    return max(peers, key=lambda m: m.count, default=None)


def find_outliers(chunks: Iterable[HpChunk]) -> list[HpChunk]:
    """Smaller high-HP blocks near a larger low-HP block of the same cohort."""
    groups = defaultdict(list)
    for c in chunks:
        groups[c.row, c.zombie_type, c.from_wave].append(c)
    return [c for group in groups.values() for c in group if main_chunk(group, c)]

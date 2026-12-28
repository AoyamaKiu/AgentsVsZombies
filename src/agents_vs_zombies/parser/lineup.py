"""Python codec for PvZ Toolkit RFC 1437 v1.0.4 §§1–7 (16-bit GRID only).

Distributed under GPL-3.0-only (matching PvZ Toolkit). Format and legacy
scene/layer IDs, sleep mask and SeedType numbering reference:
https://github.com/lmintlcx/pvztoolkit/blob/master/docs/rfc1437.txt
https://github.com/lmintlcx/pvztoolkit/blob/master/src/lineup.cpp#L138-L225
https://github.com/lmintlcx/pvztoolkit/blob/master/inc/lineup.h
https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/master/ConstEnums.h
Coordinates are one-based. Legacy animation state and unused columns are
normalized. One optional trailing token (PA0) preserves a cleared RFC awake
bit where the legacy reader would force it on. This local annotation uses
the legacy grammar's ignored alphanumeric suffix, not an RFC field.
"""

from __future__ import annotations

import base64
from dataclasses import asdict, dataclass, replace
import re
import struct
import zlib

SCENES = ("DE", "NE", "PE", "FE", "RE", "ME")
LEGACY = ("PE", "FE", "DE", "NE", "RE", "ME")
BASES = ("none", "lily_pad", "flower_pot", "grave")
BASE_IDS = {16: "lily_pad", 33: "flower_pot", 50: "grave"}
LAYERS = {30: "pumpkin", 35: "coffee", 48: "ladder"}
SLEEPERS = {8, 9, 10, 12, 13, 14, 15, 24, 31, 42}
COB = 47
COLS = 9


def _can_sleep(scene: str, seed: int) -> bool:
    return scene in ("DE", "PE", "RE") and seed in SLEEPERS


@dataclass(frozen=True, slots=True)
class Cell:
    plant: int | None = None
    plant_im: bool = False
    plant_awake: bool = False
    base: str = "none"
    base_im: bool = False
    pumpkin: bool = False
    pumpkin_im: bool = False
    coffee: bool = False
    coffee_im: bool = False
    ladder: bool = False

    def __post_init__(self):
        if self.plant is not None and (
            self.plant not in range(48) or self.plant in BASE_IDS or self.plant in LAYERS
        ):
            raise ValueError("Invalid main plant")
        if self.base not in BASES or (self.base_im and self.base not in BASES[1:3]):
            raise ValueError("Invalid base")
        if (self.plant is None and (self.plant_im or self.plant_awake)
                or self.pumpkin_im and not self.pumpkin
                or self.coffee_im and not self.coffee):
            raise ValueError("Layer flag without plant")

    @property
    def occupied(self) -> bool:
        return (self.plant is not None or self.pumpkin or self.coffee
                or self.base in BASES[1:3])


@dataclass(frozen=True, slots=True)
class Lineup:
    scene: str
    cells: tuple[tuple[Cell, ...], ...]
    rake_row: int = 0
    cols = COLS

    def __post_init__(self):
        if self.scene not in SCENES or len(self.cells) != self.rows:
            raise ValueError("Invalid scene or row count")
        if self.rake_row and self.rake_row not in self.land_rows:
            raise ValueError("Rake must be on land")
        for row in self.cells:
            if len(row) != COLS:
                raise ValueError("Invalid column count")
            for i, cell in enumerate(row):
                if cell.plant == COB and (i == COLS - 1 or row[i + 1].plant is not None):
                    raise ValueError("Cob Cannon needs two adjacent cells")

    @property
    def water_rows(self):
        return (3, 4) if self.scene in ("PE", "FE") else ()

    @property
    def rows(self):
        return 6 if self.water_rows else 5

    @property
    def land_rows(self):
        return tuple(r for r in range(1, self.rows + 1) if r not in self.water_rows)

    def cell(self, r: int, c: int) -> Cell:
        if not (1 <= r <= self.rows and 1 <= c <= COLS):
            raise ValueError(f"Outside board: {r},{c}")
        return self.cells[r - 1][c - 1]

    def items(self):
        for r, row in enumerate(self.cells, 1):
            for c, cell in enumerate(row, 1):
                yield r, c, cell

    def cob_anchor(self, r: int, c: int) -> tuple[int, int] | None:
        if self.cell(r, c).plant == COB:
            return r, c
        if c > 1 and self.cell(r, c - 1).plant == COB:
            return r, c - 1
        return None

    def occupied(self, r: int, c: int) -> bool:
        return self.cell(r, c).occupied or self.cob_anchor(r, c) is not None

    def to_dict(self) -> dict:
        return dict(scene=self.scene, rows=self.rows, cols=COLS, rake_row=self.rake_row,
                    water_rows=list(self.water_rows),
                    cells=[[asdict(cell) for cell in row] for row in self.cells],
                    cobs=[[r, c] for r, c, cell in self.items() if cell.plant == COB])


def _word(cell: Cell) -> int:
    p = 0 if cell.plant is None else cell.plant + 1
    return (p << 10 | cell.plant_im << 9 | cell.plant_awake << 8
            | BASES.index(cell.base) << 6 | cell.base_im << 5
            | cell.pumpkin << 4 | cell.pumpkin_im << 3
            | cell.coffee << 2 | cell.coffee_im << 1 | cell.ladder)


def _unpack(word: int) -> Cell:
    plant = word >> 10
    return Cell(plant - 1 if plant else None, bool(word & 512), bool(word & 256),
                BASES[word >> 6 & 3], bool(word & 32), bool(word & 16),
                bool(word & 8), bool(word & 4), bool(word & 2), bool(word & 1))


def _xor(data: bytes) -> bytes:
    return bytes(x ^ 0x54 for x in data)


def _decode_code(raw: str) -> Lineup:
    if len(raw) > 164 or not re.fullmatch(r"(?:[a-zA-Z0-9+/]+|[a-zA-Z0-9_-]+)={0,2}", raw):
        raise ValueError("Invalid lineup alphabet or length")
    padded = raw if "=" in raw else raw + "=" * (-len(raw) % 4)
    data = base64.b64decode(padded, altchars=b"-_", validate=True)
    if base64.urlsafe_b64encode(data).decode() != padded.replace("+", "-").replace("/", "_"):
        raise ValueError("Invalid Base64 padding")
    stream = _xor(data)
    scene_id = stream[-1] & 15
    if scene_id >= len(SCENES):
        raise ValueError("Unknown scene")
    scene = SCENES[scene_id]
    rows = 6 if scene in ("PE", "FE") else 5
    size = rows * COLS * 2
    decoder = zlib.decompressobj()
    try:
        payload = decoder.decompress(stream[:-1], size + 1)
    except zlib.error as exc:
        raise ValueError("Invalid zlib stream") from exc
    if len(payload) != size or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise ValueError("Expected exactly one stream of 16-bit cells")
    cells = tuple(tuple(map(_unpack, row)) for row in struct.iter_unpack("<9H", payload))
    return Lineup(scene, cells, stream[-1] >> 4)


def encode_lineup_code(lineup: Lineup) -> str:
    words = [_word(cell) for _, _, cell in lineup.items()]
    payload = struct.pack(f"<{lineup.rows * COLS}H", *words)
    rs = lineup.rake_row << 4 | SCENES.index(lineup.scene)
    code = base64.b64encode(_xor(zlib.compress(payload, 9) + bytes([rs]))).decode()
    if _decode_code(code) != lineup:
        raise ValueError("Compact encoding lost layers")
    return code


def _decode_string(raw: str) -> Lineup:
    head, *entries = raw.split(",")
    if not re.fullmatch("[0-5]", head.strip()):
        raise ValueError("Invalid legacy scene")
    scene = LEGACY[int(head)]
    rows = 6 if scene in ("PE", "FE") else 5
    cells = [[Cell()] * COLS for _ in range(rows)]
    rake = 0
    for entry in entries:
        fields = entry.split()
        if not re.fullmatch(r"[a-fA-F0-9]{1,2} [1-6] [1-9] [0-2] [0-4](?: [01](?: [a-zA-Z0-9]+)*)?",
                            " ".join(fields)):
            raise ValueError(f"Invalid legacy entry: {entry}")
        seed = int(fields[0], 16)
        r, c, state = map(int, fields[1:4])
        im = len(fields) > 5 and fields[5] == "1"
        if r > rows or seed > 50:
            raise ValueError("Invalid row or seed")
        old = cells[r - 1][c - 1]
        if seed == 49:
            if rake:
                raise ValueError("Duplicate rake")
            rake = r
            continue
        if seed in BASE_IDS:
            layer = "base"
            changes = dict(base=BASE_IDS[seed], base_im=im)
        elif seed in LAYERS:
            layer = LAYERS[seed]
            changes = {layer: True}
            if layer != "ladder":
                changes[layer + "_im"] = im
        else:
            layer = "plant"
            awake = state != 0 or not _can_sleep(scene, seed)
            if not state and fields[6:] == ["PA0"]:
                awake = False
            changes = dict(plant=seed, plant_im=im, plant_awake=awake)
        if getattr(old, layer) != getattr(Cell(), layer):
            raise ValueError(f"Duplicate {layer} at {r},{c}")
        cells[r - 1][c - 1] = replace(old, **changes)
    return Lineup(scene, tuple(map(tuple, cells)), rake)


def encode_lineup_string(lineup: Lineup) -> str:
    entries = [str(LEGACY.index(lineup.scene))]
    if lineup.rake_row:
        entries.append(f"31 {lineup.rake_row} 1 0 0 0")
    for r, c, cell in lineup.items():
        for seed, base in BASE_IDS.items():
            if cell.base == base:
                entries.append(f"{seed:x} {r} {c} 0 0 {int(cell.base_im)}")
        if cell.plant is not None:
            suffix = " PA0" if not cell.plant_awake and not _can_sleep(lineup.scene, cell.plant) else ""
            entries.append(f"{cell.plant:x} {r} {c} {int(cell.plant_awake)} 0 {int(cell.plant_im)}{suffix}")
        for seed, layer in LAYERS.items():
            if getattr(cell, layer):
                im = getattr(cell, layer + "_im", False)
                entries.append(f"{seed:x} {r} {c} 0 0 {int(im)}")
    result = ",".join(entries)
    if _decode_string(result) != lineup:
        raise ValueError("Legacy encoding lost layers")
    return result


def parse_lineup(raw: str) -> Lineup:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("Empty lineup")
    raw = raw.strip()
    if len(raw) == 1 or "," in raw or any(c.isspace() for c in raw):
        return _decode_string(raw)
    return _decode_code(raw)


def render_lineup_grid(lineup: Lineup) -> str:
    lines = [f"{lineup.scene} {lineup.rows}x9  rake={lineup.rake_row}",
             "| r | " + " | ".join(map(str, range(1, 10))) + " |", "|---" * 10 + "|"]
    for r, row in enumerate(lineup.cells, 1):
        labels = []
        for c, cell in enumerate(row, 1):
            label = ("", "L", "P", "G")[BASES.index(cell.base)] + "*" * cell.base_im
            if cell.plant is not None:
                label += ("Cob" if cell.plant == COB else f"{cell.plant:02X}")
                label += "*" * cell.plant_im + "z" * (not cell.plant_awake)
            elif lineup.cob_anchor(r, c):
                label += ">>"
            label += "K" * cell.pumpkin + "*" * cell.pumpkin_im
            label += "C" * cell.coffee + "*" * cell.coffee_im + "#" * cell.ladder
            labels.append(label or ".")
        lines.append(f"| {r} | " + " | ".join(labels) + " |")
    lines.append("Hex seed IDs. L lily, P pot, G grave, K pumpkin, C coffee, # ladder, * imitater, z asleep.")
    return "\n".join(lines)

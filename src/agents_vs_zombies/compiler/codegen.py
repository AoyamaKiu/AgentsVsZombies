"""Lower effect-time operations to standalone native AvZ2 C++20 callbacks.

AvZ2 card names, imitater and selection constraints, and roof compensation:
https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/inc/avz_types.h#L266-L360
https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/src/avz_card.cpp#L147-L223
https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/src/avz_cob_manager.cpp#L268-L294
See also docs/knowledge/01-entities-and-numbers.md and scripts/pe24_pure.cpp.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import cycle, groupby
from textwrap import indent

from agents_vs_zombies.analyzer.geometry import ICE
from agents_vs_zombies.parser.lineup import COB, encode_lineup_code
from .checker import DAY, card_lead, check_plan
from .ir import PlanOp, WavePlan, WaveSpec
from .physics import DEFAULT_BLAST, ROOF, flight_cs
from .report import PlanReport

# RoofFire defers launch internally by this value minus the physical flight.
ROOF_REQUEST_LEAD = 387
CARDS = {
    "ice": "AICE_SHROOM", "coffee": "ACOFFEE_BEAN", "doom": "ADOOM_SHROOM",
    "cherry": "ACHERRY_BOMB", "jalapeno": "AJALAPENO", "lily": "ALILY_PAD",
    "pot": "AFLOWER_POT", "puff": "APUFF_SHROOM", "sun_shroom": "ASUN_SHROOM",
    "squash": "ASQUASH", "tall_nut": "ATALL_NUT",
}


class PlanBlockedError(ValueError):
    """A check-plan P0 prevented code generation."""


def _imitater(name):
    return "AM_" + name[1:]


def _selection(used, slots):
    cards = []
    copies = []
    for key, name in CARDS.items():
        if key in used:
            cards.append(name)
            if slots.get(key, 1) >= 2:
                copies.append(_imitater(name))
                cards.append(copies[-1])
    if len(copies) > 1:
        raise ValueError(f"Only one imitater allowed: {', '.join(copies)}")
    if len(cards) > 10:
        raise ValueError(f"ASelectCards requires {len(cards)} cards (maximum 10)")
    return "ASelectCards({" + ", ".join(cards) + "});"


def _grids(name, cells):
    rows = []
    for _, group in groupby(sorted(cells), key=lambda point: point[0]):
        rows.append("    " + ", ".join(f"{{{r}, {c}}}" for r, c in group) + ",")
    return f"const std::vector<AGrid> {name} = {{\n" + "\n".join(rows) + "\n};"


def _fire_helper(roof):
    # A cob still cooling at request time can be ready at delayed launch.
    extra = """
        if (ready == 0) {
            for (const auto& info : aCobManager.GetRoofRecoverList(drop.col)) {
                if (info.ptr != nullptr && info.recoverTime == 0) {
                    ++ready;
                }
            }
        }""" if roof else ""
    method = "RoofFire" if roof else "Fire"
    return f"""int CountReadyCobs() {{
    int ready = 0;
    for (const auto& info : aCobManager.GetRecoverList()) {{
        if (info.ptr != nullptr && info.recoverTime == 0) {{
            ++ready;
        }}
    }}
    return ready;
}}

void SafeFire(const std::vector<APosition>& drops) {{
    for (const auto& drop : drops) {{
        int ready = CountReadyCobs();{extra}
        if (ready > 0) {{
            aCobManager.{method}(drop.row, drop.col);
        }}
    }}
}}"""


_CLEANUP = """bool HasCleanupThreat(bool ignoreDigger) {
    for (auto& z : aAliveZombieFilter) {
        if (z.IsDead() || z.IsDisappeared() || z.Type() == ABUNGEE_ZOMBIE) {
            continue;
        }
        if (!ignoreDigger || z.Type() != ADIGGER_ZOMBIE) {
            return true;
        }
    }
    return false;
}"""

_WAKE = """void SafeWakeStoredIce(int row, int col) {
    if (AGetPlantPtr(row, col, AICE_SHROOM) != nullptr && AIsSeedUsable(ACOFFEE_BEAN)) {
        ACard(ACOFFEE_BEAN, row, col);
    }
}"""

_AUTO_WAKE = """void WakeAvailableIce() {
    for (const auto& slot : kIceSlots) {
        if (AGetPlantPtr(slot.row, slot.col, AICE_SHROOM) != nullptr && AIsSeedUsable(ACOFFEE_BEAN)) {
            aIceFiller.Coffee();
            return;
        }
    }
}"""

_GIANT = """bool HasGiantInRow(int row) {
    for (auto& z : aAliveZombieFilter) {
        if (z.Row() + 1 == row && (z.Type() == AGARGANTUAR || z.Type() == AGIGA_GARGANTUAR)) {
            return true;
        }
    }
    return false;
}"""


def _plant_helper(fodder_copy):
    # ACard(int, ...) takes a seed slot, not a plant type. Check rejection
    # against the original plant even when planting a copied fodder card.
    seed = "static_cast<APlantType>(card)"
    if fodder_copy:
        seed = (f"card == {fodder_copy} && !AIsSeedUsable({fodder_copy})\n"
                f"        ? {_imitater(fodder_copy)} : {seed}")
    return f"""bool SafePlant(int card, int row, int col) {{
    const auto type = {seed};
    return AIsSeedUsable(type)
        && AAsm::GetPlantRejectType(card, row - 1, col - 1) == AAsm::NIL
        && ACard(type, row, col) != nullptr;
}}"""


def _support_helper(name, base):
    return f"""bool {name}(int card, int row, int col) {{
    if (AGetPlantPtr(row, col, {base}) == nullptr
        && AIsSeedUsable({base})
        && AAsm::GetPlantRejectType({base}, row - 1, col - 1) == AAsm::NIL) {{
        ACard({base}, row, col);
    }}
    return AGetPlantPtr(row, col, {base}) != nullptr
        && (card == {base} || SafePlant(card, row, col));
}}"""


def _guard(condition, body):
    return f"if ({condition}) {{\n{indent(body, '    ')}\n}}"


@dataclass(frozen=True)
class _Action:
    time: int
    body: str
    count: int = 1


def _callbacks(actions, waves):
    loop = len(waves) > 1
    wave = "wave" if loop else str(waves[0])
    blocks = []
    for time, group in groupby(actions, key=lambda a: a.time):
        body = "\n".join(a.body for a in group)
        blocks.append(f"AConnect(ATime({wave}, {time}), [] {{\n{indent(body, '    ')}\n}});")
    code = "\n".join(blocks)
    if loop:
        code = f"for (int wave : {{{', '.join(map(str, waves))}}}) {{\n{indent(code, '    ')}\n}}"
    return code


class _Generator:
    def __init__(self, plan: WavePlan, report: PlanReport):
        self.plan = plan
        self.report = report
        self.board = plan.lineup
        self.roof = self.board.scene in ROOF
        self.day = self.board.scene in DAY
        self.cobs = sorted((r, c) for r, c, cell in self.board.items() if cell.plant == COB)
        self.fifo = cycle(self.cobs)
        self.ice = {(r, c) for r, c, cell in self.board.items()
                    if cell.plant == ICE and not cell.plant_awake}
        self.used = set()
        self.fodder_copy = None
        self.helpers = {}
        self.removed = set()
        self.stored = set()
        # Timeline is sorted by fire_cs, not FIFO. Match by identity including
        # multiplicity, even for simultaneous repeated drops on the same cell.
        self.timeline = Counter((s["wave"], s["t"], s["target"], s["cob"])
                                for s in report.cob_timeline) if self.roof else Counter()

    def _ignore_digger(self, op):
        rows = [r for r in self.board.land_rows if abs(r - op.row) <= DEFAULT_BLAST[1]]
        return (bool(rows) and not {"ADIGGER_ZOMBIE", "digger"}.intersection(op.targets)
                and all("digger" in self.report.rear_covered.get(r, ()) for r in rows))

    def _shot(self, wave, op):
        if not self.roof:
            return op.t - flight_cs(self.board.scene, op.row, op.col), ""
        cob = next(self.fifo, None)
        if cob is None:  # NO_COB with --allow-errors
            note = "no FIFO tail available"
        else:
            self.timeline[wave, op.t, (op.row, op.col), cob] -= 1
            flight = flight_cs(self.board.scene, op.row, op.col, cob[1])
            note = f"tail col {cob[1]}, launch {op.t - flight} cs, flight {flight} cs"
        return op.t - ROOF_REQUEST_LEAD, note

    def _ice_cell(self):
        # Direct, unpositioned ice: prefer a free cell needing no new base.
        candidates = [(self._base(r, c) is not None, r, c)
                      for r, c, cell in self.board.items()
                      if cell.plant is None and cell.base != "grave" and not self.board.cob_anchor(r, c)]
        if not candidates:
            raise ValueError("No free cell for coordinate-free direct ice")
        return min(candidates)[1:]

    def _base(self, r, c):
        base = self.board.cell(r, c).base if (r, c) not in self.removed else "none"
        if r in self.board.water_rows and base != "lily_pad":
            return "lily"
        if self.roof and base != "flower_pot":
            return "pot"
        return None

    def _plant(self, wave: int, op: PlanOp):
        r, c = op.row, op.col
        card = CARDS[op.card]
        if op.op == "shovel":
            if op.card in ("lily", "pot"):
                self.removed.add((r, c))
            return f"ARemovePlant({r}, {c}, std::vector<int>{{{card}}});"

        self.used.add(op.card)
        coffee = self.day and op.card in ("ice", "doom")
        if coffee:
            self.used.add("coffee")
        if op.stored:
            if not self.day:
                raise ValueError("Stored ice requires daytime coffee")
            if r is None:
                self.helpers["auto"] = _AUTO_WAKE
                return "WakeAvailableIce();"
            self.stored.add((r, c))
            self.helpers["wake"] = _WAKE
            return f"SafeWakeStoredIce({r}, {c});"

        if r is None:
            r, c = self._ice_cell()
        if (op.op == "fodder" and op.card not in ("lily", "pot")
                and self.plan.slots.get(op.card, 1) >= 2):
            self.fodder_copy = card
        self.helpers["plant"] = _plant_helper(self.fodder_copy)
        base = op.card if op.card in ("lily", "pot") else self._base(r, c)
        name = "SafePlant"
        if base:
            self.used.add(base)
            name = "SafePoolPlant" if base == "lily" else "SafeRoofPlant"
            self.helpers[base] = _support_helper(name, CARDS[base])
        call = f"{name}({card}, {r}, {c})"
        if coffee:
            return _guard(f"AIsSeedUsable(ACOFFEE_BEAN) && {call}", f"ACard(ACOFFEE_BEAN, {r}, {c});")
        if wave == 10 and op.card == "cherry":
            return _guard("ANowWave() == 10 && AIsSeedUsable(ACHERRY_BOMB)", call + ";")
        if not op.passive:
            self.helpers["giant"] = _GIANT
            return _guard(f"HasGiantInRow({r})", call + ";")
        return call + ";"

    def _wave(self, wave: WaveSpec):
        actions = []
        volleys = defaultdict(list)
        for op in wave.ops:
            if not op.shot:
                time = op.t - card_lead(self.board.scene, op.card)
                actions.append(_Action(time, self._plant(wave.wave, op)))
                continue
            self.helpers["fire"] = _fire_helper(self.roof)
            time, note = self._shot(wave.wave, op)
            ignore = None
            if op.op == "ending_cleanup":
                self.helpers["cleanup"] = _CLEANUP
                ignore = self._ignore_digger(op)
            volleys[time, ignore].append((f"{{{op.row}, {float(op.col)}f}}", note))

        for (time, ignore), shots in volleys.items():
            drops, notes = zip(*shots)
            body = "SafeFire({" + ", ".join(drops) + "});"
            if ignore is not None:
                body = _guard(f"HasCleanupThreat({str(ignore).lower()})", body)
            if self.roof:
                body = "// RoofFire FIFO: " + "; ".join(notes) + "\n" + body
            actions.append(_Action(time, body, len(shots)))
        return tuple(sorted(actions, key=lambda a: a.time))

    def render(self):
        report = self.report
        groups = defaultdict(list)
        for wave in self.plan.waves:
            groups[self._wave(wave)].append(wave.wave)
        count = sum(len(waves) * sum(a.count for a in actions) for actions, waves in groups.items())
        if count != sum(len(w.ops) for w in self.plan.waves) or any(self.timeline.values()):
            raise ValueError("Operation count or roof FIFO timeline mismatch")

        header = (f"// AvZ2 C++20 | {self.board.scene} | {len(self.cobs)} cobs | {report.duration_cs} cs\n"
                  f"// Lineup: {encode_lineup_code(self.board)}\n"
                  f"// check-plan: P0={len(report.errors)} P1={len(report.warnings)} P2={len(report.advisories)}")
        parts = [header, "#include <avz.h>\n#include <vector>"]
        params = []
        setup = [_selection(self.used, self.plan.slots)]
        if self.cobs:
            params.append(_grids("kCobs", self.cobs))
            setup.append("aCobManager.SetList(kCobs);")
        if "auto" in self.helpers or self.stored:
            slots = self.ice if "auto" in self.helpers else self.stored
            params.append(_grids("kIceSlots", slots))
            if not slots:
                setup.append("// TODO: Add a sleeping Ice-shroom to the lineup.")
            setup.append("aIceFiller.Start(kIceSlots);")
        declarations = []
        if params:
            declarations.append("// Layer 1: 阵型固定坐标与参数")
            declarations.extend(params)
        if self.helpers:
            declarations.append("// Layer 3: 只读遍历谓词与安全执行辅助")
            declarations.extend(self.helpers.values())
        if declarations:
            parts.extend(["namespace {", *declarations, "} // namespace"])
        body = ["\n".join(setup)]
        callbacks = [_callbacks(actions, waves) for actions, waves in groups.items() if actions]
        if callbacks:
            callbacks[0] = "// Layer 1: 固定时序主循环与波次连接（调参优先回 .pvzt 复验）\n" + callbacks[0]
            body.extend(callbacks)
        body.append(
            "// Layer 2: 特波与动态分支扩展区（禁止覆写常规波主循环）\n"
            "// TODO: 按有无巨人调整垫材与收尾。\n"
            "// TODO: 核对补冰、模仿者变身与换炮时机。"
        )
        parts.append("void AScript() {\n" + indent("\n\n".join(body), "    ") + "\n}")
        return "\n\n".join(parts) + "\n"


def generate_avz2_script(plan: WavePlan, *, report: PlanReport | None = None,
                         allow_errors: bool = False) -> str:
    """Generate a native script, optionally reusing this plan's check report."""
    if report is None:
        report = check_plan(plan)
    if report.errors and not allow_errors:
        codes = sorted({issue["code"] for issue in report.errors})
        raise PlanBlockedError("check-plan P0: " + ", ".join(codes))
    return _Generator(plan, report).render()

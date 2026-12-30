"""Offline accounting for the round-scoped JSONL protocol in cpp/README.md."""

from collections import Counter, defaultdict
from collections.abc import Iterable
import json
import math
from pathlib import Path, PureWindowsPath
import statistics

from agents_vs_zombies.parser.lineup import Lineup, SCENES, parse_lineup
from .filters import DiagnosticContext, DiagnosticFilterConfig
from .frontline import frontline_clearance, low_altitude_balloons
from .hp_chunk import Zombie, cluster_hp_chunks, find_outliers
from .report import BattleReport


def validate_compound_ops(rules):
    """Validate before launching a session and when replaying its configuration."""
    if not isinstance(rules, (list, tuple)):
        raise ValueError("compound_ops must be an array")
    for rule in rules:
        ids = rule.get("op_ids") if isinstance(rule, dict) else None
        if not isinstance(ids, (list, tuple)) or not ids or any(type(i) is not int for i in ids):
            raise ValueError("Each compound_ops entry needs a nonempty integer op_ids array")
        if "round_index" in rule and type(rule["round_index"]) is not int:
            raise ValueError("compound_ops.round_index must be an integer")


def _sample(raw, context):
    if raw is None:
        return None
    zombies = list(map(Zombie.from_sample, raw))
    raw_count = len(zombies)
    if len({z.id for z in zombies}) != raw_count:
        raise ValueError("Duplicate zombie ID in snapshot")
    visible, excluded = [], []
    reasons = Counter()
    for z in zombies:
        reason = context.exclusion(z, raw_count)
        if reason is None:
            visible.append(z)
        else:
            excluded.append(z.id)
            reasons[reason] += 1
    chunks = cluster_hp_chunks(visible, context=context)
    assert sum(c.count for c in chunks) + len(excluded) == raw_count
    assert sum(reasons.values()) == len(excluded)
    return dict(chunks=chunks, outliers=find_outliers(chunks), raw_count=raw_count,
                excluded_count=len(excluded), excluded_by_reason=dict(reasons), excluded_ids=excluded,
                clearance=frontline_clearance(context.edges, zombies),
                low_altitude_balloons=[dict(id=z.id, row=z.row, x=z.x)
                                       for z in low_altitude_balloons(zombies)])


def _hp_map(raw):
    values = {z.id: z.eff_hp for z in map(Zombie.from_sample, raw)}
    if len(values) != len(raw):
        raise ValueError("Duplicate zombie ID in snapshot")
    return values


def _delta(before, after, pre_sample, post_sample):
    """Measure loss of the original cohort, separating departures and spawns."""
    if before is None or after is None:
        return None
    old, new = _hp_map(before), _hp_map(after)
    changes = {i: hp - new.get(i, 0) for i, hp in old.items()}

    # Non-negative indices refer to displayed chunks. -1 is excluded,
    # None is absent. A survivor can switch buckets as density changes.
    def buckets(sample):
        for j, chunk in enumerate(sample["chunks"]):
            yield j, chunk.zombie_ids
        yield -1, sample["excluded_ids"]

    destinations = {i: j for j, ids in buckets(post_sample) for i in ids}
    assert destinations.keys() == new.keys()
    transitions = []
    for j, members in buckets(pre_sample):
        branches = defaultdict(list)
        for i in members:
            branches[destinations.get(i)].append(i)
        for target, ids in branches.items():
            transitions.append(dict(pre_chunk=j, post_chunk=target, count=len(ids),
                                    hp_loss=sum(changes[i] for i in ids)))
    assert sum(t["count"] for t in transitions) == len(old)
    assert sum(t["hp_loss"] for t in transitions) == sum(changes.values())
    return dict(hp_loss=sum(changes.values()), by_id=changes, transitions=transitions,
                disappeared=sorted(old.keys() - new.keys()), appeared=sorted(new.keys() - old.keys()))


# Diagnostic review heuristics for abnormally short waves.
# The relative ratio (0.75) and minimum sample count (3) are offline review
# heuristics rather than PvZ engine constants.
_SHORT_WAVE_RATIO = 0.75
_MIN_ORDINARY_WAVE_SAMPLES = 3
# Grounded earliest natural wave lengths from
# external/PlantsVsZombies-decompilation/Lawn/Board.cpp:L5403-L5500
# (documented in docs/knowledge/02-spawning-refresh-and-board.md §4.1):
# - Ordinary wave: 401 cs (>400 elapsed) + 200 cs countdown = 601 cs.
# - Pre-flag wave (w9/w19): 401 cs + (200 - 5) cs + 750 cs huge-wave warning = 1346 cs.
_ORDINARY_MIN_NATURAL_LEN_CS = 601
_PREFLAG_MIN_NATURAL_LEN_CS = 1346
_PREFLAG_WAVES = (9, 19)
_MAX_TRAJECTORY_FRAMES = 3
_FLAG_MIND_CONTROLLED = 64


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _detect_short_waves(events: list[dict]) -> list[dict]:
    """Identify abnormally short completed waves from wave_refresh events."""
    candidates = []
    for e in events:
        if e.get("event") != "wave_refresh":
            continue
        pw = e.get("previous_wave", 0)
        length = e.get("actual_len_cs")
        if type(pw) is not int or pw <= 0 or not _is_number(length) or length < 0:
            continue
        candidates.append(e)

    ordinary = [e for e in candidates if e["previous_wave"] not in (*_PREFLAG_WAVES, 20)]
    preflag = [e for e in candidates if e["previous_wave"] in _PREFLAG_WAVES]
    ordinary_median = (statistics.median(e["actual_len_cs"] for e in ordinary)
                       if len(ordinary) >= _MIN_ORDINARY_WAVE_SAMPLES else None)

    short_waves = []
    for e in candidates:
        pw = e["previous_wave"]
        length = e["actual_len_cs"]
        nominal = e.get("nominal_len_cs")
        reason = None
        baseline = None

        if _is_number(nominal) and nominal > 0:
            if length < _SHORT_WAVE_RATIO * nominal:
                reason = "below_nominal"
                baseline = nominal
        elif pw in _PREFLAG_WAVES:
            peers = [p["actual_len_cs"] for p in preflag if p is not e and p["actual_len_cs"] > 0]
            if length <= _PREFLAG_MIN_NATURAL_LEN_CS:
                reason = "preflag_min"
                baseline = _PREFLAG_MIN_NATURAL_LEN_CS
            elif peers and length < _SHORT_WAVE_RATIO * max(peers):
                reason = "below_preflag_peer"
                baseline = max(peers)
        elif pw != 20:
            if length < _ORDINARY_MIN_NATURAL_LEN_CS:
                reason = "below_ordinary_min"
                baseline = _ORDINARY_MIN_NATURAL_LEN_CS
            elif ordinary_median is not None and length < _SHORT_WAVE_RATIO * ordinary_median:
                reason = "below_median"
                baseline = ordinary_median

        if reason is not None:
            short_waves.append({
                "wave": pw,
                "next_wave": e.get("wave"),
                "actual_len_cs": length,
                "trigger_mode": e.get("trigger_mode"),
                "reason": reason,
                "baseline_cs": baseline,
            })
    return short_waves


def _collect_round_frames(owners: dict, events: list[dict]) -> tuple[dict[int, dict[int, Zombie]], list[int]]:
    """Collect zombie snapshots keyed by clock BEFORE raw zombie arrays are popped."""
    frames: dict[int, dict[int, Zombie]] = {}

    def record(clock, raw):
        if raw is None or type(clock) is not int or clock < 0:
            return
        parsed = {z.id: z for z in map(Zombie.from_sample, raw)}
        if clock not in frames or (parsed and len(parsed) >= len(frames[clock])):
            frames[clock] = parsed

    for owner in owners.values():
        record(owner.get("pre_clock", -1), owner.get("pre_zombies"))
        record(owner.get("post_clock", -1), owner.get("post_zombies"))
    for e in events:
        if "zombies" in e:
            record(e.get("clock", -1), e["zombies"])
    return frames, sorted(frames)


def _build_trajectory(incident: dict, frames: dict[int, dict[int, Zombie]],
                      frame_clocks: list[int]) -> dict | None:
    """Return up to 3 chronological pre-incident coordinates for the key zombie."""
    clock = incident.get("clock")
    if not _is_number(clock):
        return None
    # Skip completely empty frames (e.g. placeholder stubs) so up to 3
    # informative snapshots at or before the incident clock are retained.
    window = [c for c in frame_clocks if c <= clock and frames[c]][-_MAX_TRAJECTORY_FRAMES:]
    if not window:
        return None

    target_row = incident.get("row") if type(incident.get("row")) is int else None
    attacker_type = incident.get("attacker_type") if type(incident.get("attacker_type")) is int else None
    attacker_wave = incident.get("attacker_wave") if type(incident.get("attacker_wave")) is int else None
    attacker_x = incident.get("attacker_x") if _is_number(incident.get("attacker_x")) else None

    observations: list[tuple[int, Zombie]] = []
    for c in window:
        for z in frames[c].values():
            observations.append((c, z))
    if not observations:
        return None

    # Prioritize matching attacker_type + row, then attacker_type, then incident row.
    # Only fall back globally when neither row nor attacker_type is known.
    tiers = []
    if target_row is not None and attacker_type is not None:
        tiers.append([(c, z) for c, z in observations if z.row == target_row and z.type == attacker_type])
    if attacker_type is not None:
        tiers.append([(c, z) for c, z in observations if z.type == attacker_type])
    if target_row is not None:
        tiers.append([(c, z) for c, z in observations if z.row == target_row])
    elif attacker_type is None:
        tiers.append(observations)

    pool = next((tier for tier in tiers if tier), None)
    if not pool:
        return None

    # Collapse per zombie ID using the observation closest to incident_clock.
    latest_by_id: dict[int, tuple[int, Zombie]] = {}
    for c, z in pool:
        latest_by_id[z.id] = (c, z)

    def sort_key(item: tuple[int, Zombie]):
        c, z = item
        mind_controlled = 1 if (z.flags & _FLAG_MIND_CONTROLLED) else 0
        wave_mismatch = 0 if (attacker_wave is None or z.from_wave == attacker_wave) else 1
        x_rank = abs(z.x - attacker_x) if attacker_x is not None else z.x
        return (mind_controlled, wave_mismatch, x_rank, z.x, -c, z.id)

    chosen_clock, chosen = min(latest_by_id.values(), key=sort_key)
    del chosen_clock
    points = [
        {"clock": c, "x": frames[c][chosen.id].x}
        for c in window
        if chosen.id in frames[c]
    ]
    return {
        "zombie_id": chosen.id,
        "zombie_type": chosen.type,
        "row": chosen.row,
        "points": points,
    }


def _round(index, events, context, rules, warnings):
    owners = {}
    groups = defaultdict(list)
    for e in events:
        if "snapshot_id" in e:
            sid = e["snapshot_id"]
            groups[sid].append(e)
            if "pre_zombies" in e or "post_zombies" in e:
                if sid in owners:
                    raise ValueError(f"Duplicate snapshot owner R{index}/{sid}")
                owners[sid] = e

    snapshots, impacts = [], []
    minimum = {}
    balloons = {}

    def sample(raw, clock):
        result = _sample(raw, context)
        if result is not None:
            for balloon in result["low_altitude_balloons"]:
                i = balloon["id"]
                if i not in balloons or balloon["x"] < balloons[i]["x"]:
                    balloons[i] = dict(balloon, clock=clock)
            for row, gap in result["clearance"].items():
                if row not in minimum or gap < minimum[row]["gap"]:
                    minimum[row] = dict(gap=gap, clock=clock)
        return result

    for sid, members in groups.items():
        owner = owners.get(sid, {})
        if not owner:
            warnings.append(f"第 {index} 轮快照 {sid} 缺少数据行")
        pre, post = owner.get("pre_zombies"), owner.get("post_zombies")
        a, b = owner.get("pre_clock", -1), owner.get("post_clock", -1)
        ops = [e["op_id"] for e in members if e["event"] == "op_impact"]
        snap = dict(snapshot_id=sid, op_ids=ops, clock=members[0]["clock"],
                    pre_clock=a, post_clock=b, pre=sample(pre, a), post=sample(post, b))
        if ops:
            snap["delta"] = _delta(pre, post, snap["pre"], snap["post"])
            impacts.append(snap)
        snapshots.append(snap)

    # Auxiliary views only. Never sum them with individual impact windows.
    compounds = []
    for rule in rules:
        if rule.get("round_index", index) != index:
            continue
        ids = set(rule["op_ids"])
        windows = [s for s in impacts if ids.intersection(s["op_ids"])]
        if not windows:
            continue
        covered = {op for s in windows for op in s["op_ids"]}
        if not ids <= covered:
            warnings.append(f"第 {index} 轮复合操作缺少生效记录 {sorted(ids - covered)}")
            continue
        first, last = windows[0], windows[-1]
        pre = owners.get(first["snapshot_id"], {}).get("pre_zombies")
        post = owners.get(last["snapshot_id"], {}).get("post_zombies")
        compounds.append(dict(label=rule.get("label", str(rule["op_ids"])), op_ids=rule["op_ids"],
                              snapshot_ids=[s["snapshot_id"] for s in windows],
                              pre_clock=first["pre_clock"], post_clock=last["post_clock"],
                              delta=_delta(pre, post, first["pre"], last["post"])))

    frames_by_clock, frame_clocks = _collect_round_frames(owners, events)

    end = {}
    flags_before = None
    suns = []
    losses = waves = 0
    for e in events:
        e.pop("pre_zombies", None)
        e.pop("post_zombies", None)
        if "zombies" in e:
            e["sample"] = sample(e.pop("zombies"), e["clock"])
        if "sun" in e:
            suns.append(e["sun"])
        kind = e["event"]
        if kind == "round_start":
            flags_before = e.get("flags_before")
        elif kind == "round_end":
            end = e
        elif kind == "anomaly" and e.get("kind") in ("plant_lost", "plant_damaged"):
            traj = _build_trajectory(e, frames_by_clock, frame_clocks)
            if traj is not None:
                e["trajectory"] = traj
            if e.get("kind") == "plant_lost" and e.get("layer") == "core":
                losses += 1
        if kind in ("wave", "wave_refresh"):
            waves = max(waves, e.get("wave", 0))
        if kind == "wave_refresh":
            # Ignore pre-wave timing. Use the ordinary timeout range's lower
            # bound as a review heuristic (docs/knowledge/02 《4.1 核心倒计时与状态机》).
            e["abnormal"] = e.get("previous_wave", 0) > 0 and (
                e.get("trigger_mode") == "timeout" or e.get("actual_len_cs", 0) >= 2500)

    loss_trajectory = None
    if end.get("loss_reason") == "core_lost" and isinstance(end.get("loss_detail"), dict):
        loss_trajectory = _build_trajectory(end["loss_detail"], frames_by_clock, frame_clocks)
    short_waves = _detect_short_waves(events)

    return dict(round_index=index, result=end.get("result", "aborted"),
                loss_reason=end.get("loss_reason"), loss_detail=end.get("loss_detail"),
                loss_trajectory=loss_trajectory, short_waves=short_waves,
                waves=end.get("waves_completed", waves), flags_before=flags_before,
                flags_after=end.get("flags_completed"), core_losses=losses,
                sun_delta=suns[-1] - suns[0] if len(suns) >= 2 else None,
                timeline=events, snapshots=snapshots, compound_ops=compounds,
                min_clearance=minimum, low_altitude_balloons=list(balloons.values()))


def analyze_events(events: Iterable[dict], lineup: Lineup | str | None = None, *,
                   compound_ops=(), fallback_result: str = "aborted",
                   filter_config: DiagnosticFilterConfig | dict | None = None) -> BattleReport:
    """Group by round first. A shared impact snapshot contributes exactly once."""
    validate_compound_ops(compound_ops)
    if not isinstance(filter_config, DiagnosticFilterConfig):
        filter_config = DiagnosticFilterConfig.from_dict({} if filter_config is None else filter_config)
    if isinstance(lineup, str):
        lineup = parse_lineup(lineup)
    context = DiagnosticContext(lineup, filter_config)
    session, end, grouped = {}, {}, defaultdict(list)
    warnings = []
    count = 0
    for raw in events:
        count += 1
        e = dict(raw)
        if e["event"] == "session_start":
            session = e
        elif e["event"] == "session_end":
            end = e
        else:
            e.setdefault("clock", e.get("game_clock", 0))
            grouped[e.get("round_index", 0)].append(e)

    rounds = []
    for index, timeline in sorted(grouped.items()):
        timeline.sort(key=lambda e: e["clock"])
        rounds.append(_round(index, timeline, context, compound_ops, warnings))
    if sum(len(r["timeline"]) for r in rounds) + bool(session) + bool(end) != count:
        raise ValueError("Expected telemetry for a single session")
    session.update(end)
    session.pop("event", None)
    scene = session.get("scene")
    if lineup is not None:
        session["scene_name"] = lineup.scene
    elif type(scene) is int and 0 <= scene < len(SCENES):
        session["scene_name"] = SCENES[scene]
    session.setdefault("result", fallback_result)
    session.setdefault("total_waves", sum(r["waves"] for r in rounds))
    if session.get("loss_reason") is None:
        for r in reversed(rounds):
            if r.get("loss_reason"):
                session["loss_reason"] = r["loss_reason"]
                if session.get("loss_detail") is None and r.get("loss_detail") is not None:
                    session["loss_detail"] = r["loss_detail"]
                break
    session["core_losses"] = sum(r["core_losses"] for r in rounds)
    deltas = [r["sun_delta"] for r in rounds if r["round_index"]]
    session["sun_delta"] = sum(deltas) if deltas and None not in deltas else None
    return BattleReport(session, rounds, warnings)


def analyze_telemetry(path: Path | str, lineup: Lineup | str | None = None, *,
                      compound_ops=None, fallback_result: str = "aborted",
                      filter_config: DiagnosticFilterConfig | dict | None = None) -> BattleReport:
    """Read bytes line by line so an interrupted UTF-8 character affects only its line."""
    path = Path(path)
    warnings = []
    events = []
    with path.open("rb") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except (UnicodeDecodeError, json.JSONDecodeError):
                if stream.read().strip():
                    raise ValueError(f"Invalid telemetry line {number}") from None
                warnings.append(f"第 {number} 行截断，已保留此前完整记录")
                break
            if not isinstance(event, dict) or "event" not in event:
                raise ValueError(f"Invalid telemetry event on line {number}")
            if event["event"] == "incident_capture" and event.get("ok"):
                name = PureWindowsPath(event["bmp_path"]).name
                for candidate in (Path(name).with_suffix(".png"), Path(name)):
                    if (path.parent / "incidents" / candidate).is_file():
                        event["image_path"] = f"incidents/{candidate}"
                        break
                else:
                    # Standalone sessions keep the converted file beside the BMP.
                    png = Path(event["bmp_path"]).with_suffix(".png")
                    if png.is_absolute() and not png.drive.startswith("\\\\") and png.is_file():
                        event["image_path"] = png.as_posix()
            events.append(event)

    config = path.with_name("run_config.json")
    if (compound_ops is None or filter_config is None) and config.is_file():
        payload = json.loads(config.read_text(encoding="utf-8-sig"))
        rules = payload.get("sampling_rules", {})
        if compound_ops is None:
            compound_ops = rules.get("compound_ops")
        if filter_config is None and "diagnostics" in rules:
            filter_config = DiagnosticFilterConfig.from_dict(rules["diagnostics"])
    report = analyze_events(events, lineup, compound_ops=compound_ops or (), filter_config=filter_config,
                            fallback_result=fallback_result)
    report.warnings.extend(warnings)
    return report

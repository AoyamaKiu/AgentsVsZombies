"""Atomic projections of the same analytical envelopes as check-plan."""
from math import isfinite

from agents_vs_zombies.compiler import physics as p
from agents_vs_zombies.compiler.checker import _point
from agents_vs_zombies.compiler.ir import ENEMIES, PlanOp
from agents_vs_zombies.data import mechanic, resolve_entities, zombie_hp


def _clock(t, snow, ice, slow):
    # _motion_windows omits frozen intervals. Keep both bounds when the
    # earliest thaw precedes the latest one.
    rate = next((rate for start, end, rate in p._motion_windows(snow, ice, slow, snow and slow)
                 if start <= t < end), 0)
    return {0: "frozen", 0.5: "slowed", 1: "normal"}[rate]


def _snapshot(args, name, t):
    ice = tuple(hit for hit in args.ice if hit <= t)
    wave = 10 if args.flag else 1
    x = p.position(name, wave, t, args.snow, ice)
    result = dict(t=t, **_point(x))
    # Vehicle and tunnel envelopes in position() run on wall time.
    snow = args.snow
    if name in ("zomboni", "digger"):
        snow, ice = False, ()
    fast, slow = (_clock(t, snow, ice, edge) for edge in (False, True))
    result.update(state_fast=fast, state_slow=slow,
                  W_fast=p.walk_time(t, snow, ice, False),
                  W_slow=p.walk_time(t, snow, ice, True))
    rise = 0
    if name == "backup":
        rise = p.backup_rise(t, snow, ice)
        result["rise_px"] = rise
    if args.aim is not None:
        row = 3 if name == "dolphin" else 2
        op = PlanOp("cob", t, row, args.aim)
        if rise is None:
            result.update(status="miss", margin_px=None)
        else:
            result.update(status=p.coverage(args.scene, op, row, name, x, rise),
                          margin_px=p.cob_margin(args.scene, row, args.aim, name, x, rise))
    if args.ash is not None or args.dmg is not None:
        hp = zombie_hp(name)
        remaining = max(0, hp - (args.ash or 0) * p.ASH_DAMAGE - (args.dmg or 0))
        result.update(hp=hp, remaining_hp=remaining)
        if name in ("giga", "garg"):
            # Like checker._giants, use the right edge for a possible throw.
            possible = 0 < remaining < hp / 2 and x[1] > p.THROW_X
            result.update(throw_threshold=hp // 2, throw_x_gt=p.THROW_X,
                          can_throw=possible, all_in_throw_range=possible and x[0] > p.THROW_X)
    return result


def _format_snapshot(row):
    state = row["state_fast"]
    if row["state_slow"] != state:
        state += "/" + row["state_slow"]
    text = (f"t={row['t']:g} cs  x={row['x']} px  col={row['col']}  {state}"
            f"  W_fast={row['W_fast']:g} W_slow={row['W_slow']:g}")
    if "rise_px" in row:
        text += "  尚未召唤" if row["rise_px"] is None else f"  rise={row['rise_px']} px"
    if "status" in row:
        margin = row["margin_px"]
        text += f"  {row['status']}  " + (
            "无可命中截面" if margin is None else f"全覆盖余量={margin:+d} px")
    if "remaining_hp" in row:
        text += f"  剩余 {row['remaining_hp']}/{row['hp']} HP"
    if "can_throw" in row:
        verdict = "全区间" if row["all_in_throw_range"] else "部分区间" if row["can_throw"] else "否"
        text += f"  投鬼(存活且 HP < {row['throw_threshold']}, x > {row['throw_x_gt']})={verdict}"
    return text


def hp_chunk(args):
    supported = (*ENEMIES, "backup")
    rows = resolve_entities(args.zombie)
    if len(rows) != 1 or rows[0]["slug"] not in supported:
        raise ValueError(f"{args.zombie!r} 无法唯一模拟，请指定 {' '.join(supported)}")
    name = rows[0]["slug"]
    if any(t < 0 or not isfinite(t) for t in args.times + args.ice):
        raise ValueError("查询和冰点时刻须为非负有限数")
    if (args.ash or 0) < 0 or (args.dmg or 0) < 0:
        raise ValueError("--ash 和 --dmg 不能为负")
    args.ice = sorted(args.ice)
    samples = [_snapshot(args, name, t) for t in args.times]
    data = dict(zombie=name, scene=args.scene, flag=args.flag, snow=args.snow,
                ice=args.ice, aim=args.aim, ash=args.ash, dmg=args.dmg, samples=samples)
    if name in ("dolphin", "backup"):
        data["note"] = "运动窗为步行参考，入水跳跃或伴舞破土阶段另有免疫。"
    if args.json:
        return data
    heading = f"{name} {args.scene}  快/慢边界"
    if args.aim is not None:
        heading += f"  同行炮落点 {args.aim:g}"
    if "note" in data:
        heading += "  " + data["note"]
    return "\n".join([heading, *map(_format_snapshot, samples)])


def cob(args):
    rows = 6 if args.scene in ("PE", "FE") else 5
    if not 1 <= args.row <= rows:
        raise ValueError(f"{args.scene} 的 --row 须在 1..{rows}")
    roof = args.scene in p.ROOF
    if roof and args.tail is None:
        raise ValueError("屋顶必须指定 --tail 1..8")
    if not roof and args.tail is not None:
        raise ValueError("--tail 仅适用于屋顶 RE/ME")
    flight = p.flight_cs(args.scene, args.row, args.aim, args.tail)
    delay = p.empty_lane_delay(args.scene, args.row)
    fire = args.fire if args.fire is not None else args.hit - flight
    hit = fire + flight
    result = dict(scene=args.scene, row=args.row, tail=args.tail, aim=args.aim,
                  fire=fire, hit=hit, flight_cs=flight, empty_lane_delay_cs=delay)
    text = f"{args.scene} row={args.row}  fire={fire} cs  flight={flight} cs  hit={hit} cs"
    if roof:
        lead = mechanic("roof_fire_avz")
        result.update(roof_fire_cs=lead, reserve_at=hit-lead)
        text += f"  AvZ2 RoofFire 提前 {lead} cs 预约，调用时刻 {hit-lead} cs"
    elif delay:
        text += f"  陆路空行最多延迟 +{delay} cs"
    return result if args.json else text

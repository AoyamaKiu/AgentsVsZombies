"""Command-line entry point for AgentsVsZombies."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

from agents_vs_zombies import __version__
from agents_vs_zombies.analyzer import analyze_lineup, format_analysis_report
from agents_vs_zombies.diagnostics import (
    DiagnosticFilterConfig,
    analyze_telemetry,
    format_battle_report_zh,
    format_hp_chunks_report_zh,
)
from agents_vs_zombies.parser import encode_lineup_code, parse_lineup, render_lineup_grid
from agents_vs_zombies.deps import VALID_PROFILES, get_dependency_status, sync_dependencies
from agents_vs_zombies.paths import find_repo_root
from agents_vs_zombies.runtime.workspace import (
    CHECKPOINT_MODES,
    init_workspace,
    load_run_config_file,
    load_workspace,
    merge_run_overrides,
)
from agents_vs_zombies.runtime.config import (
    format_doctor_report,
    load_runtime_config,
    run_doctor,
)
from agents_vs_zombies.runtime.runner import (
    SessionOptions,
    format_session_summary,
    parse_cells_arg,
    parse_zombies_arg,
    run_session,
)


def _ensure_utf8_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _cmd_deps_status(args: argparse.Namespace) -> int:
    root = Path(args.root) if args.root else None
    repo_root, statuses = get_dependency_status(root)
    print(f"[DEPS] root: {repo_root}")
    for item in statuses:
        state = f"present ({item['head']})" if item["present"] else "missing"
        print(
            f"  - {item['name']} [{item['profile']}] {state} | "
            f"license={item['license']} | {item['url']}"
        )
    return 0


def _cmd_deps_sync(args: argparse.Namespace) -> int:
    root = Path(args.root) if args.root else None
    results = sync_dependencies(
        root=root,
        profile=args.profile,
        only=args.only,
        update=args.update,
        depth=args.depth,
        dry_run=args.dry_run,
    )
    all_ok = True
    for res in results:
        tag = "OK" if res.ok else "FAIL"
        if not res.ok:
            all_ok = False
        print(f"[{tag}] {res.repo.name} ({res.action}): {res.detail}")
    return 0 if all_ok else 1


def _cmd_lineup(args: argparse.Namespace) -> int:
    try:
        lineup = parse_lineup(args.lineup)
        if args.command == "analyze":
            report = analyze_lineup(lineup)
            print(json.dumps(report, ensure_ascii=False) if args.json else format_analysis_report(report))
        elif args.action == "encode":
            print(encode_lineup_code(lineup))
        else:
            print(json.dumps(lineup.to_dict(), ensure_ascii=False) if args.json else render_lineup_grid(lineup))
    except ValueError as exc:
        print(f"Invalid lineup: {exc}", file=sys.stderr)
        return 2
    return 0


def _read_plan(path: Path, lineup: str | None):
    from agents_vs_zombies.compiler import WavePlan

    raw = path.read_text(encoding="utf-8-sig")
    fmt = path.suffix.lower().lstrip(".")
    if fmt not in ("json", "pvzt"):
        fmt = "json" if raw.lstrip().startswith("{") else "pvzt"
    return WavePlan.from_text(raw, lineup, fmt=fmt), fmt


def _plan_output(source: Path, output: str | None) -> Path | None:
    path = Path(output) if output else None
    if path and (path.resolve() == source.resolve() or
                 (path.exists() and path.samefile(source))):
        raise ValueError("Output would overwrite input")
    return path


def _write_plan_output(output: Path | None, text: str) -> None:
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8", newline="\n")
    else:
        print(text, end="")


def _cmd_plan_convert(args: argparse.Namespace) -> int:
    from agents_vs_zombies.compiler import WavePlan, dump_pvzt

    try:
        source = Path(args.input)
        output = _plan_output(source, args.output)
        plan, fmt = _read_plan(source, args.lineup)
        target = args.to or ("pvzt" if fmt == "json" else "json")
        if target == "pvzt":
            text = dump_pvzt(plan)
        else:
            text = json.dumps(plan.to_dict(), ensure_ascii=False, indent=2) + "\n"
        if WavePlan.from_text(text, fmt=target) != plan:
            raise ValueError("Plan round-trip mismatch")
        _write_plan_output(output, text)
    except (OSError, ValueError, OverflowError) as exc:
        print(f"Plan conversion failed: {exc}", file=sys.stderr)
        return 2
    return 0


def _cmd_check_plan(args: argparse.Namespace) -> int:
    from agents_vs_zombies.compiler import check_plan, format_chunks_zh, format_report, format_summary_zh
    from agents_vs_zombies.compiler.pvzt import _selector

    try:
        plan, _ = _read_plan(Path(args.plan), args.lineup)
        waves = None
        if args.waves is not None:
            selector = args.waves.strip().lower().removeprefix("w")
            numbers = list(map(int, _selector(selector).split(",")))
            waves = set(numbers)
            if len(numbers) != len(waves) or waves.difference(w.wave for w in plan.waves):
                raise ValueError("Duplicate or absent wave in --waves")
        report = check_plan(plan, pressure=args.pressure, jitter_cs=args.jitter_cs)
    except (OSError, ValueError, OverflowError) as exc:
        print(f"Invalid plan: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(report.to_json())
    elif args.detail:
        print(format_report(report, waves=waves))
    elif args.chunks or waves is not None:
        print(format_chunks_zh(report, waves=waves, filter_rear=not args.no_filter))
    else:
        print(format_summary_zh(report))
    return int(bool(report.errors))


def _cmd_gen_script(args: argparse.Namespace) -> int:
    from agents_vs_zombies.compiler.codegen import PlanBlockedError, generate_avz2_script

    try:
        source = Path(args.plan)
        output = _plan_output(source, args.output)
        plan, _ = _read_plan(source, args.lineup)
        _write_plan_output(output, generate_avz2_script(plan, allow_errors=args.allow_errors))
    except PlanBlockedError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (OSError, ValueError, OverflowError) as exc:
        print(f"Script generation failed: {exc}", file=sys.stderr)
        return 2
    return 0


def _cmd_check_script(args: argparse.Namespace) -> int:
    from agents_vs_zombies.runtime.script_check import (
        check_script_file,
        format_script_check_zh,
    )

    script_path = Path(args.script)
    if not script_path.is_file():
        print(f"脚本文件不存在：{script_path}", file=sys.stderr)
        return 2
    try:
        report = check_script_file(
            script_path,
            compile_check=not args.no_compile,
            root=Path(args.root) if args.root else None,
            config_path=Path(args.config) if args.config else None,
            compiler_override=Path(args.compiler) if args.compiler else None,
        )
    except OSError as exc:
        print(f"读取脚本失败：{exc}", file=sys.stderr)
        return 2

    if args.json:
        print(report.to_json())
    else:
        print(format_script_check_zh(report))
    return 0 if report.ok else 1


def _cmd_doctor(args: argparse.Namespace) -> int:
    root = Path(args.root) if args.root else None
    config = load_runtime_config(
        root=root,
        config_path=Path(args.config) if args.config else None,
        compiler_override=Path(args.compiler) if args.compiler else None,
    )
    report = run_doctor(config)
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False))
    else:
        print(format_doctor_report(report))
    return 0 if report.ok else 1


def _cmd_init_workspace(args: argparse.Namespace) -> int:
    try:
        root = Path(args.root) if args.root else find_repo_root()
        directory = init_workspace(root, args.name, args.lineup, args.rounds, args.speed)
    except (OSError, ValueError) as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 2
    print(directory)
    return 0


def _cmd_diagnose(args: argparse.Namespace) -> int:
    try:
        config = None
        if args.no_filter:
            config = DiagnosticFilterConfig(enabled=False)
        elif args.filter_config is not None:
            source = args.filter_config
            if not source.lstrip().startswith("{"):
                source = Path(source).read_text(encoding="utf-8-sig")
            config = DiagnosticFilterConfig.from_dict(json.loads(source))
        report = analyze_telemetry(args.telemetry, args.lineup, filter_config=config)
        if args.json:
            text = report.to_json()
        elif args.chunks:
            text = format_hp_chunks_report_zh(report)
        else:
            text = format_battle_report_zh(report)
        if args.output:
            path = Path(args.output)
            if path.resolve() == Path(args.telemetry).resolve():
                raise ValueError("Output would overwrite telemetry")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text + "\n", encoding="utf-8")
        else:
            print(text)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 2
    return 0


def _collect_cli_run_overrides(args: argparse.Namespace) -> dict:
    overrides: dict = {}
    if args.workspace is not None:
        overrides["workspace"] = Path(args.workspace)
    if args.script is not None:
        overrides["script"] = Path(args.script)
    if args.lineup is not None:
        overrides["lineup"] = args.lineup
    if args.rounds is not None:
        overrides["rounds"] = args.rounds
    if args.speed is not None:
        overrides["speed"] = args.speed
    if args.zombies is not None:
        overrides["zombies"] = parse_zombies_arg(args.zombies)
    if args.zombie_mode is not None:
        overrides["zombie_mode"] = args.zombie_mode
    if args.timeout is not None:
        overrides["timeout"] = args.timeout
    if args.idle_timeout is not None:
        overrides["idle_timeout"] = args.idle_timeout
    if args.initial_sun is not None:
        overrides["initial_sun"] = None if args.initial_sun < 0 else args.initial_sun
    if args.no_reset_card_cds_on_start:
        overrides["reset_card_cds_on_start"] = False
    if args.unlimited_sun:
        overrides["unlimited_sun"] = True
    if args.no_auto_collect:
        overrides["auto_collect"] = False
    if args.no_background:
        overrides["background_running"] = False
    if args.reset_lineup_each_round:
        overrides["reset_lineup_each_round"] = True
    if args.no_avz_logger:
        overrides["capture_avz_logger"] = False
    for key in ("stage_save", "checkpoint_mode", "checkpoint_window", "resume_save", "reset_cobs_each_round"):
        value = getattr(args, key)
        if value is not None:
            overrides[key] = value
    if args.no_launch:
        overrides["launch_if_needed"] = False
    if args.no_fail_on_core_loss:
        overrides["fail_on_core_loss"] = False
    if args.fail_fast_add is not None:
        overrides["fail_fast_add"] = parse_cells_arg(args.fail_fast_add)
    if args.fail_fast_remove is not None:
        overrides["fail_fast_remove"] = parse_cells_arg(args.fail_fast_remove)
    if args.sampling_rules is not None:
        rules = json.loads(Path(args.sampling_rules).read_text(encoding="utf-8-sig"))
        if not isinstance(rules, dict):
            raise ValueError("--sampling-rules requires a JSON object")
        overrides["sampling_rules"] = rules
    if args.capture_incidents:
        overrides["capture_incidents"] = True
    if args.max_incidents is not None:
        overrides["max_incidents"] = args.max_incidents
    return overrides


def _cmd_run(args: argparse.Namespace) -> int:
    root = Path(args.root) if args.root else None
    config = load_runtime_config(
        root=root,
        config_path=Path(args.config) if args.config else None,
    )
    try:
        # Precedence: CLI explicit args > --run-config > workspace.toml > built-in defaults
        file_overrides = load_run_config_file(args.run_config) if args.run_config else {}
        cli_overrides = _collect_cli_run_overrides(args)
        ws_path = cli_overrides.get("workspace") or file_overrides.get("workspace")
        workspace = load_workspace(ws_path) if ws_path else None
        merged = merge_run_overrides(
            workspace.run_options if workspace else None,
            file_overrides,
            cli_overrides,
        )
        script_path = merged.get("script") or (workspace.script_path if workspace else None)
        lineup_input = merged.get("lineup") or (workspace.lineup_code if workspace else None)
        if not script_path or not lineup_input:
            raise ValueError("run requires --workspace or both --script and --lineup")
        options = SessionOptions(
            script_path=Path(script_path),
            lineup_input=lineup_input,
            rounds=merged.get("rounds", workspace.rounds if workspace else 3),
            speed=merged.get("speed", workspace.speed if workspace else 5.0),
            initial_sun=merged["initial_sun"] if "initial_sun" in merged else 8000,
            reset_card_cds_on_start=merged.get("reset_card_cds_on_start", True),
            sampling_rules=merged.get("sampling_rules", {}),
            capture_avz_logger=merged.get("capture_avz_logger", True),
            workspace_dir=workspace.path if workspace else None,
            unlimited_sun=merged.get("unlimited_sun", False),
            auto_collect=merged.get("auto_collect", True),
            background_running=merged.get("background_running", True),
            reset_lineup_each_round=merged.get("reset_lineup_each_round", False),
            reset_cobs_each_round=merged.get("reset_cobs_each_round", False),
            zombie_mode=merged.get("zombie_mode", "average"),
            zombies=merged.get("zombies", ()),
            timeout_sec=merged.get("timeout"),
            idle_timeout_sec=merged.get("idle_timeout"),
            fail_on_core_loss=merged.get("fail_on_core_loss", True),
            fail_fast_add=merged.get("fail_fast_add", ()),
            fail_fast_remove=merged.get("fail_fast_remove", ()),
            force_rebuild_base=args.rebuild_base,
            stage_save=merged.get("stage_save", True),
            checkpoint_mode=merged.get("checkpoint_mode", "on_loss"),
            checkpoint_window=merged.get("checkpoint_window", 5),
            resume_save=merged.get("resume_save"),
            launch_if_needed=merged.get("launch_if_needed", True),
            dry_run=args.dry_run,
        )
        summary = run_session(config, options)
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1

    print(format_session_summary(summary))
    if summary.interrupted:
        return 130
    if args.dry_run:
        return 0
    return 0 if summary.ok else 1


def build_parser() -> argparse.ArgumentParser:
    from agents_vs_zombies.agent.commands import register

    parser = argparse.ArgumentParser(
        prog="agents-vs-zombies",
        description="AgentsVsZombies CLI: offline verification, analysis, script check, and build tools.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"agents-vs-zombies {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command")
    register(subparsers)

    init = subparsers.add_parser("init-workspace", help="Create a local strategy workspace.")
    init.add_argument("name")
    init.add_argument("--lineup", required=True, metavar="CODE")
    init.add_argument("--rounds", type=int, default=3)
    init.add_argument("--speed", type=float, default=3.0)
    init.add_argument("--root", help="Repository root override.")
    init.set_defaults(handler=_cmd_init_workspace)

    diagnose = subparsers.add_parser("diagnose", help="Analyze telemetry offline.")
    diagnose.add_argument("telemetry", metavar="telemetry.jsonl")
    diagnose.add_argument("--lineup", metavar="CODE")
    filters = diagnose.add_mutually_exclusive_group()
    filters.add_argument("--no-filter", action="store_true", help="Show all live zombies.")
    filters.add_argument("--filter-config", metavar="JSON", help="Diagnostic JSON object or file path.")
    diagnose.add_argument("--output", metavar="PATH")
    diagnose.add_argument("--chunks", "--detail", dest="chunks", action="store_true",
                          help="Include full per-checkpoint HpChunk tables.")
    diagnose.add_argument("--json", action="store_true")
    diagnose.set_defaults(handler=_cmd_diagnose)

    plan = subparsers.add_parser("plan", help="Wave plan tools.")
    actions = plan.add_subparsers(dest="action", required=True)
    convert = actions.add_parser("convert", help="Convert between JSON and .pvzt plans.")
    convert.add_argument("input")
    convert.add_argument("--to", choices=("pvzt", "json"), help="Default: the other format.")
    convert.add_argument("--output", metavar="PATH")
    convert.add_argument("--lineup", metavar="CODE", help="Override the plan lineup.")
    convert.set_defaults(handler=_cmd_plan_convert)

    check = subparsers.add_parser("check-plan", help="Verify an offline JSON or .pvzt wave plan.")
    check.add_argument("plan", metavar="PLAN")
    check.add_argument("--lineup", metavar="CODE", help="Override the plan lineup.")
    check.add_argument("--detail", action="store_true", help="Emit full wave-by-wave coordinate report.")
    check.add_argument("--chunks", action="store_true", help="Show compact analytical HP chunks.")
    check.add_argument("--waves", metavar="SELECTOR", help="Scope chunks or detail, e.g. 9,19,20 or w1~8.")
    check.add_argument("--no-filter", action="store_true", help="Keep rear-covered enemies in chunks.")
    check.add_argument("--pressure", choices=("auto", "nominal", "GG", "0G", "00"), default="auto",
                       help="Refresh pressure profile for inferred wave bounds.")
    check.add_argument("--jitter-cs", type=int, default=0, help="Probe +/- N cs timing uncertainty.")
    check.add_argument("--json", action="store_true", help="Emit JSON.")
    check.set_defaults(handler=_cmd_check_plan)

    gen = subparsers.add_parser("gen-script", help="Generate native AvZ2 C++20 from JSON or .pvzt.")
    gen.add_argument("plan", metavar="PLAN")
    gen.add_argument("--output", metavar="PATH", help="Write UTF-8 C++ instead of stdout.")
    gen.add_argument("--lineup", metavar="CODE", help="Override the plan lineup.")
    gen.add_argument("--allow-errors", action="store_true", help="Allow check-plan P0 errors.")
    gen.set_defaults(handler=_cmd_gen_script)

    check_script = subparsers.add_parser(
        "check-script",
        help="Run static AvZ2 safety checks and optional 32-bit Clang syntax check.",
    )
    check_script.add_argument("script", metavar="script.cpp")
    check_script.add_argument(
        "--no-compile",
        action="store_true",
        help="Skip optional 32-bit Clang syntax check.",
    )
    check_script.add_argument("--json", action="store_true", help="Emit JSON.")
    check_script.add_argument("--root", default=None, help="Repository root override.")
    check_script.add_argument("--config", default=None, help="Path to local.toml override.")
    check_script.add_argument("--compiler", default=None, help="Compiler executable override.")
    check_script.set_defaults(handler=_cmd_check_script)

    lineup = subparsers.add_parser("lineup", help="Convert PvZ Toolkit lineups.")
    actions = lineup.add_subparsers(dest="action", required=True)
    decode = actions.add_parser("decode", help="Print the lineup grid.")
    encode = actions.add_parser("encode", help="Normalize to a compact code.")
    analyze = subparsers.add_parser("analyze", help="Audit static coverage and single-target damage.")
    for command in (decode, encode, analyze):
        command.add_argument("lineup", metavar="CODE_OR_STRING")
        command.set_defaults(handler=_cmd_lineup)
    for command in (decode, analyze):
        command.add_argument("--json", action="store_true", help="Emit JSON.")

    deps_parser = subparsers.add_parser(
        "deps",
        help="Inspect and sync external upstream C++ repositories into gitignored external/.",
    )
    deps_sub = deps_parser.add_subparsers(dest="deps_command")

    deps_status_p = deps_sub.add_parser("status", help="Show external repository status.")
    deps_status_p.add_argument("--root", default=None, help="Repository root override.")
    deps_status_p.set_defaults(handler=_cmd_deps_status)

    deps_sync_p = deps_sub.add_parser("sync", help="Shallow-clone external repositories.")
    deps_sync_p.add_argument(
        "--profile",
        choices=VALID_PROFILES,
        default="runtime",
        help="Which repository group to sync when --only is not given (default: runtime).",
    )
    deps_sync_p.add_argument(
        "--only",
        nargs="+",
        default=None,
        help="Sync only specific repository names from external/manifest.json.",
    )
    deps_sync_p.add_argument(
        "--update",
        action="store_true",
        help="Run git pull --ff-only for repositories already cloned.",
    )
    deps_sync_p.add_argument(
        "--depth",
        type=int,
        default=1,
        help="Git clone depth (0 for full clone, default: 1).",
    )
    deps_sync_p.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned git commands without executing them.",
    )
    deps_sync_p.add_argument("--root", default=None, help="Repository root override.")
    deps_sync_p.set_defaults(handler=_cmd_deps_sync)

    doctor_p = subparsers.add_parser(
        "doctor",
        help="Check 32-bit compiler, game launcher, userdata path, sources, and saves.",
    )
    doctor_p.add_argument("--root", default=None, help="Repository root override.")
    doctor_p.add_argument("--config", default=None, help="Path to local.toml override.")
    doctor_p.add_argument("--compiler", default=None, help="Compiler executable override.")
    doctor_p.add_argument("--json", action="store_true", help="Emit JSON.")
    doctor_p.set_defaults(handler=_cmd_doctor)

    run_p = subparsers.add_parser(
        "run",
        help="Build a pure AvZ2 script with the decoupled harness and run it in PvZ.",
    )
    run_p.add_argument(
        "--run-config",
        metavar="PATH",
        default=None,
        help="Unified TOML/JSON run configuration file (CLI > --run-config > workspace.toml > defaults).",
    )
    run_p.add_argument("--workspace", metavar="PATH", default=None, help="Use workspace defaults and archive this run.")
    run_p.add_argument("--capture-incidents", action="store_true")
    run_p.add_argument("--checkpoint-mode", choices=CHECKPOINT_MODES,
                       help="Archive wave saves on loss (default), always, or off.")
    run_p.add_argument("--checkpoint-window", type=int, metavar="N",
                       help="Keep the last N waves across rounds (default 5, 0 disables).")
    run_p.add_argument("--resume-save", type=Path, metavar="PATH",
                       help="Stage a .dat checkpoint and prevent lineup and cannon resets for the whole session.")
    run_p.add_argument("--max-incidents", type=int, default=None, metavar="N")
    run_p.add_argument("--sampling-rules", default=None, metavar="JSON_PATH")
    run_p.add_argument("--no-avz-logger", action="store_true")
    run_p.add_argument("--script", default=None, help="Path to pure AvZ2 C++ strategy script.")
    run_p.add_argument(
        "--lineup",
        default=None,
        help="RFC 1437 lineup code, legacy lineup string, or preset name.",
    )
    run_p.add_argument("--rounds", type=int, default=None, help="Override round count (standalone default: 3).")
    run_p.add_argument("--speed", type=float, default=None, help="Override speed (standalone default: 5.0).")
    run_p.add_argument(
        "--initial-sun",
        type=int,
        default=None,
        help="Round-1 starting sun injected by harness (default: 8000; negative keeps save sun).",
    )
    run_p.add_argument(
        "--no-reset-card-cds-on-start",
        action="store_true",
        help="Do not clear residual save card cooldowns on Round-1 start.",
    )
    run_p.add_argument("--unlimited-sun", action="store_true", help="Keep sun topped up to 8000.")
    run_p.add_argument("--no-auto-collect", action="store_true", help="Disable harness auto-collect.")
    run_p.add_argument(
        "--no-background",
        action="store_true",
        help="Disable background-running patch (allow PvZ to pause when unfocused).",
    )
    run_p.add_argument(
        "--reset-lineup-each-round",
        action="store_true",
        help="Re-place the full lineup at the start of every round.",
    )
    run_p.add_argument(
        "--reset-cobs-each-round",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Clear Cob Cannon arming countdowns on subsequent rounds (default off, ignored with --resume-save).",
    )
    run_p.add_argument(
        "--no-fail-on-core-loss",
        action="store_true",
        help="Disable Fail-Fast early stop when a monitored core plant is lost.",
    )
    run_p.add_argument(
        "--fail-fast-add",
        default=None,
        metavar="CELLS",
        help="Extra 1-based cells to monitor for Fail-Fast, e.g. 2-3,6-3 (cob head normalizes to tail).",
    )
    run_p.add_argument(
        "--fail-fast-remove",
        default=None,
        metavar="CELLS",
        help="1-based cells to exclude from default purple-card Fail-Fast monitoring, e.g. 3-5,4-5.",
    )
    run_p.add_argument(
        "--zombie-mode",
        choices=("average", "internal"),
        default=None,
        help="Spawn distribution mode when --zombies is set (default: average).",
    )
    run_p.add_argument(
        "--zombies",
        default=None,
        help="Optional comma/space-separated zombie type IDs (0..32).",
    )
    run_p.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="Total telemetry wait in seconds (automatic by rounds and speed, 0 disables).",
    )
    run_p.add_argument(
        "--idle-timeout", type=float, default=None,
        help="Maximum silence between telemetry events in seconds (automatic by speed, 0 disables).",
    )
    run_p.add_argument("--rebuild-base", action="store_true", help="Force rebuild of libavz.a/libagent_harness.a/injector.exe.")
    run_p.add_argument("--stage-save", action=argparse.BooleanOptionalAction,
                       help="Stage the template or resume save before launch (default enabled).")
    run_p.add_argument("--no-launch", action="store_true", help="Do not launch PvZ if not already running.")
    run_p.add_argument("--dry-run", action="store_true", help="Generate run_config.json without building or launching.")
    run_p.add_argument("--root", default=None, help="Repository root override.")
    run_p.add_argument("--config", default=None, help="Path to local.toml override.")
    run_p.set_defaults(handler=_cmd_run)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    _ensure_utf8_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 0
    return int(handler(args))


if __name__ == "__main__":
    raise SystemExit(main())

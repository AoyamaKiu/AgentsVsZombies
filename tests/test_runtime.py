"""Offline unit tests for runtime config, doctor checks, save staging, runner, and CLI."""

from __future__ import annotations

from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agents_vs_zombies.cli import build_parser, main
from agents_vs_zombies.parser import parse_lineup
from agents_vs_zombies.paths import find_repo_root
from agents_vs_zombies.runtime import (
    builder,
    BACKUP_SUFFIX,
    SCENE_SAVE_SPECS,
    SessionOptions,
    backup_path_for,
    build_run_config,
    format_doctor_report,
    format_session_summary,
    load_runtime_config,
    parse_zombies_arg,
    probe_compiler_32bit,
    resolve_timeouts,
    restore_save,
    run_doctor,
    run_session,
    stage_empty_save,
)
from agents_vs_zombies.runtime.config import EXPECTED_SAVE_FILES
from agents_vs_zombies.runtime.runner import (
    PURPLE_CARD_PLANTS,
    _format_event_line,
    ProcessWatcher,
    SessionSummary,
    find_process_pids,
    is_file_locked,
    parse_cells_arg,
    release_stale_session_lock,
    resolve_fail_fast_cells,
    watch_telemetry,
)
from agents_vs_zombies.runtime.workspace import (
    init_workspace,
    load_run_config_file,
    load_workspace,
    merge_run_overrides,
)


# [PE] 二十四炮 RFC 1437 lineup code
PE24_CODE = "LI43bJyUlNTYBS00RdPXWnxsNHHS3FlXRbJUVHQGQ8pW"


class TestScriptBuild(unittest.TestCase):
    def test_extension_dependencies_are_private_to_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tool = root / "tool"
            tool.touch()
            cfg = replace(load_runtime_config(root=ROOT), repo_root=root, compiler=tool,
                          archiver=tool, build_dir=root / "build", avz_dir=root / "avz",
                          harness_dir=root / "harness", injector_dir=root / "injector")
            ext = root / "cpp" / "ext"
            header = ext / "avz_auto" / "all.hpp"
            inc = cfg.avz_dir / "inc"
            for directory in (header.parent, inc, cfg.avz_dir / "src", cfg.harness_dir, cfg.injector_dir):
                directory.mkdir(parents=True)
            for directory in (cfg.avz_dir / "src", cfg.harness_dir, cfg.injector_dir):
                (directory / "base.cpp").touch()
            header.write_bytes(b"abc")
            script = root / "策略.cpp"
            script.write_bytes(b"one")
            commands = {}

            def run(cmd, *, env, label):
                commands[label] = cmd
                Path(cmd[2] if cmd[1] == "rcs" else cmd[-1]).touch()

            with patch.object(builder, "_run_tool", side_effect=run):
                first = builder.build_session(cfg, script)
                self.assertEqual(commands["compile 策略.cpp"][-8:-4], ["-I", str(inc), "-I", str(ext)])
                for label in ("compile libavz:base.cpp", "compile libagent_harness:base.cpp", "build injector.exe"):
                    self.assertNotIn(str(ext), commands[label])
                commands.clear()
                self.assertEqual(builder.build_session(cfg, script).rebuilt, ())
                self.assertFalse(commands)
                stamp = header.stat()
                header.write_bytes(b"def")
                os.utime(header, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
                self.assertEqual(builder.build_session(cfg, script).rebuilt, ("script.o", first.session_dll.name))
                self.assertEqual(list(commands), ["compile 策略.cpp", "link run_session.dll"])
                os.utime(header, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 2_000_000_000))
                self.assertIn("script.o", builder.build_session(cfg, script).rebuilt)
                for suffix in (".h", ".inl"):
                    header.with_suffix(suffix).touch()
                    self.assertIn("script.o", builder.build_session(cfg, script).rebuilt)
                script.write_bytes(b"two")
                self.assertIn("script.o", builder.build_session(cfg, script).rebuilt)
                self.assertEqual((first.script_obj.parent / "user_script.cpp").read_bytes(), b"two")
                first.script_obj.unlink()
                self.assertIn("script.o", builder.build_session(cfg, script).rebuilt)
                first.session_dll.unlink()
                self.assertEqual(builder.build_session(cfg, script).rebuilt, (first.session_dll.name,))
                (cfg.harness_dir / "base.cpp").write_bytes(b"new")
                self.assertEqual(builder.build_session(cfg, script).rebuilt,
                                 ("libagent_harness.a", first.session_dll.name))
                self.assertIn("script.o", builder.build_session(cfg, script, force_base=True).rebuilt)


class TestRuntimeConfigAndDoctor(unittest.TestCase):
    def test_example_config_has_no_local_paths(self):
        example = ROOT / "config" / "local.example.toml"
        self.assertTrue(example.is_file())
        text = example.read_text(encoding="utf-8")
        self.assertNotIn("E:/PVZ", text)
        self.assertNotIn("D:/llvm-mingw", text)
        self.assertNotIn("pvz_toolchain", text)

    def test_saves_copied_into_repo(self):
        saves_dir = ROOT / "data" / "saves"
        for name in EXPECTED_SAVE_FILES:
            path = saves_dir / name
            self.assertTrue(path.is_file(), f"Missing {path}")
            self.assertGreater(path.stat().st_size, 0, f"Empty {path}")

    def test_load_toml_and_env_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg_file = tmp_path / "local.toml"
            cfg_file.write_text(
                '[paths]\n'
                'game_dir = "C:/fake_game"\n'
                'llvm_mingw_dir = "C:/fake_llvm"\n',
                encoding="utf-8",
            )
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("AVZ_AGENT_GAME_DIR", None)
                os.environ.pop("AVZ_AGENT_LLVM_MINGW_DIR", None)
                os.environ.pop("AGENT_PVZ_GAME_DIR", None)
                os.environ.pop("AGENT_PVZ_LLVM_MINGW_DIR", None)
                cfg = load_runtime_config(root=ROOT, config_path=cfg_file)
                self.assertEqual(cfg.game_dir, Path("C:/fake_game"))
                self.assertEqual(cfg.llvm_mingw_dir, Path("C:/fake_llvm"))

            with patch.dict(
                os.environ,
                {"AGENT_PVZ_GAME_DIR": "C:/env_game"},
                clear=False,
            ):
                os.environ.pop("AVZ_AGENT_GAME_DIR", None)
                cfg = load_runtime_config(root=ROOT, config_path=cfg_file)
                self.assertEqual(cfg.game_dir, Path("C:/env_game"))

            with patch.dict(
                os.environ,
                {
                    "AVZ_AGENT_GAME_DIR": "C:/new_env_game",
                    "AGENT_PVZ_GAME_DIR": "C:/old_env_game",
                },
                clear=False,
            ):
                cfg = load_runtime_config(root=ROOT, config_path=cfg_file)
                self.assertEqual(cfg.game_dir, Path("C:/new_env_game"))

    def test_rejects_64bit_only_compiler_mocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_gpp = Path(tmp) / "g++.exe"
            fake_gpp.write_bytes(b"fake")

            def fake_probe(cmd, timeout=20):
                if "-dumpmachine" in cmd:
                    return 0, "x86_64-w64-mingw32", ""
                return 1, "", "sorry, unimplemented: 32-bit mode not compiled in"

            with patch("agents_vs_zombies.runtime.config._run_probe", side_effect=fake_probe):
                check = probe_compiler_32bit(fake_gpp, build_dir=Path(tmp))
            self.assertFalse(check.ok)
            self.assertIn("64-bit", check.detail)
            self.assertIn("x86_64-w64-mingw32", check.detail)

    @unittest.skipUnless(Path("D:/mingw64/bin/g++.exe").is_file(), "D:/mingw64/bin/g++.exe not installed")
    def test_rejects_real_mingw64_gpp(self):
        with tempfile.TemporaryDirectory() as tmp:
            check = probe_compiler_32bit(Path("D:/mingw64/bin/g++.exe"), build_dir=Path(tmp))
        self.assertFalse(check.ok)
        self.assertIn("64-bit", check.detail)

    def test_accepts_32bit_compiler_mocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_clang = Path(tmp) / "i686-w64-mingw32-clang++.exe"
            fake_clang.write_bytes(b"fake")

            def fake_probe(cmd, timeout=20):
                if "-dumpmachine" in cmd:
                    return 0, "i686-w64-mingw32", ""
                out_idx = cmd.index("-o") + 1
                Path(cmd[out_idx]).write_bytes(b"\x7fELF")
                return 0, "", ""

            with patch("agents_vs_zombies.runtime.config._run_probe", side_effect=fake_probe):
                check = probe_compiler_32bit(fake_clang, build_dir=Path(tmp))
            self.assertTrue(check.ok)
            self.assertIn("i686-w64-mingw32", check.detail)

    def test_doctor_rejects_spaces_in_game_dir_and_formats_plain_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            spaced_game = base / "PvZ With Spaces"
            spaced_game.mkdir()
            (spaced_game / "PlantsVsZombies.exe").write_bytes(b"exe")
            userdata = base / "userdata"
            userdata.mkdir()
            cfg = load_runtime_config(root=ROOT, compiler_override=base / "missing.exe")
            cfg = type(cfg)(
                **{
                    **cfg.__dict__,
                    "game_dir": spaced_game,
                    "userdata_dir": userdata,
                    "build_dir": base / "build",
                }
            )
            report = run_doctor(cfg, check_saves=True, check_sources=False)
            self.assertFalse(report.ok)
            by_name = {c.name: c for c in report.checks}
            self.assertFalse(by_name["game_launcher"].ok)
            self.assertIn("spaces", by_name["game_launcher"].detail)
            text = format_doctor_report(report)
            self.assertIn("[FAIL]", text)
            self.assertIn("[OK]", text)
            self.assertTrue(all(ord(ch) < 0x1F000 for ch in text))


class TestSaves(unittest.TestCase):
    def test_scene_slot_mapping_matches_gamemode(self):
        self.assertEqual(SCENE_SAVE_SPECS["DE"].slot, 11)
        self.assertEqual(SCENE_SAVE_SPECS["NE"].slot, 12)
        self.assertEqual(SCENE_SAVE_SPECS["PE"].slot, 13)
        self.assertEqual(SCENE_SAVE_SPECS["FE"].slot, 14)
        self.assertEqual(SCENE_SAVE_SPECS["RE"].slot, 15)
        self.assertEqual(SCENE_SAVE_SPECS["ME"].slot, 15)
        self.assertEqual(SCENE_SAVE_SPECS["PE"].game_mode, 13)

    def test_cold_backup_overwrite_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            saves_dir = base / "saves"
            userdata = base / "userdata"
            saves_dir.mkdir()
            userdata.mkdir()

            template = saves_dir / "PE_2022f_empty.dat"
            template.write_bytes(b"EMPTY_HIGH_FLAG_SAVE_V1")

            target = userdata / "game1_13.dat"
            target.write_bytes(b"ORIGINAL_USER_SAVE")

            # First stage creates .bak.orig
            res1 = stage_empty_save("PE", saves_dir, userdata)
            self.assertTrue(res1.backup_created)
            bak = backup_path_for(target)
            self.assertEqual(bak.name, f"game1_13.dat{BACKUP_SUFFIX}")
            self.assertEqual(bak.read_bytes(), b"ORIGINAL_USER_SAVE")
            self.assertEqual(target.read_bytes(), b"EMPTY_HIGH_FLAG_SAVE_V1")
            self.assertEqual(res1.bytes_written, len(b"EMPTY_HIGH_FLAG_SAVE_V1"))

            # Modify target and stage again; cold backup must NOT be overwritten
            target.write_bytes(b"MODIFIED_AFTER_RUN")
            template.write_bytes(b"EMPTY_HIGH_FLAG_SAVE_V2")
            res2 = stage_empty_save("PE", saves_dir, userdata)
            self.assertFalse(res2.backup_created)
            self.assertEqual(bak.read_bytes(), b"ORIGINAL_USER_SAVE")
            self.assertEqual(target.read_bytes(), b"EMPTY_HIGH_FLAG_SAVE_V2")

            # Restore recovers original user save
            restored_bak, restored_target, nbytes = restore_save("PE", userdata)
            self.assertEqual(restored_bak, bak)
            self.assertEqual(restored_target, target)
            self.assertEqual(nbytes, len(b"ORIGINAL_USER_SAVE"))
            self.assertEqual(target.read_bytes(), b"ORIGINAL_USER_SAVE")

    def test_restore_missing_backup_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                restore_save("PE", Path(tmp))


class TestRunnerAndCLI(unittest.TestCase):
    def test_cob_reset_cli_tristate_and_precedence(self):
        parser = build_parser()
        self.assertIsNone(parser.parse_args(["run"]).reset_cobs_each_round)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"TEMP": tmp}):
            root = Path(tmp)
            ws = init_workspace(root, "demo", PE24_CODE)
            local = root / "local.toml"
            local.write_text(f'[paths]\nbuild_dir = "{root.as_posix()}"\n', encoding="utf-8")
            cfg = root / "run.toml"

            def check(expected, *args):
                with self.subTest(args=args, expected=expected), redirect_stdout(StringIO()):
                    self.assertEqual(main(["run", "--workspace", str(ws), "--config", str(local),
                                           "--dry-run", *args]), 0)
                    data = json.loads((root / "session/run_config.json").read_text(encoding="utf-8"))
                    self.assertIs(data["reset_cobs_each_round"], expected)

            check(False)
            with (ws / "workspace.toml").open("a", encoding="utf-8") as f:
                f.write("\nreset_cobs_each_round = true\n")
            check(True)
            cfg.write_text("reset_cobs_each_round = false\n", encoding="utf-8")
            check(False, "--run-config", str(cfg))
            check(True, "--run-config", str(cfg), "--reset-cobs-each-round")
            cfg.write_text("reset_cobs_each_round = true\n", encoding="utf-8")
            check(False, "--run-config", str(cfg), "--no-reset-cobs-each-round")

    def test_round_start_console_telemetry(self):
        old = dict(event="round_start", round_index=1, cob_count=3, cobs_reset=0)
        line = _format_event_line(old)
        self.assertIn("cobs_reset=0", line)
        self.assertNotIn("cobs_reset_reason", line)
        for executed, changed, reason in [(True, 2, "initial_round"), (False, 0, "resume_save")]:
            event = dict(old, cobs_reset_executed=executed, cobs_reset=changed,
                         cobs_reset_reason=reason, cobs_reset_skipped=int(executed))
            line = _format_event_line(event)
            for key, value in event.items():
                if key != "event":
                    self.assertIn(f"{key}={value}", line)

    def test_build_run_config_from_pe24(self):
        lineup = parse_lineup(PE24_CODE)
        options = SessionOptions(
            script_path=Path("scripts/pe24_pure.cpp"),
            lineup_input=PE24_CODE,
            rounds=3,
            speed=5.0,
            unlimited_sun=True,
            auto_collect=True,
            zombie_mode="average",
            zombies=(0, 2, 16, 23, 32),
        )
        payload = build_run_config(
            lineup,
            options,
            telemetry_path=Path("C:/Temp/agent_pvz_build/session/telemetry.jsonl"),
        )
        self.assertEqual(payload["game_mode"], 13)
        self.assertEqual(payload["scene"], 2)
        self.assertEqual(payload["target_rounds"], 3)
        self.assertEqual(payload["game_speed"], 5.0)
        self.assertTrue(payload["unlimited_sun"])
        self.assertTrue(payload["auto_collect"])
        self.assertTrue(payload["background_running"])
        self.assertFalse(payload["reset_lineup_each_round"])
        self.assertFalse(options.reset_cobs_each_round)
        self.assertFalse(payload["reset_cobs_each_round"])
        self.assertTrue(payload["fail_on_core_loss"])
        self.assertEqual(payload["zombie_mode"], "average")
        self.assertEqual(payload["zombies"], [0, 2, 16, 23, 32])
        self.assertEqual(payload["telemetry_path"], "C:/Temp/agent_pvz_build/session/telemetry.jsonl")

        cells = payload["lineup_cells"]
        cobs = [c for c in cells if c["plant"] == 47]
        self.assertEqual(len(cobs), 24)
        # PE24_CODE contains 24 Cob Cannons (47) + 1 Twin Sunflower (41) at 3-9.
        expected_purple = sorted(
            [c["row"], c["col"]] for c in cells if c["plant"] in PURPLE_CARD_PLANTS
        )
        self.assertEqual(payload["fail_fast_cells"], expected_purple)
        self.assertEqual(len(payload["fail_fast_cells"]), 25)
        for cell in cells:
            self.assertIn(cell["row"], range(1, 7))
            self.assertIn(cell["col"], range(1, 10))
            for key in (
                "base",
                "base_im",
                "plant",
                "imitater",
                "wake",
                "pumpkin",
                "pumpkin_im",
                "coffee",
                "coffee_im",
                "ladder",
                "grave",
            ):
                self.assertIn(key, cell)
        # Ensure JSON is strictly ASCII-serializable
        encoded = json.dumps(payload, ensure_ascii=True)
        self.assertTrue(encoded.isascii())

    def test_parse_zombies_arg(self):
        self.assertEqual(parse_zombies_arg(None), ())
        self.assertEqual(parse_zombies_arg("0, 2, 16 23,32"), (0, 2, 16, 23, 32))
        with self.assertRaises(ValueError):
            parse_zombies_arg("33")

    def test_timeout_defaults_and_damage_rules(self):
        self.assertEqual(resolve_timeouts(3, 5, None, None), (735, 180))
        self.assertEqual(resolve_timeouts(1, 100, None, None), (300, 180))
        self.assertEqual(resolve_timeouts(1, 0.5, None, None), (1905, 360))
        self.assertEqual(resolve_timeouts(2, 1, 0, 0), (None, None))
        for args in ((-1, 0), (1, -2)):
            with self.assertRaises(ValueError):
                resolve_timeouts(1, 1, *args)
        for value in (True, -1, 1.5, "5", 0, 50):
            opts = SessionOptions(Path("s.cpp"), PE24_CODE, sampling_rules={"damage_merge_window_cs": value})
            if type(value) is int and value >= 0:
                data = build_run_config(parse_lineup(PE24_CODE), opts, telemetry_path=Path("t"))
                self.assertEqual(data["sampling_rules"], opts.sampling_rules)
            else:
                with self.assertRaises(ValueError):
                    build_run_config(parse_lineup(PE24_CODE), opts, telemetry_path=Path("t"))

    def test_signal_during_watch_flushes_and_restores_handlers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t"
            for sig in (signal.SIGTERM, getattr(signal, "SIGBREAK", signal.SIGTERM)):
                old = signal.getsignal(sig)
                path.write_bytes(b'{"event":"round_end"}\n{"event":"round_end"}')

                def interrupt(event):
                    signal.getsignal(sig)(sig, None)

                ends, _, count, timed_out, exited, _ = watch_telemetry(
                    path, target_rounds=2, timeout_sec=None, on_event=interrupt)
                self.assertEqual((len(ends), count, timed_out, exited), (2, 2, False, False))
                self.assertIs(signal.getsignal(sig), old)

    def test_timeout_reasons_and_activity_reset(self):
        from agents_vs_zombies.runtime import runner

        for total, reason in ((3, "会话总时长超时"), (0, "连续 2 秒未收到新遥测事件，疑似卡死")):
            with tempfile.TemporaryDirectory() as tmp:
                cfg = load_runtime_config(root=ROOT)
                cfg = type(cfg)(**{**cfg.__dict__, "build_dir": Path(tmp)})
                opts = SessionOptions(Path("s.cpp"), PE24_CODE, stage_save=False,
                                      timeout_sec=total, idle_timeout_sec=2, workspace_dir=Path(tmp))
                now = 0

                def tick(seconds):
                    nonlocal now
                    now += 1
                    if now == 2:
                        (Path(tmp) / "session/telemetry.jsonl").write_bytes(b'{"event":"session_start"}\n')

                with (patch.dict(os.environ, {"TEMP": tmp}), patch.object(runner, "release_stale_session_lock"),
                      patch.object(runner, "build_session"), patch.object(runner, "ProcessWatcher"),
                      patch.object(runner, "ensure_game_process", return_value=(1, False)),
                      patch.object(runner, "inject_session_dll") as inject,
                      patch.object(time, "monotonic", side_effect=lambda: now),
                      patch.object(time, "sleep", side_effect=tick)):
                    inject.return_value.returncode = 0
                    summary = run_session(cfg, opts, log=lambda _: None)
                self.assertTrue(summary.timed_out)
                self.assertEqual(now, total or 4)
                self.assertEqual(summary.timeout_reason, reason)
                self.assertIn(reason, summary.report_path.read_text(encoding="utf-8"))

    def test_watch_telemetry_session_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            telem = Path(tmp) / "telemetry.jsonl"
            events = [
                {"event": "session_start", "target_rounds": 3},
                {"event": "round_end", "round_index": 1, "result": "win", "waves_completed": 20, "flags_completed": 2},
                {"event": "round_end", "round_index": 2, "result": "win", "waves_completed": 20, "flags_completed": 2},
                {"event": "round_end", "round_index": 3, "result": "win", "waves_completed": 20, "flags_completed": 2},
                {
                    "event": "session_end",
                    "result": "win",
                    "rounds_completed": 3,
                    "target_rounds": 3,
                    "total_waves": 60,
                    "total_flags": 6,
                    "flags_before": 2022,
                    "flags_after": 2028,
                },
            ]
            telem.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
            round_ends, session_end, count, timed_out, process_exited, exit_code = watch_telemetry(
                telem,
                target_rounds=3,
                timeout_sec=2.0,
                poll_interval=0.01,
            )
            self.assertFalse(timed_out)
            self.assertFalse(process_exited)
            self.assertIsNone(exit_code)
            self.assertEqual(count, 5)
            self.assertEqual(len(round_ends), 3)
            self.assertIsNotNone(session_end)
            assert session_end is not None
            self.assertEqual(session_end["result"], "win")
            self.assertEqual(session_end["rounds_completed"], 3)

            summary = SessionSummary(
                config_path=Path(tmp) / "run_config.json",
                telemetry_path=telem,
                scene="PE",
                game_mode=13,
                target_rounds=3,
                rounds_completed=3,
                result="win",
                total_waves=60,
                total_flags=6,
                flags_before=2022,
                flags_after=2028,
                rounds_detail=tuple(round_ends),
                events_count=count,
            )
            self.assertTrue(summary.ok)
            rendered = format_session_summary(summary)
            self.assertIn("[PASS]", rendered)
            self.assertIn("rounds=3/3", rendered)
            self.assertTrue(all(ord(ch) < 0x1F000 for ch in rendered))

    def test_watch_telemetry_detects_process_exit_fast(self):
        with tempfile.TemporaryDirectory() as tmp:
            telem = Path(tmp) / "telemetry.jsonl"
            telem.write_text(
                json.dumps({"event": "session_start", "target_rounds": 3}) + "\n",
                encoding="utf-8",
            )
            proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.15)"])
            t0 = time.monotonic()
            with ProcessWatcher(proc.pid) as watcher:
                round_ends, session_end, count, timed_out, process_exited, exit_code = watch_telemetry(
                    telem,
                    target_rounds=3,
                    timeout_sec=10.0,
                    poll_interval=0.2,
                    process_watcher=watcher,
                )
            elapsed = time.monotonic() - t0
            proc.wait(timeout=2)
            self.assertFalse(timed_out)
            self.assertTrue(process_exited)
            self.assertIsNone(session_end)
            self.assertEqual(count, 1)
            self.assertEqual(round_ends, [])
            self.assertEqual(exit_code, 0)
            self.assertLess(elapsed, 1.0, f"Process exit detection too slow: {elapsed:.3f}s")

            summary = SessionSummary(
                config_path=Path(tmp) / "run_config.json",
                telemetry_path=telem,
                scene="PE",
                game_mode=13,
                target_rounds=3,
                rounds_completed=0,
                result="aborted",
                events_count=count,
                process_exited=True,
                exit_code=exit_code,
            )
            self.assertFalse(summary.ok)
            rendered = format_session_summary(summary)
            self.assertIn("aborted: game process exited unexpectedly (exit_code=0)", rendered)

    def test_watch_telemetry_detects_killed_process_and_flushes_final_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            telem = Path(tmp) / "telemetry.jsonl"
            telem.write_text(
                json.dumps({"event": "session_start"}) + "\n",
                encoding="utf-8",
            )
            alive_checks = [True, False]

            def fake_alive():
                if alive_checks:
                    state = alive_checks.pop(0)
                    if not state:
                        with telem.open("a", encoding="utf-8") as fh:
                            # Write without trailing newline to verify final flush handles it.
                            fh.write(json.dumps({"event": "round_end", "round_index": 1, "result": "aborted"}))
                    return state
                return False

            t0 = time.monotonic()
            round_ends, session_end, count, timed_out, process_exited, exit_code = watch_telemetry(
                telem,
                target_rounds=3,
                timeout_sec=10.0,
                poll_interval=0.2,
                is_alive_fn=fake_alive,
                exit_code_fn=lambda: 1,
            )
            elapsed = time.monotonic() - t0
            self.assertFalse(timed_out)
            self.assertTrue(process_exited)
            self.assertIsNone(session_end)
            self.assertEqual(exit_code, 1)
            self.assertEqual(count, 2)
            self.assertEqual(len(round_ends), 1)
            self.assertLess(elapsed, 1.0)

    def test_watch_telemetry_flushes_session_end_on_process_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            telem = Path(tmp) / "telemetry.jsonl"
            telem.write_text(
                json.dumps({"event": "session_start"}) + "\n",
                encoding="utf-8",
            )

            def fake_alive():
                with telem.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"event": "session_end", "result": "win", "rounds_completed": 3}) + "\n")
                return False

            round_ends, session_end, count, timed_out, process_exited, exit_code = watch_telemetry(
                telem,
                target_rounds=3,
                timeout_sec=10.0,
                poll_interval=0.2,
                is_alive_fn=fake_alive,
                exit_code_fn=lambda: 0,
            )
            self.assertFalse(timed_out)
            self.assertFalse(process_exited)
            self.assertIsNone(exit_code)
            self.assertIsNotNone(session_end)
            assert session_end is not None
            self.assertEqual(session_end["result"], "win")
            self.assertEqual(count, 2)

    @unittest.skipUnless(sys.platform == "win32", "Windows Toolhelp32 test")
    def test_find_process_pids_and_killed_exit_code(self):
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
        try:
            pids = find_process_pids(Path(sys.executable).name)
            self.assertIn(proc.pid, pids)
            with ProcessWatcher(proc.pid) as watcher:
                self.assertTrue(watcher.is_alive())
                proc.kill()
                proc.wait(timeout=2)
                t0 = time.monotonic()
                self.assertFalse(watcher.is_alive())
                self.assertLess(time.monotonic() - t0, 0.2)
                self.assertNotEqual(watcher.exit_code(), 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)

    def test_find_repo_root_and_worktree_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            outer = Path(tmp) / "outer"
            nested = outer / "sub" / "deep"
            nested.mkdir(parents=True)
            (outer / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
            self.assertEqual(find_repo_root(nested), outer.resolve())

            wt = outer / "worktree"
            wt_sub = wt / "src"
            wt_sub.mkdir(parents=True)
            (wt / ".git").write_text("gitdir: ../.git/worktrees/wt\n", encoding="utf-8")
            with self.assertRaises(FileNotFoundError):
                find_repo_root(wt_sub)

            (wt / "pyproject.toml").write_text("[project]\nname='wt'\n", encoding="utf-8")
            self.assertEqual(find_repo_root(wt_sub), wt.resolve())

    def test_cli_dry_run_and_existing_commands(self):
        parser = build_parser()
        for cmd in (
            ["deps", "status"],
            ["lineup", "decode", PE24_CODE],
            ["analyze", PE24_CODE],
            ["doctor", "--json"],
            ["run", "--script", "s.cpp", "--lineup", PE24_CODE, "--rounds", "3", "--dry-run"],
            ["run", "--script", "s.cpp", "--lineup", PE24_CODE, "--no-background", "--dry-run"],
        ):
            args = parser.parse_args(cmd)
            self.assertIsNotNone(args.handler)

        no_bg_args = parser.parse_args(
            ["run", "--script", "s.cpp", "--lineup", PE24_CODE, "--no-background", "--dry-run"]
        )
        self.assertTrue(no_bg_args.no_background)

        with tempfile.TemporaryDirectory() as tmp:
            temp_cfg = Path(tmp) / "local.toml"
            build_dir = Path(tmp) / "build"
            temp_cfg.write_text(
                f'[paths]\nbuild_dir = "{build_dir.as_posix()}"\n',
                encoding="utf-8",
            )
            fallback_dir = Path(tmp) / "temp_fb"
            with patch.dict(os.environ, {"TEMP": str(fallback_dir)}, clear=False):
                out = StringIO()
                with redirect_stdout(out):
                    rc = main(
                        [
                            "run",
                            "--config",
                            str(temp_cfg),
                            "--script",
                            "scripts/pe24_pure.cpp",
                            "--lineup",
                            PE24_CODE,
                            "--rounds",
                            "3",
                            "--dry-run",
                        ]
                    )
            self.assertEqual(rc, 0)
            cfg_path = build_dir / "session" / "run_config.json"
            fb_path = fallback_dir / "agent_pvz" / "run_config.json"
            self.assertTrue(cfg_path.is_file())
            self.assertTrue(fb_path.is_file())
            data = json.loads(cfg_path.read_text(encoding="ascii"))
            self.assertEqual(data["game_mode"], 13)
            self.assertEqual(len([c for c in data["lineup_cells"] if c["plant"] == 47]), 24)
            self.assertEqual(cfg_path.read_text(encoding="ascii"), fb_path.read_text(encoding="ascii"))

    def test_run_session_dry_run_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            build_dir = Path(tmp) / "build"
            cfg = load_runtime_config(root=ROOT)
            cfg = type(cfg)(**{**cfg.__dict__, "build_dir": build_dir})
            opts = SessionOptions(
                script_path=Path("scripts/pe24_pure.cpp"),
                lineup_input=PE24_CODE,
                dry_run=True,
            )
            with patch.dict(os.environ, {"TEMP": str(Path(tmp) / "fb")}, clear=False):
                summary = run_session(cfg, opts, log=lambda _msg: None)
            self.assertEqual(summary.result, "dry_run")
            self.assertTrue(summary.config_path.is_file())

    def test_release_stale_session_lock_terminates_locked_holder(self):
        with tempfile.TemporaryDirectory() as tmp:
            dll_path = Path(tmp) / "run_session.dll"
            dll_path.write_bytes(b"fake-dll")
            lock_states = iter([True, True, False])
            logs: list[str] = []
            with (
                patch("agents_vs_zombies.runtime.runner.find_process_pids", return_value=[4242]),
                patch("agents_vs_zombies.runtime.runner.process_has_module", return_value=True),
                patch("agents_vs_zombies.runtime.runner.is_file_locked", side_effect=lambda _p: next(lock_states)),
                patch("agents_vs_zombies.runtime.runner.terminate_process", return_value=True) as mock_term,
            ):
                terminated = release_stale_session_lock(
                    dll_path,
                    timeout_sec=1.0,
                    poll_interval=0.0,
                    log=logs.append,
                )
            self.assertEqual(terminated, [4242])
            mock_term.assert_called_once_with(4242, timeout_sec=1.0)
            self.assertTrue(
                any(
                    "Closing stale popcapgame1.exe (pid=4242) holding run_session.dll before rebuild" in line
                    for line in logs
                )
            )

    def test_release_stale_session_lock_noop_when_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            dll_path = Path(tmp) / "run_session.dll"
            logs: list[str] = []
            with (
                patch("agents_vs_zombies.runtime.runner.find_process_pids", return_value=[]),
                patch("agents_vs_zombies.runtime.runner.process_has_module") as mock_mod,
                patch("agents_vs_zombies.runtime.runner.is_file_locked", return_value=False),
                patch("agents_vs_zombies.runtime.runner.terminate_process") as mock_term,
            ):
                terminated = release_stale_session_lock(dll_path, log=logs.append)
            self.assertEqual(terminated, [])
            mock_mod.assert_not_called()
            mock_term.assert_not_called()
            self.assertEqual(logs, [])

    def test_release_stale_session_lock_keeps_unrelated_game_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            dll_path = Path(tmp) / "run_session.dll"
            with (
                patch("agents_vs_zombies.runtime.runner.find_process_pids", return_value=[9001]),
                patch("agents_vs_zombies.runtime.runner.process_has_module", return_value=False),
                patch("agents_vs_zombies.runtime.runner.is_file_locked", return_value=False),
                patch("agents_vs_zombies.runtime.runner.terminate_process") as mock_term,
            ):
                terminated = release_stale_session_lock(dll_path, log=lambda _m: None)
            self.assertEqual(terminated, [])
            mock_term.assert_not_called()

    def test_run_session_releases_stale_lock_before_stage_and_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            build_dir = base / "build"
            saves_dir = base / "saves"
            userdata_dir = base / "userdata"
            session_dir = build_dir / "session"
            saves_dir.mkdir()
            userdata_dir.mkdir()
            session_dir.mkdir(parents=True)
            stale_dll = session_dir / "run_session.dll"
            stale_dll.write_bytes(b"stale-dll")
            (saves_dir / "PE_2022f_empty.dat").write_bytes(b"SAVE")
            fake_injector = build_dir / "injector.exe"
            fake_injector.write_bytes(b"inj")

            cfg = load_runtime_config(root=ROOT)
            cfg = type(cfg)(
                **{
                    **cfg.__dict__,
                    "build_dir": build_dir,
                    "saves_dir": saves_dir,
                    "userdata_dir": userdata_dir,
                }
            )
            opts = SessionOptions(
                script_path=Path("scripts/pe24_pure.cpp"),
                lineup_input=PE24_CODE,
                rounds=1,
                stage_save=True,
                launch_if_needed=True,
                dry_run=False,
            )

            call_order: list[str] = []
            lock_state = {"locked": True}
            running_pids = {"pids": [1337]}

            def fake_find_pids(_name: str) -> list[int]:
                return list(running_pids["pids"])

            def fake_is_locked(path: Path) -> bool:
                return path == stale_dll and lock_state["locked"]

            def fake_terminate(pid: int, timeout_sec: float = 3.0) -> bool:
                call_order.append(f"terminate:{pid}")
                running_pids["pids"] = []
                lock_state["locked"] = False
                return True

            def fake_stage_empty_save(scene, s_dir, u_dir):
                call_order.append("stage_save")
                return stage_empty_save(scene, s_dir, u_dir)

            def fake_build_session(_cfg, _script, force_base=False):
                call_order.append("build_session")
                self.assertFalse(lock_state["locked"])
                return type(
                    "FakeArtifacts",
                    (),
                    {
                        "session_dll": stale_dll,
                        "injector_exe": fake_injector,
                        "rebuilt": ("session",),
                    },
                )()

            def fake_ensure_game(_cfg, run_config_path=None, log=print):
                call_order.append("ensure_game")
                return 2468, True

            def fake_inject(*_args, **_kwargs):
                call_order.append("inject")
                return subprocess.CompletedProcess(args=[], returncode=0, stdout="ok", stderr="")

            def fake_watch(*_args, **_kwargs):
                call_order.append("watch")
                return (
                    [{"round_index": 1, "result": "win", "waves_completed": 20, "flags_completed": 2}],
                    {"event": "session_end", "result": "win", "rounds_completed": 1, "total_waves": 20, "total_flags": 2},
                    2,
                    False,
                    False,
                    None,
                )

            class _DummyWatcher:
                def __init__(self, _pid: int) -> None:
                    pass

                def __enter__(self):
                    return self

                def __exit__(self, *_exc) -> None:
                    pass

                def is_alive(self) -> bool:
                    return True

            logs: list[str] = []
            with (
                patch.dict(os.environ, {"TEMP": str(base / "fb")}, clear=False),
                patch("agents_vs_zombies.runtime.runner.find_process_pids", side_effect=fake_find_pids),
                patch("agents_vs_zombies.runtime.runner.process_has_module", return_value=False),
                patch("agents_vs_zombies.runtime.runner.is_file_locked", side_effect=fake_is_locked),
                patch("agents_vs_zombies.runtime.runner.terminate_process", side_effect=fake_terminate),
                patch("agents_vs_zombies.runtime.runner.stage_empty_save", side_effect=fake_stage_empty_save),
                patch("agents_vs_zombies.runtime.runner.build_session", side_effect=fake_build_session),
                patch("agents_vs_zombies.runtime.runner.ensure_game_process", side_effect=fake_ensure_game),
                patch("agents_vs_zombies.runtime.runner.inject_session_dll", side_effect=fake_inject),
                patch("agents_vs_zombies.runtime.runner.watch_telemetry", side_effect=fake_watch),
                patch("agents_vs_zombies.runtime.runner.ProcessWatcher", _DummyWatcher),
            ):
                summary = run_session(cfg, opts, log=logs.append)

            self.assertTrue(summary.ok)
            self.assertEqual(
                call_order,
                ["terminate:1337", "stage_save", "build_session", "ensure_game", "inject", "watch"],
            )
            self.assertTrue(
                any("Closing stale popcapgame1.exe (pid=1337) holding run_session.dll before rebuild" in line for line in logs)
            )
            self.assertFalse(any("already running while staging" in line for line in logs))

    @unittest.skipUnless(sys.platform == "win32", "Windows file-lock check")
    def test_is_file_locked_detects_real_exclusive_handle(self):
        import ctypes
        from ctypes import wintypes

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "run_session.dll"
            target.write_bytes(b"dll")
            self.assertFalse(is_file_locked(target))

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateFileW.argtypes = [
                wintypes.LPCWSTR,
                wintypes.DWORD,
                wintypes.DWORD,
                ctypes.c_void_p,
                wintypes.DWORD,
                wintypes.DWORD,
                wintypes.HANDLE,
            ]
            k32.CreateFileW.restype = wintypes.HANDLE
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.restype = wintypes.BOOL

            GENERIC_READ = 0x80000000
            FILE_SHARE_READ = 0x00000001
            OPEN_EXISTING = 3
            FILE_ATTRIBUTE_NORMAL = 0x80
            handle = k32.CreateFileW(
                str(target),
                GENERIC_READ,
                FILE_SHARE_READ,
                None,
                OPEN_EXISTING,
                FILE_ATTRIBUTE_NORMAL,
                None,
            )
            self.assertNotEqual(handle, ctypes.c_void_p(-1).value)
            try:
                self.assertTrue(is_file_locked(target))
            finally:
                k32.CloseHandle(handle)
            self.assertFalse(is_file_locked(target))


class TestFailFastAndRunConfig(unittest.TestCase):
    def test_purple_card_defaults_and_cob_head_normalization(self):
        self.assertEqual(PURPLE_CARD_PLANTS, frozenset(range(40, 48)))
        # PE lineup with:
        # 1-1 Gatling(40), 1-2 TwinSun(41), 2-3 Gloom(42)+Pumpkin(30),
        # 3-1 Lily(16)+Cob(47) occupying 3-1 & 3-2,
        # 3-3 Lily(16)+Cattail(43), 4-1 WinterMelon(44),
        # 4-2 GoldMagnet(45), 5-1 Spikerock(46),
        # plus non-purple: 2-1 Umbrella(37), 3-4 empty Lily(16), 5-2 Pumpkin(30) only.
        raw = (
            "0,"
            "28 1 1 1 0,29 1 2 1 0,2a 2 3 1 0,1e 2 3 0 0,"
            "10 3 1 0 0,2f 3 1 1 0,"
            "10 3 3 0 0,2b 3 3 1 0,"
            "2c 4 1 1 0,2d 4 2 1 0,2e 5 1 1 0,"
            "25 2 1 1 0,10 3 4 0 0,1e 5 2 0 0"
        )
        lineup = parse_lineup(raw)
        defaults = resolve_fail_fast_cells(lineup)
        self.assertEqual(
            defaults,
            [[1, 1], [1, 2], [2, 3], [3, 1], [3, 3], [4, 1], [4, 2], [5, 1]],
        )
        # Adding cob head (3-2) normalizes to tail (3-1), deduplicating cleanly.
        # Removing cob head (3-2) removes tail (3-1).
        updated = resolve_fail_fast_cells(
            lineup,
            add_cells=[(2, 1), (3, 2), (2, 1)],
            remove_cells=[(3, 2), (4, 2)],
        )
        self.assertEqual(
            updated,
            [[1, 1], [1, 2], [2, 1], [2, 3], [3, 3], [4, 1], [5, 1]],
        )
        # Removing everything yields empty list [] (explicitly preserved in run_config.json).
        opts = SessionOptions(
            script_path=Path("s.cpp"),
            lineup_input=raw,
            fail_on_core_loss=False,
            fail_fast_remove=tuple(tuple(c) for c in defaults),
        )
        payload = build_run_config(lineup, opts, telemetry_path=Path("t.jsonl"))
        self.assertFalse(payload["fail_on_core_loss"])
        self.assertEqual(payload["fail_fast_cells"], [])
        # Out-of-range check on 5-row DE board.
        de_lineup = parse_lineup("2,2c 1 1 1 0")
        with self.assertRaises(ValueError):
            resolve_fail_fast_cells(de_lineup, add_cells=[(6, 1)])
        with self.assertRaises(ValueError):
            resolve_fail_fast_cells(de_lineup, remove_cells=[(1, 10)])

    def test_parse_cells_arg(self):
        self.assertEqual(parse_cells_arg(None), ())
        self.assertEqual(parse_cells_arg("  "), ())
        self.assertEqual(parse_cells_arg("2-3, 6-3;1-9 4-5"), ((2, 3), (6, 3), (1, 9), (4, 5)))
        self.assertEqual(parse_cells_arg([[2, 3], "6-3", (1, 2)]), ((2, 3), (6, 3), (1, 2)))
        for bad in ("0-1", "2,3", "abc", [True, 1], [[2, 3, 4]], 123, {"row": 1}):
            with self.assertRaises(ValueError):
                parse_cells_arg(bad)

    def test_summary_renders_core_loss_and_brains_eaten(self):
        detail = {
            "wave": 12,
            "clock": 435,
            "row": 3,
            "col": 6,
            "plant_type": 42,
            "cause": "eating",
            "attacker_type": 32,
            "attacker_wave": 11,
            "attacker_x": 450.0,
        }
        summary = SessionSummary(
            config_path=Path("cfg.json"),
            telemetry_path=Path("t.jsonl"),
            scene="PE",
            game_mode=13,
            target_rounds=3,
            rounds_completed=0,
            result="loss",
            loss_reason="core_lost",
            loss_detail=detail,
        )
        rendered = format_session_summary(summary)
        self.assertIn("战败：核心损坏早停（w12 / 435 cs 3-6 忧郁菇 啃食）", rendered)
        self.assertTrue(all(ord(ch) < 0x1F000 for ch in rendered))

        brains = SessionSummary(
            config_path=Path("cfg.json"),
            telemetry_path=Path("t.jsonl"),
            scene="PE",
            game_mode=13,
            target_rounds=3,
            rounds_completed=0,
            result="loss",
            loss_reason="brains_eaten",
            loss_detail={"wave": 5, "clock": 120},
        )
        self.assertIn("战败：僵尸进屋（w5 / 120 cs）", format_session_summary(brains))

    def test_example_run_config_is_valid_and_clean(self):
        example = ROOT / "config" / "run.example.toml"
        self.assertTrue(example.is_file())
        parsed = load_run_config_file(example)
        self.assertTrue(parsed["fail_on_core_loss"])
        self.assertEqual(parsed["rounds"], 3)
        self.assertEqual(parsed["initial_sun"], 8000)
        self.assertTrue(parsed["reset_card_cds_on_start"])
        self.assertFalse(parsed["reset_cobs_each_round"])
        text = example.read_text(encoding="utf-8")
        for forbidden in ("dev_notes", "corpus/wiki", "pe_kongzha6", "空炸六炮", "E:/PVZ", "D:/llvm-mingw"):
            self.assertNotIn(forbidden, text)
        self.assertTrue(all(ord(ch) < 0x1F000 for ch in text))

    def test_run_config_toml_json_and_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws_dir = init_workspace(base, "demo_ws", "0,2f 3 1 1 0,2a 2 3 1 0,25 2 1 1 0", rounds=4, speed=2.0)
            ws_toml = ws_dir / "workspace.toml"
            ws_toml.write_text(
                ws_toml.read_text(encoding="utf-8")
                + '\nunlimited_sun = true\n'
                + 'zombie_mode = "internal"\n'
                + 'zombies = "0,2"\n'
                + 'fail_on_core_loss = true\n'
                + 'fail_fast_add = ["2-1"]\n'
                + 'capture_incidents = true\n'
                + 'max_incidents = 7\n'
                + 'timeout = 900\n'
                + '\n[sampling_rules]\n'
                + 'merge_window_cs = 10\n'
                + '[sampling_rules.diagnostics]\n'
                + 'density_threshold = 20\n',
                encoding="utf-8",
            )
            cfg_dir = base / "configs"
            cfg_dir.mkdir()
            rules_file = cfg_dir / "rules.json"
            rules_file.write_text(
                json.dumps({"merge_window_cs": 8, "diagnostics": {"auto_rear_blacklist": False}}),
                encoding="utf-8",
            )
            script_file = cfg_dir / "custom.cpp"
            script_file.write_text("void AScript() {}\n", encoding="utf-8")

            # TOML run config referencing relative workspace, script, and sampling_rules path.
            run_toml = cfg_dir / "run.toml"
            run_toml.write_text(
                f'workspace = "../workspaces/demo_ws"\n'
                f'script = "custom.cpp"\n'
                f'rounds = 6\n'
                f'zombies = [0, 32]\n'
                f'fail_on_core_loss = false\n'
                f'fail_fast_remove = ["3-2"]\n'  # Cob head normalizes to 3-1
                f'max_incidents = 4\n'
                f'sampling_rules = "rules.json"\n',
                encoding="utf-8",
            )
            # JSON run config check.
            run_json = cfg_dir / "run.json"
            run_json.write_text(
                json.dumps({
                    "script": "custom.cpp",
                    "lineup": "0,2c 1 1 1 0",
                    "rounds": 2,
                    "speed": 4.5,
                    "zombies": "0, 16, 32",
                    "fail_fast_add": [[2, 3], "1-2"],
                    "sampling_rules": {"merge_window_cs": 3},
                }),
                encoding="utf-8",
            )
            loaded_json = load_run_config_file(run_json)
            self.assertEqual(loaded_json["script"], script_file.resolve())
            self.assertEqual(loaded_json["zombies"], (0, 16, 32))
            self.assertEqual(loaded_json["fail_fast_add"], ((2, 3), (1, 2)))

            # Unknown key and unsupported suffix fail loudly.
            bad_toml = cfg_dir / "bad.toml"
            bad_toml.write_text("unknown_flag = true\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_run_config_file(bad_toml)
            bad_ext = cfg_dir / "run.yaml"
            bad_ext.write_text("rounds: 1\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_run_config_file(bad_ext)

            # Precedence end-to-end via `main(["run", ... "--dry-run"])`.
            build_dir = base / "build"
            local_toml = base / "local.toml"
            local_toml.write_text(f'[paths]\nbuild_dir = "{build_dir.as_posix()}"\n', encoding="utf-8")
            with patch.dict(os.environ, {"TEMP": str(base / "fb")}, clear=False):
                out = StringIO()
                with redirect_stdout(out):
                    rc = main([
                        "run",
                        "--config", str(local_toml),
                        "--run-config", str(run_toml),
                        "--speed", "8",
                        "--max-incidents", "2",
                        "--dry-run",
                    ])
            self.assertEqual(rc, 0)
            data = json.loads((build_dir / "session" / "run_config.json").read_text(encoding="ascii"))
            # CLI > --run-config > workspace.toml > defaults
            self.assertEqual(data["target_rounds"], 6)         # from run.toml (> workspace 4)
            self.assertEqual(data["game_speed"], 8.0)         # from CLI (> workspace 2.0)
            self.assertTrue(data["unlimited_sun"])            # from workspace.toml (not clobbered by CLI)
            self.assertEqual(data["zombie_mode"], "internal") # from workspace.toml (not clobbered by CLI)
            self.assertEqual(data["zombies"], [0, 32])        # from run.toml (> workspace)
            self.assertFalse(data["fail_on_core_loss"])       # from run.toml (> default true)
            # Defaults: [2,3], [3,1]. workspace added [2,1]. run.toml removed cob head [3,2]->[3,1].
            self.assertEqual(data["fail_fast_cells"], [[2, 1], [2, 3]])
            rules = data["sampling_rules"]
            self.assertTrue(rules["capture_incidents"])       # from workspace.toml
            self.assertEqual(rules["max_incidents"], 2)       # from CLI (> run.toml 4 > workspace 7)
            self.assertEqual(rules["merge_window_cs"], 8)     # from run.toml rules.json (> workspace 10)
            self.assertEqual(rules["diagnostics"]["density_threshold"], 20)
            self.assertFalse(rules["diagnostics"]["auto_rear_blacklist"])

            # Explicit CLI empty overrides (--fail-fast-add "", --zombies "") clear config values.
            with patch.dict(os.environ, {"TEMP": str(base / "fb")}, clear=False):
                with redirect_stdout(StringIO()):
                    rc = main([
                        "run",
                        "--config", str(local_toml),
                        "--run-config", str(run_toml),
                        "--fail-fast-add", "",
                        "--zombies", "",
                        "--dry-run",
                    ])
            self.assertEqual(rc, 0)
            data2 = json.loads((build_dir / "session" / "run_config.json").read_text(encoding="ascii"))
            self.assertEqual(data2["zombies"], [])
            # Note: workspace fail_fast_add=[2-1] overridden to () by CLI "", run.toml remove=[3-2]->[3-1].
            self.assertEqual(data2["fail_fast_cells"], [[2, 3]])

            # Direct workspace load check for run_options.
            loaded_ws = load_workspace(ws_dir)
            self.assertEqual(loaded_ws.run_options["timeout"], 900.0)
            merged = merge_run_overrides(loaded_ws.run_options, {"timeout": 0.0})
            self.assertEqual(merged["timeout"], 0.0)

    def test_initial_sun_and_reset_card_cds_precedence(self):
        lineup = parse_lineup("0,2c 1 1 1 0")
        default_payload = build_run_config(
            lineup,
            SessionOptions(script_path=Path("s.cpp"), lineup_input="0,2c 1 1 1 0"),
            telemetry_path=Path("t.jsonl"),
        )
        self.assertEqual(default_payload["initial_sun"], 8000)
        self.assertTrue(default_payload["reset_card_cds_on_start"])

        zero_payload = build_run_config(
            lineup,
            SessionOptions(
                script_path=Path("s.cpp"),
                lineup_input="0,2c 1 1 1 0",
                initial_sun=0,
                reset_card_cds_on_start=False,
            ),
            telemetry_path=Path("t.jsonl"),
        )
        self.assertEqual(zero_payload["initial_sun"], 0)
        self.assertFalse(zero_payload["reset_card_cds_on_start"])

        neg_payload = build_run_config(
            lineup,
            SessionOptions(script_path=Path("s.cpp"), lineup_input="0,2c 1 1 1 0", initial_sun=-1),
            telemetry_path=Path("t.jsonl"),
        )
        self.assertIsNone(neg_payload["initial_sun"])

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws_dir = init_workspace(base, "sun_ws", "0,2c 1 1 1 0", rounds=1, speed=5.0)
            (ws_dir / "workspace.toml").write_text(
                (ws_dir / "workspace.toml").read_text(encoding="utf-8")
                + "initial_sun = 5000\nreset_card_cds_on_start = false\n",
                encoding="utf-8",
            )
            cfg_dir = base / "cfg"
            cfg_dir.mkdir()
            run_toml = cfg_dir / "keep_save.toml"
            run_toml.write_text(
                'workspace = "../workspaces/sun_ws"\ninitial_sun = -1\n',
                encoding="utf-8",
            )
            run_json = cfg_dir / "null_sun.json"
            run_json.write_text(
                json.dumps({
                    "workspace": "../workspaces/sun_ws",
                    "initial_sun": None,
                    "reset_card_cds_on_start": True,
                }),
                encoding="utf-8",
            )
            self.assertIsNone(load_run_config_file(run_toml)["initial_sun"])
            self.assertIsNone(load_run_config_file(run_json)["initial_sun"])
            self.assertTrue(load_run_config_file(run_json)["reset_card_cds_on_start"])

            bad_sun = cfg_dir / "bad_sun.toml"
            bad_sun.write_text("initial_sun = true\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_run_config_file(bad_sun)

            build_dir = base / "build"
            local_toml = base / "local.toml"
            local_toml.write_text(f'[paths]\nbuild_dir = "{build_dir.as_posix()}"\n', encoding="utf-8")

            # TOML initial_sun = -1 overrides workspace 5000 -> null in JSON; CLI --initial-sun 0 overrides to 0.
            with patch.dict(os.environ, {"TEMP": str(base / "fb")}, clear=False):
                with redirect_stdout(StringIO()):
                    rc = main([
                        "run", "--config", str(local_toml), "--run-config", str(run_toml), "--dry-run",
                    ])
            self.assertEqual(rc, 0)
            out1 = json.loads((build_dir / "session" / "run_config.json").read_text(encoding="ascii"))
            self.assertIsNone(out1["initial_sun"])
            self.assertFalse(out1["reset_card_cds_on_start"])

            with patch.dict(os.environ, {"TEMP": str(base / "fb")}, clear=False):
                with redirect_stdout(StringIO()):
                    rc = main([
                        "run", "--config", str(local_toml), "--run-config", str(run_json),
                        "--initial-sun", "0", "--no-reset-card-cds-on-start", "--dry-run",
                    ])
            self.assertEqual(rc, 0)
            out2 = json.loads((build_dir / "session" / "run_config.json").read_text(encoding="ascii"))
            self.assertEqual(out2["initial_sun"], 0)
            self.assertFalse(out2["reset_card_cds_on_start"])


if __name__ == "__main__":
    unittest.main()

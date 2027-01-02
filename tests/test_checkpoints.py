"""Offline save staging, CLI, and cross-round checkpoint archives."""

from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from io import StringIO
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agents_vs_zombies.cli import build_parser, main
from agents_vs_zombies.parser import parse_lineup
from agents_vs_zombies.runtime import (
    SessionOptions, SessionSummary, build_run_config, load_runtime_config, run_session, stage_save_file,
)
from agents_vs_zombies.runtime import runner
from agents_vs_zombies.runtime.workspace import (
    archive_run, init_workspace, load_run_config_file, load_workspace, normalize_run_overrides,
)


LINEUP = "LI43bJyUlNTYBS00RdPXWnxsNHHS3FlXRbJUVHQGQ8pW"


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, {"TEMP": tmp.name}))
        self.ws = init_workspace(self.root, "中文 工作区", LINEUP, rounds=4)
        self.save = self.ws / "复现.dat"
        self.save.write_bytes(b"wave14\x00\xff")
        self.userdata = self.root / "userdata"
        self.userdata.mkdir()
        self.config = replace(load_runtime_config(root=ROOT), build_dir=self.root, userdata_dir=self.userdata)
        self.opts = SessionOptions(self.ws / "script.cpp", LINEUP, workspace_dir=self.ws, rounds=4)

    def test_stage_save_atomic_and_cold_backup(self):
        target = self.userdata / "game2_15.dat"
        target.write_bytes(b"original")
        first = stage_save_file(self.save, "PE", self.userdata, slot=15, profile_id=2)
        self.assertTrue(first.backup_created)
        self.assertEqual(first.bytes_written, self.save.stat().st_size)
        self.assertEqual(target.read_bytes(), self.save.read_bytes())
        self.save.write_bytes(b"new")
        second = stage_save_file(self.save, "PE", self.userdata, slot=15, profile_id=2)
        self.assertFalse(second.backup_created)
        self.assertEqual(second.backup_path.read_bytes(), b"original")
        self.assertEqual(target.read_bytes(), b"new")
        with patch("shutil.copy2", side_effect=lambda src, dst: dst.write_bytes(b"x")):
            with self.assertRaisesRegex(RuntimeError, "size mismatch"):
                stage_save_file(self.save, "PE", self.userdata, slot=15, profile_id=2)
        self.assertEqual(target.read_bytes(), b"new")
        self.assertEqual(list(self.userdata.glob("*.tmp")), [])

    def test_bad_save_before_staging_or_launch(self):
        for path, error in [(self.ws / "missing.dat", FileNotFoundError), (self.ws / "script.cpp", ValueError),
                            (self.save, ValueError)]:
            self.save.write_bytes(b"")
            with self.subTest(path=path), self.assertRaises(error):
                stage_save_file(path, "PE", self.userdata)
            with self.assertRaises(error):
                run_session(self.config, replace(self.opts, resume_save=path, dry_run=True))
        self.assertFalse(any(self.userdata.iterdir()))

    def test_resume_guard_and_conflict_warning(self):
        for cobs in (False, True):
            for lineup in (False, True):
                with self.subTest(cobs=cobs, lineup=lineup):
                    opts = replace(self.opts, resume_save=self.save, dry_run=True,
                                   reset_cobs_each_round=cobs, reset_lineup_each_round=lineup)
                    lines = []
                    summary = run_session(self.config, opts, log=lines.append)
                    data = json.loads(summary.config_path.read_text(encoding="ascii"))
                    self.assertTrue(data["resume_save_mode"])
                    self.assertEqual(data["target_rounds"], 4)
                    warnings = [line for line in lines if line.startswith("[WARN]")]
                    self.assertEqual(len(warnings), int(cobs or lineup))
                    if warnings:
                        self.assertIn("--resume-save protects all rounds", warnings[0])
                        self.assertTrue(warnings[0].isascii())
                        for key, requested in (("reset_cobs_each_round", cobs), ("reset_lineup_each_round", lineup)):
                            self.assertIs(data[key], requested)
                            self.assertEqual(key in warnings[0], requested)

    def test_resume_stages_source_before_build(self):
        options = replace(self.opts, resume_save=str(self.save))
        with (patch.object(runner, "release_stale_session_lock"),
              patch.object(runner, "is_process_running", return_value=False),
              patch.object(runner, "build_session", side_effect=RuntimeError("stop before launching")),
              self.assertRaisesRegex(RuntimeError, "stop before launching")):
            run_session(self.config, options, log=lambda s: None)
        self.assertEqual((self.userdata / "game1_13.dat").read_bytes(), self.save.read_bytes())
        self.assertFalse(any((self.root / "session/checkpoints").iterdir()))

    def test_config_validation_and_defaults(self):
        def payload(path=Path("session/telemetry.jsonl"), **kwargs):
            return build_run_config(parse_lineup(LINEUP), replace(self.opts, **kwargs), telemetry_path=path)

        data = payload()
        self.assertEqual((data["checkpoint_mode"], data["checkpoint_window"]), ("on_loss", 5))
        self.assertFalse(data["resume_save_mode"])
        self.assertEqual(data["checkpoints_dir"], "session/checkpoints")
        self.assertEqual(payload(checkpoint_window=0)["checkpoints_dir"], "")
        self.assertEqual(payload(checkpoint_mode="off")["checkpoints_dir"], "")
        for kwargs in (dict(checkpoint_mode="sometimes"), dict(checkpoint_window=-1),
                       dict(checkpoint_window=True), dict(checkpoint_window=1.5),
                       dict(checkpoint_window=2**31), dict(resume_save="bad.txt")):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    normalize_run_overrides(kwargs, base_dir=self.ws)
                with self.assertRaises(ValueError):
                    payload(**kwargs)
        with self.assertRaisesRegex(ValueError, "ASCII"):
            payload(self.ws / "telemetry.jsonl")
        with self.assertRaisesRegex(ValueError, "stage_save"):
            payload(resume_save=self.save, stage_save=False)
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            build_parser().parse_args(["run", "--checkpoint-mode", "bad"])

    def test_workspace_config_cli_precedence_and_ascii_json(self):
        with (self.ws / "workspace.toml").open("a", encoding="utf-8") as f:
            f.write('checkpoint_mode = "off"\ncheckpoint_window = 2\nresume_save = "复现.dat"\n')
        ws = load_workspace(self.ws)
        self.assertEqual(ws.run_options["resume_save"], self.save.resolve())
        cfg = self.root / "run.toml"
        cfg.write_text('checkpoint_mode = "always"\ncheckpoint_window = 3\nresume_save = "other.dat"\n',
                       encoding="utf-8")
        self.assertEqual(load_run_config_file(cfg)["resume_save"], (self.root / "other.dat").resolve())
        local = self.root / "local.toml"
        local.write_text(f'[paths]\nbuild_dir = "{self.root.as_posix()}"\n', encoding="utf-8")
        with redirect_stdout(StringIO()):
            rc = main(["run", "--workspace", str(self.ws), "--config", str(local),
                       "--run-config", str(cfg), "--checkpoint-window", "7",
                       "--checkpoint-mode", "on_loss", "--resume-save", str(self.save), "--dry-run"])
        self.assertEqual(rc, 0)
        raw = (self.root / "session/run_config.json").read_text(encoding="ascii")
        data = json.loads(raw)
        self.assertEqual((data["checkpoint_mode"], data["checkpoint_window"]), ("on_loss", 7))
        self.assertTrue(data["resume_save_mode"])
        self.assertEqual(data["target_rounds"], 4)
        self.assertTrue(data["checkpoints_dir"].isascii())
        self.assertNotIn(self.save.name, raw)
        self.assertFalse(Path(data["checkpoints_dir"]).exists())

    def simulate(self, result, **changes):
        opts = replace(self.opts, **changes)

        def execute(config, options, lineup, path, telemetry, log):
            payload = json.loads(path.read_text(encoding="ascii"))
            events = []
            if opts.checkpoint_mode == "off" or opts.checkpoint_window == 0:
                self.assertEqual(payload["checkpoints_dir"], "")
            else:
                temp = Path(payload["checkpoints_dir"])
                self.assertEqual(temp.parent, path.parent / "checkpoints")
                self.assertTrue(temp.name.startswith("run_") and temp.is_dir())
                for index, wave in [(1, 18), (1, 19), (1, 20), (2, 1), (2, 2), (2, 3)]:
                    name = f"r{index}_w{wave}.dat"
                    if wave != 18:  # Evicted by the harness
                        (temp / name).write_bytes(bytes(wave))
                    events.append(dict(event="checkpoint", round_index=index, wave=wave, file=name,
                                       game_clock=wave * 10, sun=321, cob_count=2))
            events.append(dict(event="round_end", round_index=2, result=result))
            telemetry.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
            return SessionSummary(path, telemetry, "PE", 13, opts.rounds, 1, result, events_count=len(events))

        with patch.object(runner, "_execute_session", side_effect=execute):
            summary = run_session(self.config, opts, log=lambda s: None)
        self.assertEqual(list((self.root / "session/checkpoints").glob("run_*")), [])
        return summary

    def test_archive_modes_and_report(self):
        for mode, window, result, keep in [
            ("off", 5, "loss", False), ("always", 0, "win", False),
            ("on_loss", 5, "win", False), ("on_loss", 5, "loss", True),
            ("always", 5, "win", True), ("always", 5, "aborted", True),
        ]:
            with self.subTest(mode=mode, window=window, result=result):
                summary = self.simulate(result, checkpoint_mode=mode, checkpoint_window=window)
                report = summary.report_path.read_text(encoding="utf-8")
                dest = summary.report_path.parent / "checkpoints"
                self.assertEqual(dest.exists(), keep)
                self.assertEqual(summary.checkpoints_dir, dest if keep else None)
                self.assertEqual("## 复现快照" in report, keep)
                if not keep:
                    continue
                rows = json.loads((dest / "manifest.json").read_bytes())
                expected = ["r1_w19.dat", "r1_w20.dat", "r2_w1.dat", "r2_w2.dat", "r2_w3.dat"]
                self.assertEqual([r["file"] for r in rows], expected)
                self.assertNotIn("r1_w18.dat", report)
                self.assertEqual([report.index(n) for n in expected], sorted(report.index(n) for n in expected))
                self.assertIn(f"--resume-save '{(dest / expected[-1]).resolve()}'", report)
                self.assertIn("avz-agent run --workspace", report)
                for row in rows:
                    self.assertEqual((dest / row["file"]).read_bytes(), bytes(row["wave"]))
                    self.assertEqual(row["bytes"], row["wave"])
                self.assertEqual(rows[-1], dict(file=expected[-1], round_index=2, wave=3, bytes=3,
                                                game_clock=30, sun=321, cob_count=2))

    def test_report_command_dry_run_with_gbk_console(self):
        with (self.ws / "workspace.toml").open("a", encoding="utf-8") as f:
            f.write("stage_save = false\n")
        summary = self.simulate("loss", stage_save=False)
        lines = summary.report_path.read_text(encoding="utf-8").splitlines()
        command = next(line for line in lines if line.startswith("avz-agent run "))
        args = shlex.split(command)[1:]
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONIOENCODING="gbk",
                   AVZ_AGENT_BUILD_DIR=str(self.root))
        proc = subprocess.run([sys.executable, "-m", "agents_vs_zombies", *args, "--dry-run"],
                              cwd=ROOT, env=env, capture_output=True, encoding="utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(summary.config_path.read_text(encoding="ascii"))
        self.assertTrue(data["resume_save_mode"])
        self.assertEqual(data["target_rounds"], 4)

    def test_archive_copy_failure_keeps_originals(self):
        source = self.root / "pending"
        source.mkdir()
        path = source / "r1_w10.dat"
        path.write_bytes(b"intact")
        config = self.root / "run_config.json"
        config.write_bytes(b"{}")
        telemetry = self.root / "telemetry.jsonl"
        telemetry.touch()
        with (patch("agents_vs_zombies.runtime.workspace._atomic_copy_with_size_check",
                    side_effect=RuntimeError("size mismatch")),
              self.assertRaisesRegex(RuntimeError, "size mismatch")):
            archive_run(self.ws, config, telemetry, "", checkpoints_dir=source)
        self.assertEqual(path.read_bytes(), b"intact")

    def test_standalone_archive_and_torn_event(self):
        summary = self.simulate("loss", workspace_dir=None)
        report = summary.report_path.read_text(encoding="utf-8")
        self.assertIn("--script", report)
        self.assertTrue((summary.checkpoints_dir / "manifest.json").is_file())
        latest = (self.root / "session/battle_report.md").read_text(encoding="utf-8")
        self.assertIn(f"runs/{summary.report_path.parent.name}/checkpoints/r2_w3.dat", latest)
        source = self.root / "partial"
        source.mkdir()
        (source / "r2_w4.dat").write_bytes(b"partial log")
        summary.telemetry_path.write_bytes(b'{"event":"checkpoint","wave":')
        archive = archive_run(self.ws, summary.config_path, summary.telemetry_path, "", checkpoints_dir=source)
        record, = json.loads((archive / "checkpoints/manifest.json").read_bytes())
        self.assertEqual((record["round_index"], record["wave"], record["sun"]), (2, 4, None))
        self.assertFalse(source.exists())

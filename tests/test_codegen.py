"""Offline script contracts and optional real 32-bit AvZ2 syntax checks."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agents_vs_zombies.cli import main
from agents_vs_zombies.compiler import WavePlan, check_plan, generate_avz2_script
from agents_vs_zombies.parser import encode_lineup_code
from agents_vs_zombies.parser.lineup import COB
from agents_vs_zombies.runtime.config import load_runtime_config
from agents_vs_zombies.runtime.script_check import check_script_file, check_script_text


def example(name, fmt="pvzt"):
    return WavePlan.from_text((ROOT / "examples" / f"{name}.{fmt}").read_text(encoding="utf-8-sig"))


def plan(lineup, ops, *, slots="", wave=1):
    header = f"lineup: {lineup}\nlen: 2000\nzombies: none\n"
    if slots:
        header += f"slots: {slots}\n"
    return WavePlan.from_pvzt(header + f"w{wave}\n{ops}\n")


def night(scene="1"):
    if scene == "5":
        scene += ",21 1 8 0 0,21 3 8 0 0,21 2 7 0 0,21 5 7 0 0"
    return plan(scene, "I 50 @ 1 8\nN 60 @ 3 8\nJ 120 @ 2 7\nA 130 @ 5 7")


def roof(scene="4"):
    return plan(scene + ",2f 1 1 0 0,2f 2 7 0 0", "PP 600 @ 25 8.5\nN 500 @ 5 7")


def over_budget():
    return plan("0", """C 0 @ 1 1
C:sun_shroom 20 @ 1 2
C:lily 40 @ 3 2
C:pot 60 @ 2 2
W 80 @ 1 3
C:tall_nut 100 @ 1 4
A 120 @ 1 5
N 400 @ 1 6
J 160 @ 1 7
I 1300 @ 1 8""")


class CodegenTests(unittest.TestCase):
    def assert_clean(self, text):
        result = check_script_text(text)
        self.assertEqual((result.p0_count, result.p1_count), (0, 0), result.findings)
        self.assertIn("#include <avz.h>", text)
        self.assertIn("void AScript()", text)
        self.assertIn("// TODO:", text)
        self.assertEqual(text.encode("gbk").decode("gbk"), text)
        for token in ("dsl/", "AEnterGame", "ASetReloadMode", "ABackToMain", "ASetZombies",
                      "ASetGameSpeed", "AWriteMemory", "MRef<", str(ROOT), str(Path.home())):
            self.assertNotIn(token, text)
        self.assertNotRegex(text, r"[a-zA-Z]:[\\/]|#line\b")

    def generate(self, source, **kwargs):
        text = generate_avz2_script(source, **kwargs)
        self.assert_clean(text)
        return text

    def cli(self, *args, status=0):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["gen-script", *map(str, args)])
        self.assertEqual(code, status, err.getvalue())
        if status:
            self.assertFalse(out.getvalue())
            self.assertTrue(err.getvalue())
            return err.getvalue()
        self.assertFalse(err.getvalue())
        if "--output" in args:
            self.assertFalse(out.getvalue())
            text = Path(args[args.index("--output") + 1]).read_bytes().decode("utf-8")
        else:
            text = out.getvalue()
        self.assert_clean(text)
        return text

    def test_examples_round_trip_and_roster(self):
        for name in ("pe10", "pe24"):
            with self.subTest(name=name):
                source = example(name)
                text = self.generate(source)
                self.assertEqual(text, self.generate(example(name, "json")))
                self.assertIn(encode_lineup_code(source.lineup), text)
                self.assertIn("check-plan: P0=0", text)
                self.assertIn("aCobManager.SetList(kCobs);", text)
                self.assertIn("aCobManager.GetRecoverList()", text)
                self.assertIn("aCobManager.Fire(drop.row, drop.col)", text)
                roster = text.split("kCobs = {")[1].split("};")[0]
                self.assertEqual(re.findall(r"\{(\d+), (\d+)\}", roster),
                                 [(str(r), str(c)) for r, c, cell in source.lineup.items()
                                  if cell.plant == COB])
                self.assertIn("for (int wave : {9, 19})", text)
                self.assertNotRegex(text, r"for \(int wave : \{\d+\}\)")
                if name == "pe10":
                    self.assertIn("ATime(wave, 177)", text)
                    self.assertIn("SafeFire({{2, 8.2f}, {5, 8.2f}});", text)
                    self.assertIn("ATime(10, 500)", text)
                    self.assertIn("if (ANowWave() == 10 && AIsSeedUsable(ACHERRY_BOMB))", text)
                    self.assertIn("ATime(20, -198)", text)
                    self.assertIn("SafePoolPlant(AICE_SHROOM, 3, 8)", text)
                    self.assertIn("HasCleanupThreat(true)", text)
                    self.assertNotIn("aIceFiller", text)
                else:
                    self.assertIn("ATime(20, -155)", text)
                    self.assertIn("SafeFire({{4, 7.5875f}});", text)
                    self.assertIn("SafeFire({{2, 8.8f}, {5, 8.8f}, {2, 8.8f}, {5, 8.8f}});", text)
                    self.assertIn("ATime(wave, -3)", text)
                    self.assertIn("SafeWakeStoredIce(4, 9);", text)
                    self.assertIn("AGetPlantPtr(row, col, AICE_SHROOM) != nullptr", text)
                    self.assertIn("HasCleanupThreat(false)", text)
                    self.assertNotIn("SafePlant(", text)

    def test_night_direct(self):
        for scene in ("1", "3", "5"):
            text = self.generate(night(scene))
            for time in (-50, -40, 20, 30):
                self.assertIn(f"ATime(1, {time})", text)
            for name in ("AICE_SHROOM", "ADOOM_SHROOM", "ACHERRY_BOMB", "AJALAPENO"):
                self.assertIn(name, text)
            for name in ("ACOFFEE_BEAN", "aIceFiller", "SafeFire", "CountReadyCobs"):
                self.assertNotIn(name, text)

    def test_roof_fifo_in_effect_order_and_native_delay(self):
        for scene in ("4", "5"):
            source = roof(scene)
            report = check_plan(source)
            self.assertEqual(report.cob_timeline[0]["cob"], (2, 7))
            with patch("agents_vs_zombies.compiler.codegen.check_plan", side_effect=AssertionError):
                text = self.generate(source, report=report)
            self.assertIn("aCobManager.RoofFire(drop.row, drop.col)", text)
            self.assertIn("ATime(1, 213)", text)
            self.assertIn("tail col 1, launch 241 cs", text)
            self.assertIn("tail col 7, launch 227 cs", text)
            self.assertIn("SafeFire({{2, 8.5f}, {5, 8.5f}})", text)
            self.assertIn("ATime(1, 202)" if scene == "4" else "ATime(1, 400)", text)
            self.assert_support(text, "AFLOWER_POT")
            report.cob_timeline.pop()
            with self.assertRaisesRegex(ValueError, "FIFO"):
                generate_avz2_script(source, report=report)

    def assert_support(self, text, base):
        self.assertIn(f"AGetPlantPtr(row, col, {base}) == nullptr", text)
        check = text.index(f"AAsm::GetPlantRejectType({base}, row - 1, col - 1) == AAsm::NIL")
        self.assertLess(check, text.index(f"ACard({base}, row, col)"))

    def test_support_selection(self):
        self.assert_support(self.generate(plan("0", "N 600 @ 3 8")), "ALILY_PAD")
        for board, base in (("0,10 3 8 0 0", "ALILY_PAD"), ("4,21 3 8 0 0", "AFLOWER_POT")):
            text = self.generate(plan(board, "A 200 @ 3 8"))
            self.assertNotIn(base, text)
        text = self.generate(plan("0", "C:lily 20 @ 3 8\nC:pot 30 @ 1 8"))
        self.assert_support(text, "ALILY_PAD")
        self.assert_support(text, "AFLOWER_POT")

    def test_unpositioned_ice(self):
        text = self.generate(plan("0,e 2 4 0 0,e 1 5 1 0", "CORAL* 100", slots="ice=2"))
        self.assertIn("ASelectCards({AICE_SHROOM, AM_ICE_SHROOM, ACOFFEE_BEAN});", text)
        self.assertIn("kIceSlots = {\n    {2, 4},\n};", text)
        self.assertIn("aIceFiller.Start(kIceSlots);", text)
        self.assertIn("aIceFiller.Coffee();", text)
        self.assertIn("ATime(1, -198)", text)
        self.assertNotIn("SafeWakeStoredIce", text)
        direct = self.generate(plan("2,2f 1 1 0 0", "I 310"))
        self.assertIn("SafePlant(AICE_SHROOM, 1, 3)", direct)
        self.assertIn("ATime(1, 12)", direct)

    def test_fodder_window_and_shovel(self):
        text = self.generate(plan("0", "C 500~620 @ 25 8\nX:tall_nut 700 @ 1 8", slots="puff=2"))
        self.assertIn("ASelectCards({APUFF_SHROOM, AM_PUFF_SHROOM});", text)
        self.assertIn("? AM_PUFF_SHROOM : static_cast<APlantType>(card)", text)
        for time in (500, 620, 700):
            self.assertIn(f"ATime(1, {time})", text)
        for row in (2, 5):
            self.assertIn(f"ARemovePlant({row}, 8, std::vector<int>{{APUFF_SHROOM}});", text)
        self.assertIn("ARemovePlant(1, 8, std::vector<int>{ATALL_NUT});", text)
        self.assertNotIn("HasGiantInRow", text)
        conditional = self.generate(plan("2", "C! 500 @ 2 8"))
        self.assertIn("if (HasGiantInRow(2))", conditional)

    def test_same_time_mixed_shots_cleanup_and_targets(self):
        board = encode_lineup_code(example("pe10").lineup)
        for targets in ("", "[ADIGGER_ZOMBIE]", "[digger]"):
            text = self.generate(plan(board, f"P 500 @ 2 8\nE{targets} 500 @ 5 9\nP 505 @ 3 8"))
            self.assertIn("ASelectCards({});", text)
            self.assertEqual(text.count("ATime(1, 127)"), 1)
            self.assertIn("SafeFire({{2, 8.0f}, {3, 8.0f}});", text)
            ignore = "false" if targets else "true"
            self.assertIn(f"if (HasCleanupThreat({ignore})) {{\n            SafeFire({{{{5, 9.0f}}}});", text)
            self.assertIn("ABUNGEE_ZOMBIE", text)
            self.assertIn("ADIGGER_ZOMBIE", text)

    def test_budget(self):
        with self.assertRaisesRegex(ValueError, "10"):
            generate_avz2_script(over_budget(), allow_errors=True)
        with self.assertRaisesRegex(ValueError, "imitater"):
            generate_avz2_script(plan("2", "I 200 @ 2 3\nA 600 @ 3 2", slots="ice=2 cherry=2"))
        self.assertIn("ASelectCards({AICE_SHROOM, AM_ICE_SHROOM, ACOFFEE_BEAN});",
                      self.generate(plan("2", "I 200 @ 2 3", slots="ice=2 cherry=2")))

    def test_gate_and_cli_errors(self):
        broken = plan("0", "P 300 @ 3 8\nC 100 @ 1 1\nC 200 @ 2 1")
        with self.assertRaisesRegex(ValueError, "P0.*CARD_CD.*NO_COB"):
            generate_avz2_script(broken)
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "plan.json"
            output = Path(tmp) / "script.cpp"
            source.write_text(json.dumps(broken.to_dict()), encoding="utf-8")
            self.assertIn("NO_COB", self.cli(source, "--output", output, status=1))
            self.assertFalse(output.exists())
            self.assertEqual(self.cli(source, "--allow-errors"), self.generate(broken, allow_errors=True))
            source.write_text(json.dumps(over_budget().to_dict()), encoding="utf-8")
            self.assertIn("10", self.cli(source, "--allow-errors", status=2))
            source.write_text("invalid", encoding="utf-8")
            self.cli(source, status=2)
            self.cli(output, status=2)

    def test_cli_stdout_file_override_and_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "计划.pvzt"
            output = Path(tmp) / "结果" / "策略.cpp"
            source.write_bytes((ROOT / "examples/pe10.pvzt").read_bytes())
            saved = source.read_bytes()
            stdout = self.cli(source)
            self.assertEqual(stdout, self.cli(ROOT / "examples/pe10.json", "--output", output))
            self.assertEqual(output.read_bytes(), stdout.encode("utf-8"))
            self.assertIn("overwrite", self.cli(source, "--output", source, status=2))
            self.assertEqual(source.read_bytes(), saved)
            self.cli(source, "--output", tmp, status=2)
            source.write_text("len: 800\nw1\nP 550 @ 2 8\n", encoding="utf-8")
            self.assertIn("10 cobs", self.cli(source, "--lineup", encode_lineup_code(example("pe10").lineup)))

    def test_real_i686_clang(self):
        config = load_runtime_config()
        inc = config.avz_dir / "inc"
        if not config.compiler or not config.compiler.is_file() or not (inc / "avz.h").is_file():
            self.skipTest("32-bit Clang or AvZ2 headers unavailable")
        cases = {"pe10": example("pe10"), "pe24": example("pe24"), "night": night(), "roof": roof(),
                 "stored": plan("2,e 1 4 0 0", "I* 300\nC! 500~620 @ 25 8", slots="puff=2")}
        with tempfile.TemporaryDirectory() as tmp:
            for name, source in cases.items():
                with self.subTest(name=name):
                    path = Path(tmp) / f"{name}.cpp"
                    path.write_text(self.generate(source), encoding="utf-8")
                    report = check_script_file(path, compile_check=True)
                    self.assertTrue(report.compile_checked, report.compile_skipped_reason)
                    self.assertFalse(report.findings, report.findings)
                    strict = subprocess.run(
                        [config.compiler, "-m32", "-std=c++20", "-fexperimental-library",
                         "-fsyntax-only", "-Wall", "-Werror", "-I", inc, path],
                        capture_output=True, encoding="utf-8", errors="replace", timeout=60,
                    )
                    self.assertEqual(strict.returncode, 0, strict.stderr)
                    self.assertFalse(strict.stderr.strip(), strict.stderr)


if __name__ == "__main__":
    unittest.main()

"""Offline unit tests for AvZ2 static script safety checks and check-script CLI."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agents_vs_zombies.cli import main
from agents_vs_zombies.runtime.script_check import (
    _run_clang_syntax_check,
    check_script_file,
    check_script_text,
    format_script_check_zh,
    parse_clang_diagnostics,
    run_static_checks,
    strip_comments_and_strings,
)


class TestCommentAndStringStripping(unittest.TestCase):
    def test_preserves_lines_and_masks_comments_and_strings(self):
        src = (
            "// AvZ:: SetTime(1, 0) pao_operator\n"
            'const char* s = "Card(1, 2) AEnterGame()";\n'
            "/* ice_filler\n"
            "   plant_fixer Shovel(1, 2) */\n"
            'const char* r = R"raw(AEnterGame(); AvZ::)raw";\n'
            "void AScript() { ACard(APUFF_SHROOM, 1, 1); }\n"
        )
        stripped = strip_comments_and_strings(src)
        self.assertEqual(src.count("\n"), stripped.count("\n"))
        self.assertNotIn("AvZ::", stripped)
        self.assertNotIn("SetTime", stripped)
        self.assertNotIn("Card(1, 2)", stripped)
        self.assertNotIn("Shovel(", stripped)
        self.assertNotIn("AEnterGame", stripped)
        self.assertIn("ACard(APUFF_SHROOM, 1, 1);", stripped)
        # Ensure false positives inside comments/strings yield zero findings.
        self.assertEqual(run_static_checks(src), [])


class TestStaticChecks(unittest.TestCase):
    def test_select_cards_over_10_is_p0(self):
        src = """
        void AScript() {
            ASelectCards({
                AICE_SHROOM, AM_ICE_SHROOM, ACOFFEE_BEAN, ADOOM_SHROOM,
                ALILY_PAD, ACHERYY_BOMB, AJALAPENO, ABLOVER,
                APUFF_SHROOM, ASUN_SHROOM, APUMPKIN
            });
        }
        """
        findings = run_static_checks(src)
        rules = {(f.level, f.rule) for f in findings}
        self.assertIn(("P0", "card_count_exceeded"), rules)

    def test_select_cards_multiple_imitaters_is_p0(self):
        src = """
        void AScript() {
            ASelectCards({
                AICE_SHROOM, AM_ICE_SHROOM, ACOFFEE_BEAN,
                APUFF_SHROOM, AM_PUFF_SHROOM, ALILY_PAD
            });
        }
        """
        findings = run_static_checks(src)
        rules = {(f.level, f.rule) for f in findings}
        self.assertIn(("P0", "multiple_imitaters"), rules)

    def test_select_cards_duplicate_non_imitater_is_p1(self):
        src = """
        void AScript() {
            ASelectCards({AICE_SHROOM, ACOFFEE_BEAN, AICE_SHROOM});
        }
        """
        findings = run_static_checks(src)
        rules = {(f.level, f.rule) for f in findings}
        self.assertIn(("P1", "duplicate_card"), rules)

    def test_remove_plant_single_brace_overload_trap(self):
        bad = "void AScript() { ARemovePlant(4, 8, {ALILY_PAD}); }\n"
        good_vec = "void AScript() { ARemovePlant(4, 8, std::vector<int>{ALILY_PAD}); }\n"
        good_two = "void AScript() { ARemovePlant(5, 6, {APUFF_SHROOM, ASUN_SHROOM}); }\n"
        good_int = "void AScript() { ARemovePlant(4, 8, ALILY_PAD); }\n"

        bad_findings = run_static_checks(bad)
        self.assertEqual([(f.level, f.rule) for f in bad_findings], [("P1", "remove_plant_single_brace")])
        self.assertEqual(run_static_checks(good_vec), [])
        self.assertEqual(run_static_checks(good_two), [])
        self.assertEqual(run_static_checks(good_int), [])

    def test_harness_decoupling_calls_are_p1(self):
        src = """
        void AScript() {
            AEnterGame(1);
            ASetReloadMode(AReloadMode::MAIN_UI);
            ABackToMain(false);
        }
        """
        findings = run_static_checks(src)
        self.assertEqual(len(findings), 3)
        self.assertTrue(all(f.level == "P1" and f.rule == "harness_decoupling" for f in findings))

    def test_avz1_legacy_api_leaks_are_p0(self):
        src = """
        void Script() {
            AvZ::SetTime(1, 0);
            pao_operator.pao(2, 9);
            ice_filler.coffee();
            plant_fixer.start(APUMPKIN);
            Card(AICE_SHROOM, 1, 1);
            Shovel(1, 1);
        }
        """
        findings = run_static_checks(src)
        p0_rules = [f.rule for f in findings if f.level == "P0"]
        # AvZ:: + SetTime( + pao_operator + ice_filler + plant_fixer + Card( + Shovel(
        self.assertEqual(len(p0_rules), 7)
        self.assertTrue(all(rule == "avz1_legacy_api" for rule in p0_rules))

    def test_avz2_api_not_flagged_as_avz1(self):
        src = """
        void AScript() {
            AConnect(ATime(1, 0), [] {
                ACard(APUFF_SHROOM, 1, 1);
                obj.Card(1, 2);
                foo::Shovel(1, 2);
            });
            aIceFiller.Coffee();
            aPlantFixer.Start(APUMPKIN, {{3, 9}}, 1200);
        }
        """
        self.assertEqual(run_static_checks(src), [])

    def test_resume_initializers_in_wave_one_negative_connections(self):
        src = """void AScript() {
    AConnect(ATime(1, -599), [] {
        aCobManager.AutoSetList();
        if (ready()) { aIceFiller.Start({{4, 9}}); }
    });
    Connect(1, -599, [] { aCobManager.SetList(cobs); });
    AConnect(ATime(1, - 300), [] { aIceFiller . Start(slots); });
}"""
        report = check_script_text(src)
        self.assertTrue(report.ok)
        self.assertEqual([f.line for f in report.findings], [3, 4, 6, 7])
        for finding in report.findings:
            self.assertEqual((finding.level, finding.rule), ("P1", "resume_init_in_w1_connect"))
            self.assertIn("--resume-save", finding.message)
            self.assertIn("ASelectCards", finding.message)
            self.assertEqual(finding.snippet, src.splitlines()[finding.line - 1].strip())

    def test_resume_init_ignores_top_level_and_other_connections(self):
        src = """void AScript() {
    ASelectCards({AICE_SHROOM, ACOFFEE_BEAN});
    aIceFiller.Start(slots);
    auto init = [] { aCobManager.AutoSetList(); };
    if (ANowWave() > 1) init();
    else AConnect(ATime(1, -599), init);
    AConnect(ATime(1, -599), [] {
        // aCobManager.SetList(cobs);
        log("aIceFiller.Start(slots)");
        AConnect(ATime(3, -300), [] { aCobManager.AutoSetList(); });
    });
    aCobManager.SetList(cobs);
    AConnect(ATime(1, 0), [] { aIceFiller.Start(slots); });
    Connect(11, -599, [] { aCobManager.AutoSetList(); });
}"""
        self.assertEqual(run_static_checks(src), [])

    def test_pre_flag_countdown_contexts(self):
        src = """void AScript() {
    for (int w : {9, 19}) {
        AConnect(ATime(w, 3600), [w] {
            if (ANowWave() != w || mainObj->RefreshCountdown() <= 200) return;
        });
    }
    AConnect(ATime(9, 877), [] { if (obj->RefreshCountdown() < 200) return; });
    AConnect(ATime(19, 877), [] { if (obj->RefreshCountdown()<=200) return; });
    if (ANowWave() == 9 || ANowWave() == 19)
        if (obj->RefreshCountdown() <= 200) return;
    if (ANowWave() != 19 || obj->RefreshCountdown() < 200) return;
}"""
        report = check_script_text(src)
        self.assertTrue(report.ok)
        self.assertEqual([f.line for f in report.findings], [4, 7, 8, 10, 11])
        for finding in report.findings:
            self.assertEqual((finding.level, finding.rule), ("P1", "flag_prewave_refresh_countdown"))
            self.assertIn("HugeWaveCountdown() > 0", finding.message)
            self.assertEqual(finding.col, src.splitlines()[finding.line - 1].index("RefreshCountdown") + 1)

    def test_pre_flag_context_does_not_leak_into_regular_waves(self):
        src = """void AScript() {
    for (int w : {9, 19}) {
        AConnect(ATime(w, 3600), [w] {
            if (ANowWave() != w || obj->HugeWaveCountdown() > 0) return;
            // obj->RefreshCountdown() <= 200
            log("RefreshCountdown() < 200");
        });
        AConnect(ATime(10, 405), [] { if (obj->RefreshCountdown() <= 200) return; });
    }
    AConnect(ATime(19, 500), [] { if (obj->RefreshCountdown() <= 2000) return; });
    AConnect(ATime(9, 500), [] { if (obj->RefreshCountdown() <= 200 + delta) return; });
    AConnect(ATime(8, 500), [] { if (obj->RefreshCountdown() <= 200) return; });
    if (ANowWave() != 9 && ANowWave() != 19 && obj->RefreshCountdown() <= 200) return;
    if (ANowWave() == 9) { run(); }
    if (obj->RefreshCountdown() < 200) return;
}"""
        self.assertEqual(run_static_checks(src), [])

    def test_pool_reject_type_advisory(self):
        bad_doom = """
        void f(int r, int c) {
            if (AAsm::GetPlantRejectType(ADOOM_SHROOM, r - 1, c - 1) == AAsm::NIL) {
                ACard(ADOOM_SHROOM, r, c);
            }
        }
        """
        bad_pool_lit = """
        void f() {
            if (AAsm::GetPlantRejectType(ACHERRY_BOMB, 2, 8) == AAsm::NIL) {
                ACard(ACHERRY_BOMB, 3, 9);
            }
        }
        """
        good_with_pad = """
        void f(int r, int c) {
            bool hasPad = (AGetPlantPtr(r, c, ALILY_PAD) != nullptr);
            if (hasPad && AAsm::GetPlantRejectType(ADOOM_SHROOM, r - 1, c - 1) == AAsm::NIL) {
                ACard(ADOOM_SHROOM, r, c);
            }
        }
        """
        good_land_row = """
        void f() {
            if (AAsm::GetPlantRejectType(ACHERRY_BOMB, 4, 8) == AAsm::NIL) {
                ACard(ACHERRY_BOMB, 5, 9);
            }
        }
        """
        self.assertEqual([(f.level, f.rule) for f in run_static_checks(bad_doom)], [("P1", "pool_reject_type_pad")])
        self.assertEqual([(f.level, f.rule) for f in run_static_checks(bad_pool_lit)], [("P1", "pool_reject_type_pad")])
        self.assertEqual(run_static_checks(good_with_pad), [])
        self.assertEqual(run_static_checks(good_land_row), [])

    def test_anti_bloat_p2_advisories(self):
        repeated_scans = "\n".join(
            f"void f{i}() {{ for (auto&& z : aAliveZombieFilter) {{ (void)z; }} }}"
            for i in range(6)
        )
        findings = run_static_checks(repeated_scans)
        self.assertEqual([(f.level, f.rule) for f in findings], [("P2", "repeated_zombie_scan")])

        many_coroutines = "\n".join(
            f"void g{i}() {{ ACoLaunch([]() -> ACoroutine {{ co_return; }}); }}"
            for i in range(6)
        )
        findings = run_static_checks(many_coroutines)
        self.assertEqual([(f.level, f.rule) for f in findings], [("P2", "excessive_coroutines")])

        single_cob_wait = """
        ACoroutine EndingCleanup() {
            co_await [] {
                if (ANowWave() != 20) {
                    return true;
                }
                return CountReadyCobs() >= 2;
            };
        }
        """
        self.assertEqual(run_static_checks(single_cob_wait), [])

        multi_cob_wait = single_cob_wait + """
        ACoroutine WaitWave11() {
            co_await [] { return ANowWave() != 11 || CountReadyCobs() >= 2; };
        }
        """
        findings = run_static_checks(multi_cob_wait)
        self.assertEqual([(f.level, f.rule) for f in findings], [("P2", "cob_wait_coroutine")])

        bloated = "\n".join(f"constexpr int kV{i} = {i};" for i in range(605))
        findings = run_static_checks(bloated)
        self.assertEqual([(f.level, f.rule) for f in findings], [("P2", "script_bloat")])

        # Comments and blank lines should not trigger script_bloat or repeated_zombie_scan.
        comments_only = "\n".join("// aAliveZombieFilter ACoLaunch co_await CountReadyCobs()" for _ in range(700))
        self.assertEqual(run_static_checks(comments_only), [])

    def test_excessive_coroutines_dedup_and_branch_max(self):
        # Same named coroutine launched via multiple forms counts once.
        dedup_named = """
        void AScript() {
            ACoLaunch(EndingCleanup);
            ACoLaunch(&EndingCleanup);
            ACoLaunch(EndingCleanup, 9);
            ACoLaunch([] { return EndingCleanup(9, true, 3); });
            ACoLaunch([&] { return EndingCleanup(19, true, 3); });
            ACoLaunch([](int w) -> ACoroutine { return EndingCleanup(w, false, 4); });
            ACoLaunch(EndingCleanup);
        }
        """
        self.assertEqual(run_static_checks(dedup_named), [])

        # Distinct named coroutines > 5 still trigger P2.
        distinct_named = "\n".join(
            f"void g{i}() {{ ACoLaunch(Cleanup{i}); }}"
            for i in range(6)
        )
        findings = run_static_checks(distinct_named)
        self.assertEqual([(f.level, f.rule) for f in findings], [("P2", "excessive_coroutines")])

        # Mutually exclusive if / else if / else anonymous lambdas take max, not sum.
        exclusive_branches = """
        void AScript(int mode) {
            if (mode == 1) {
                ACoLaunch([]() -> ACoroutine { co_return; });
                ACoLaunch([]() -> ACoroutine { co_return; });
                ACoLaunch([]() -> ACoroutine { co_return; });
            } else if (mode == 2) {
                ACoLaunch([]() -> ACoroutine { co_return; });
                ACoLaunch([]() -> ACoroutine { co_return; });
                ACoLaunch([]() -> ACoroutine { co_return; });
                ACoLaunch([]() -> ACoroutine { co_return; });
            } else {
                ACoLaunch([]() -> ACoroutine { co_return; });
                ACoLaunch([]() -> ACoroutine { co_return; });
                ACoLaunch([]() -> ACoroutine { co_return; });
            }
        }
        """
        self.assertEqual(run_static_checks(exclusive_branches), [])

        # Separate if/else chains still sum their branch maxima (> 5 triggers P2).
        stacked_chains = """
        void AScript(int a, int b) {
            if (a == 1) {
                ACoLaunch([]() -> ACoroutine { co_return; });
                ACoLaunch([]() -> ACoroutine { co_return; });
                ACoLaunch([]() -> ACoroutine { co_return; });
            } else {
                ACoLaunch([]() -> ACoroutine { co_return; });
            }
            if (b == 1) {
                ACoLaunch([]() -> ACoroutine { co_return; });
                ACoLaunch([]() -> ACoroutine { co_return; });
                ACoLaunch([]() -> ACoroutine { co_return; });
            } else {
                ACoLaunch([]() -> ACoroutine { co_return; });
            }
        }
        """
        findings = run_static_checks(stacked_chains)
        self.assertEqual([(f.level, f.rule) for f in findings], [("P2", "excessive_coroutines")])

        # Unbraced nested if/else if/else also deduplicates mutually exclusive branches.
        unbraced = """
        void AScript(int x) {
            if (x == 1) ACoLaunch([]() -> ACoroutine { co_return; });
            else if (x == 2) ACoLaunch([]() -> ACoroutine { co_return; });
            else if (x == 3) ACoLaunch([]() -> ACoroutine { co_return; });
            else if (x == 4) ACoLaunch([]() -> ACoroutine { co_return; });
            else if (x == 5) ACoLaunch([]() -> ACoroutine { co_return; });
            else ACoLaunch([]() -> ACoroutine { co_return; });
        }
        """
        self.assertEqual(run_static_checks(unbraced), [])

    def test_co_await_coroutine_call_interception(self):
        bad = """
        ACoroutine Outer() {
            co_await SomeCoroutine();
            co_await ns::RepairCob(3, 5);
        }
        """
        report = check_script_text(bad)
        self.assertFalse(report.ok)
        self.assertEqual([(f.level, f.rule) for f in report.findings], [
            ("P0", "co_await_coroutine_call"),
            ("P0", "co_await_coroutine_call"),
        ])
        self.assertEqual([f.line for f in report.findings], [3, 4])
        for f in report.findings:
            self.assertIn("ACoLaunch", f.message)

        good = """
        ACoroutine ValidAwaits(bool cond) {
            co_await 100;
            co_await [=] { return cond; };
            co_await ADelay(50);
            co_await ATime(2, 100);
            co_await AUntil(500);
            co_await ANowDelayTime(100);
            co_await AWaitUntil(500);
            co_await ARelativeTime(100);
            co_await ATimeOffset(1, 0);
            co_await std::suspend_always();
            co_await std::suspend_never();
            co_await std::suspend_always{};
            co_await myPredicate;
            co_await (ANowWave() == 9);
            co_await GetDelay() + 50;
            // co_await CommentedCoroutine();
        }
        """
        self.assertEqual(run_static_checks(good), [])

    def test_pre_flag_cleanup_loop_guard_advisory(self):
        bad = """void AScript() {
    AConnect(ATime(9, 877), []() -> ACoroutine {
        while (ANowWave() == 9) {
            co_await 100;
        }
    });
    for (int w : {9, 19}) {
        AConnect(ATime(w, 877), [w]() -> ACoroutine {
            while (ANowWave() == w) {
                co_await 100;
            }
        });
    }
    AConnect(ATime(19, 877), []() -> ACoroutine {
        while (HasThreat()) {
            co_await 601;
        }
    });
}"""
        report = check_script_text(bad)
        self.assertTrue(report.ok)
        self.assertEqual([f.line for f in report.findings], [3, 9, 15])
        for finding in report.findings:
            self.assertEqual((finding.level, finding.rule), ("P2", "flag_prewave_cleanup_guard"))
            self.assertIn("HugeWaveCountdown() > 0", finding.message)
            self.assertNotIn("RefreshCountdown()", finding.message)

        good = """void AScript() {
    AConnect(ATime(9, 877), []() -> ACoroutine {
        while (ANowWave() == 9 && obj->HugeWaveCountdown() == 0) {
            co_await 100;
        }
    });
    for (int w : {9, 19}) {
        AConnect(ATime(w, 877), [w]() -> ACoroutine {
            while (ANowWave() == w) {
                if (obj->HugeWaveCountdown() > 0) co_return;
                co_await 100;
            }
        });
    }
    AConnect(ATime(9, 500), [] {
        int i = 0;
        while (i < 3) { ++i; }
    });
    AConnect(ATime(8, 877), []() -> ACoroutine {
        while (ANowWave() == 8) {
            co_await 100;
        }
    });
    do {
        if (obj->HugeWaveCountdown() > 0) break;
        co_await 100;
    } while (ANowWave() == 19);
}"""
        self.assertEqual(run_static_checks(good), [])

    def test_real_repo_scripts_have_zero_findings(self):
        for rel in ("scripts/pe10_classic_pure.cpp", "scripts/pe24_pure.cpp"):
            path = ROOT / rel
            if not path.is_file():
                continue
            report = check_script_file(path, compile_check=False)
            self.assertEqual(report.p0_count, 0, f"{rel}: {report.findings}")
            self.assertEqual(report.p1_count, 0, f"{rel}: {report.findings}")
            self.assertEqual(report.p2_count, 0, f"{rel}: {report.findings}")


class TestClangIntegrationAndCLI(unittest.TestCase):
    def test_extension_include_keeps_local_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inc = root / "avz" / "inc"
            inc.mkdir(parents=True)
            (inc / "avz.h").touch()
            ext = root / "cpp" / "ext"
            cfg = MagicMock(repo_root=root, avz_dir=inc.parent, compiler=Path(sys.executable),
                            llvm_mingw_dir=None, build_dir=root)
            with (patch("agents_vs_zombies.runtime.script_check.load_runtime_config", return_value=cfg),
                  patch("agents_vs_zombies.runtime.script_check.subprocess.run") as run):
                run.return_value.returncode = 0
                run.return_value.stdout = ""
                run.return_value.stderr = (
                    f"{ext / 'probe.hpp'}:2:1: warning: extension warning\n"
                    f"{ext / 'avz_time_queue.h'}:3:1: warning: comparison [-Wsign-compare]\n"
                    f"{inc / 'avz_time_queue.h'}:3:1: warning: comparison [-Wsign-compare]\n"
                )
                checked, _, findings = _run_clang_syntax_check(Path(__file__))
                self.assertTrue(checked)
                self.assertEqual(run.call_args.args[0][-5:-1], ["-I", str(inc), "-I", str(ext)])
                self.assertEqual([f.rule for f in findings], ["clang_warning", "clang_warning"])

    def test_parse_clang_filters_time_queue_sign_compare(self):
        stderr = (
            "In file included from E:\\repo\\scripts\\test.cpp:1:\n"
            "E:\\repo\\external\\AsmVsZombies\\inc/avz_time_queue.h:155:26: warning: "
            "comparison of integers of different signs: 'int' and 'size_type' [-Wsign-compare]\n"
            "E:\\repo\\external\\AsmVsZombies\\inc/avz_time_queue.h:174:26: warning: "
            "comparison of integers of different signs: 'int' and 'size_type' [-Wsign-compare]\n"
            "C:\\temp\\user_script.cpp:12:5: error: use of undeclared identifier 'AFoo'\n"
            "C:\\temp\\user_script.cpp:15:9: warning: unused variable 'x' [-Wunused-variable]\n"
            "2 warnings and 1 error generated.\n"
        )
        findings = parse_clang_diagnostics(
            stderr,
            script_label="my_script.cpp",
            staged_path=Path(r"C:\temp\user_script.cpp"),
            avz_inc_dir=Path(r"E:\repo\external\AsmVsZombies\inc"),
        )
        self.assertEqual(len(findings), 2)
        self.assertEqual(findings[0].level, "P0")
        self.assertEqual(findings[0].rule, "clang_error")
        self.assertEqual(findings[0].line, 12)
        self.assertIn("my_script.cpp", findings[0].message)
        self.assertEqual(findings[1].level, "P2")
        self.assertEqual(findings[1].rule, "clang_warning")
        self.assertEqual(findings[1].line, 15)

    def test_graceful_skip_when_compiler_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "ok.cpp"
            script.write_text("#include <avz.h>\nvoid AScript() {}\n", encoding="utf-8")
            fake_cfg = MagicMock()
            fake_cfg.compiler = None
            fake_cfg.avz_dir = Path(tmp) / "no_avz"
            fake_cfg.build_dir = Path(tmp)
            fake_cfg.llvm_mingw_dir = None
            with patch("agents_vs_zombies.runtime.script_check.load_runtime_config", return_value=fake_cfg):
                report = check_script_file(script, compile_check=True)
            self.assertTrue(report.ok)
            self.assertFalse(report.compile_checked)
            self.assertEqual(report.p2_count, 1)
            self.assertEqual(report.findings[0].rule, "clang_skipped")

    def test_cli_exit_codes_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "good.cpp"
            good.write_text("void AScript() { ASelectCards({AICE_SHROOM, AM_ICE_SHROOM}); }\n", encoding="utf-8")
            bad = Path(tmp) / "bad.cpp"
            bad.write_text("void AScript() { ASelectCards({AM_ICE_SHROOM, AM_PUFF_SHROOM}); }\n", encoding="utf-8")

            buf = StringIO()
            with redirect_stdout(buf):
                rc = main(["check-script", str(good), "--no-compile"])
            self.assertEqual(rc, 0)
            self.assertIn("通过", buf.getvalue())

            buf = StringIO()
            with redirect_stdout(buf):
                rc = main(["check-script", str(bad), "--no-compile", "--json"])
            self.assertEqual(rc, 1)
            data = json.loads(buf.getvalue())
            self.assertFalse(data["ok"])
            self.assertEqual(data["counts"]["P0"], 1)

            err_buf = StringIO()
            with redirect_stderr(err_buf):
                rc = main(["check-script", str(Path(tmp) / "missing.cpp"), "--no-compile"])
            self.assertEqual(rc, 2)

            text = format_script_check_zh(check_script_file(good, compile_check=False))
            self.assertNotIn("✓", text)
            self.assertNotIn("✗", text)


if __name__ == "__main__":
    unittest.main()

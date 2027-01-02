// Decoupled static AvZ2 harness for Agent-PvZ-endless.
// Hooks execute before/after user AScript() via AvZ2 ordered state hooks:
//   - AOrderedAfterInjectHook<-10000>
//   - AOrderedBeforeScriptHook<-10000>
//   - AOrderedEnterFightHook<-10000>
//   - AOrderedBeforeTickHook<-10000>
//   - AOrderedAfterTickHook<10000>
//   - AOrderedExitFightHook<10000>
// License: GPL-3.0 (see cpp/LICENSE).

#include "harness_config.h"
#include "checkpoints.h"
#include "cob_init.h"
#include "json_mini.h"
#include "pvz_lineup_ops.h"
#include "telemetry.h"

#include "avz.h"

#include <Windows.h>
#include <algorithm>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

namespace agent_pvz {
namespace {

// LawnApp offsets verified in external/PlantsVsZombies-decompilation/LawnApp.h:59,75,104.
// TitleScreen::mLoadingThreadComplete verified in Lawn/Widget/TitleScreen.h:40.
// Values in ConstEnums.h:103-109: BOARDRESULT_NONE=0, WON=1, LOST=2.
constexpr uintptr_t kOffTitleScreen = 0x76c;
constexpr uintptr_t kOffLoadingZombiesDone = 0x800;
constexpr uintptr_t kOffTitleLoadingComplete = 0xa1;
constexpr uintptr_t kOffBoardResult = 0x888;
constexpr int kBoardResultLost = 2;
constexpr int kEnterGameFirstRetryTick = 30;
constexpr int kEnterGameRetryInterval = 50;
constexpr int kEnterGameMaxRetries = 10;

struct HarnessState {
    RunConfig cfg;
    std::deque<CheckpointEntry> checkpoints;
    bool config_valid = false;
    RoundSetup setup{};
    RoundInitialization initialization;
    bool session_started = false;
    bool session_ended = false;
    bool bg_patch_applied = false;
    bool title_advance_requested = false;
    bool enter_game_requested = false;
    bool pending_return_to_main = false;
    bool shutdown_after_return = false;
    std::string pending_session_result = "aborted";

    int round_index = 0;           // 1-based index of active round
    int rounds_completed = 0;      // rounds finished in this session
    int total_waves = 0;
    int total_flags = 0;
    int initial_completed_rounds = 0;
    int last_completed_rounds = 0;

    bool round_active = false;
    bool lineup_placed_this_round = false;
    bool zombies_applied_this_round = false;
    int round_start_completed_rounds = 0;
    int waves_seen_this_round = 0;
    int last_wave_logged = 0;
    int last_game_clock = 0;
    int last_sun = 0;
    int last_cob_count = 0;
    int last_board_result = 0;
    int last_collect_clock = -100;
    int enter_game_wait_ticks = 0;
    int enter_game_retries = 0;
    bool enter_game_stuck_logged = false;
    int core_lost_trigger_clock = -1;
    bool round_had_loss = false;
    std::string last_loss_reason;
    telemetry::CoreLossInfo last_loss_detail;
    PlacementStats last_placement_stats{};
};

HarnessState g_state;

void EnsureParentDir(const std::string& file_path) {
    std::error_code ec;
    std::filesystem::path p(file_path);
    if (p.has_parent_path()) {
        std::filesystem::create_directories(p.parent_path(), ec);
    }
}

} // namespace

void WriteTelemetryLine(const std::string& line, bool truncate) {
    if (g_state.cfg.telemetry_path.empty())
        return;
    if (truncate)
        EnsureParentDir(g_state.cfg.telemetry_path);
    std::ios_base::openmode mode = std::ios::out | std::ios::binary;
    mode |= truncate ? std::ios::trunc : std::ios::app;
    std::ofstream ofs(g_state.cfg.telemetry_path, mode);
    if (!ofs.is_open())
        return;
    ofs << line << "\n";
    ofs.flush();
}

namespace {

// external/AsmVsZombies/inc/avz_logger.h and src/avz_logger.cpp:
// the base hook initializes its format at -32767, before our registration.
class HarnessLogger final : public AAbstractLogger {
    void _Output(ALogLevel level, std::string&& message) override {
        if (!g_state.session_ended && (level == ALogLevel::ERROR || level == ALogLevel::WARNING))
            telemetry::Log(g_state.round_index, level == ALogLevel::ERROR, message);
    }
};

HarnessLogger g_logger;

std::string FormatIntArray(const std::vector<int>& arr) {
    std::ostringstream oss;
    oss << "[";
    for (size_t i = 0; i < arr.size(); ++i) {
        if (i > 0) oss << ",";
        oss << arr[i];
    }
    oss << "]";
    return oss.str();
}

std::vector<int> ReadPresentZombieTypes() {
    std::vector<int> out;
    auto* main_obj = AGetMainObject();
    if (!main_obj)
        return out;
    bool* type_list = main_obj->ZombieTypeList();
    if (!type_list)
        return out;
    for (int i = 0; i <= AGIGA_GARGANTUAR; ++i) {
        if (type_list[i])
            out.push_back(i);
    }
    return out;
}

int CountLiveZombies() {
    auto* main_obj = AGetMainObject();
    if (!main_obj)
        return 0;
    int count = 0;
    int count_max = main_obj->ZombieCountMax();
    auto* arr = main_obj->ZombieArray();
    for (int i = 0; i < count_max; ++i) {
        if (arr[i].Rank() && arr[i].Index() == i && !arr[i].IsDisappeared() && !arr[i].IsDead())
            ++count;
    }
    return count;
}

void CollectBasicItems() {
    auto* main_obj = AGetMainObject();
    if (!main_obj)
        return;
    int count_max = main_obj->ItemCountMax();
    auto* arr = main_obj->ItemArray();
    for (int i = 0; i < count_max; ++i) {
        AItem* item = arr + i;
        if (item->IsDisappeared() || item->IsCollected())
            continue;
        int t = item->Type();
        // 1=silver, 2=gold, 3=diamond, 4=sun, 5=small_sun, 6=big_sun (avz_smart.h:15-21).
        if (t >= 1 && t <= 6) {
            AAsm::CollectItem(item);
        }
    }
}

void ApplyZombiesIfConfigured() {
    if (!g_state.config_valid || g_state.cfg.zombies.empty() || g_state.cfg.PreserveSave(g_state.round_index))
        return;
    ASetZombieMode mode = (g_state.cfg.zombie_mode == "internal")
                              ? ASetZombieMode::INTERNAL
                              : ASetZombieMode::AVERAGE;
    ASetZombies(g_state.cfg.zombies, mode);
    g_state.zombies_applied_this_round = true;
}

// Place before AScript so ACobManager sees the lineup, with a fallback on fight entry.
void PrepareLineup() {
    if (!g_state.setup.place_lineup || g_state.lineup_placed_this_round || g_state.cfg.lineup_cells.empty())
        return;
    g_state.last_placement_stats = ApplyLineupToBoard(g_state.cfg);
    g_state.lineup_placed_this_round = true;
}

void PrepareSun(AMainObject& board) {
    if (!g_state.config_valid)
        return;
    if (g_state.round_index == 1 && !g_state.cfg.resume_save_mode && g_state.cfg.initial_sun >= 0)
        board.Sun() = g_state.cfg.initial_sun;
    if (g_state.cfg.unlimited_sun && board.Sun() < 8000)
        board.Sun() = 8000;
}

// Clear residual card cooldowns carried over from a template save on Round 1 only.
// Field offsets verified in external/AsmVsZombies/inc/avz_pvz_struct.h:908-935.
int ResetAllSeedCardCds(AMainObject& main_obj) {
    auto* seeds = main_obj.SeedArray();
    if (!seeds)
        return 0;
    const int count = seeds->Count();
    int reset_count = 0;
    for (int i = 0; i < count; ++i) {
        auto& seed = seeds[i];
        if (!seed.IsUsable() || seed.Cd() != 0) {
            seed.IsUsable() = true;
            seed.Cd() = 0;
            ++reset_count;
        }
    }
    return reset_count;
}

void InitSessionIfNeeded() {
    if (!g_state.session_started) {
        std::string err;
        g_state.config_valid = LoadRunConfig(g_state.cfg, err);
        g_state.session_started = true;
        if (g_state.cfg.background_running) {
            g_state.bg_patch_applied = SetBackgroundRunning(true);
        }
        std::ostringstream oss;
        oss << "{\"event\":\"session_start\""
            << ",\"game_mode\":" << g_state.cfg.game_mode
            << ",\"scene\":" << g_state.cfg.scene
            << ",\"target_rounds\":" << g_state.cfg.target_rounds
            << ",\"game_speed\":" << g_state.cfg.game_speed
            << ",\"initial_sun\":";
        if (g_state.cfg.initial_sun >= 0)
            oss << g_state.cfg.initial_sun;
        else
            oss << "null";
        oss << ",\"reset_card_cds_on_start\":" << (g_state.cfg.reset_card_cds_on_start ? "true" : "false")
            << ",\"unlimited_sun\":" << (g_state.cfg.unlimited_sun ? "true" : "false")
            << ",\"auto_collect\":" << (g_state.cfg.auto_collect ? "true" : "false")
            << ",\"background_running\":" << (g_state.cfg.background_running ? "true" : "false")
            << ",\"lineup_cell_count\":" << g_state.cfg.lineup_cells.size()
            << ",\"zombies\":" << FormatIntArray(g_state.cfg.zombies)
            << ",\"config_path\":" << json::EscapeString(g_state.cfg.config_path)
            << "}";
        WriteTelemetryLine(oss.str(), true);
        if (!err.empty())
            WriteTelemetryLine("{\"event\":\"harness_error\",\"stage\":\"load_config\",\"message\":" +
                               json::EscapeString(err) + "}");
    }

    // Keep reload active across multi-round Survival Endless transitions until target_rounds met.
    if (!g_state.pending_return_to_main && !g_state.session_ended) {
        ASetReloadMode(AReloadMode::MAIN_UI_OR_FIGHT_UI);
    }
}

void AppendLossFields(std::ostringstream& oss) {
    if (g_state.last_loss_reason.empty())
        return;
    oss << ",\"loss_reason\":" << json::EscapeString(g_state.last_loss_reason)
        << ",\"loss_detail\":";
    if (g_state.last_loss_reason == "core_lost" && g_state.last_loss_detail.triggered) {
        telemetry::WriteLossDetailJson(oss, g_state.last_loss_detail);
    } else {
        oss << "null";
    }
}

void EmitSessionEnd(const std::string& result) {
    if (g_state.session_ended)
        return;
    g_state.session_ended = true;
    if (g_state.bg_patch_applied) {
        SetBackgroundRunning(false);
        g_state.bg_patch_applied = false;
    }
    std::ostringstream oss;
    oss << "{\"event\":\"session_end\""
        << ",\"result\":" << json::EscapeString(result)
        << ",\"rounds_completed\":" << g_state.rounds_completed
        << ",\"target_rounds\":" << g_state.cfg.target_rounds
        << ",\"total_waves\":" << g_state.total_waves
        << ",\"total_flags\":" << g_state.total_flags
        << ",\"flags_before\":" << (g_state.initial_completed_rounds * 2)
        << ",\"flags_after\":" << (g_state.last_completed_rounds * 2);
    if (result == "loss")
        AppendLossFields(oss);
    oss << "}";
    WriteTelemetryLine(oss.str());
}

class HarnessAfterInjectHook : public AOrderedAfterInjectHook<-10000> {
protected:
    void _AfterInject() override {
        InitSessionIfNeeded();
    }
};

// EnterFight may be the first hook with a board available.
bool BeginRoundIfNeeded(AMainObject& board) {
    const int round = g_state.rounds_completed + 1;
    if (g_state.round_index == round)
        return false;
    g_state.round_index = round;
    g_state.setup = DecideRoundSetup(g_state.cfg, g_state.config_valid, round);
    g_state.round_start_completed_rounds = board.CompletedRounds();
    if (g_state.rounds_completed == 0) {
        g_state.initial_completed_rounds = g_state.round_start_completed_rounds;
    }
    g_state.last_completed_rounds = g_state.round_start_completed_rounds;

    g_state.round_active = false;
    g_state.lineup_placed_this_round = false;
    g_state.zombies_applied_this_round = false;
    g_state.waves_seen_this_round = 0;
    g_state.last_wave_logged = 0;
    g_state.last_game_clock = 0;
    g_state.last_sun = board.Sun();
    g_state.last_cob_count = 0;
    g_state.last_board_result = 0;
    g_state.last_collect_clock = -100;
    g_state.core_lost_trigger_clock = -1;
    g_state.round_had_loss = false;
    g_state.last_loss_reason.clear();
    g_state.last_loss_detail = telemetry::CoreLossInfo{};
    g_state.last_placement_stats = PlacementStats{};
    return true;
}

class HarnessBeforeScriptHook : public AOrderedBeforeScriptHook<-10000> {
protected:
    void _BeforeScript() override {
        InitSessionIfNeeded();
        if (g_state.cfg.capture_avz_logger) {
            g_logger.SetLevel({ALogLevel::WARNING, ALogLevel::ERROR});
            g_logger.SetHeaderStyle("");
            g_logger.SetSuffix("");
            ASetInternalLogger(g_logger);
        }
        if (g_state.pending_return_to_main || g_state.session_ended) {
            return;
        }

        auto* main_obj = AGetMainObject();
        if (!main_obj || !BeginRoundIfNeeded(*main_obj))
            return;

        // Keep preview pan, card selection, and "Ready, Set, Plant!" at natural 1.0x speed.
        // Configured game_speed is applied in EnterFight<-10000> once combat starts.
        ASetGameSpeed(1.0f);
        PrepareSun(*main_obj);
        g_state.last_sun = main_obj->Sun();

        // Apply zombies before user AScript() checks AGetZombieTypeList().
        ApplyZombiesIfConfigured();

        PrepareLineup();

        ASetReloadMode(AReloadMode::MAIN_UI_OR_FIGHT_UI);
    }
};

class HarnessEnterFightHook : public AOrderedEnterFightHook<-10000> {
protected:
    void _EnterFight() override {
        InitSessionIfNeeded();
        if (g_state.pending_return_to_main || g_state.session_ended) {
            return;
        }

        auto* main_obj = AGetMainObject();
        if (!main_obj || g_state.round_active)
            return;
        BeginRoundIfNeeded(*main_obj);
        if (g_state.config_valid && g_state.cfg.game_speed >= 0.01f) {
            ASetGameSpeed(g_state.cfg.game_speed);
        }
        if (!g_state.zombies_applied_this_round) {
            ApplyZombiesIfConfigured();
        }
        PrepareSun(*main_obj);
        int cards_reset = 0;
        if (g_state.config_valid && g_state.round_index == 1 && !g_state.cfg.resume_save_mode &&
            g_state.cfg.reset_card_cds_on_start) {
            cards_reset = ResetAllSeedCardCds(*main_obj);
        }
        PrepareLineup();
        if (!g_state.initialization.InitializeCobsForRound(*main_obj, g_state.round_index, g_state.setup))
            return;
        const auto& cobs = g_state.initialization.stats;

        g_state.round_active = true;
        g_state.last_game_clock = main_obj->GameClock();
        g_state.last_sun = main_obj->Sun();
        g_state.last_cob_count = g_state.setup.reset_cobs ? cobs.total : CountLiveCobs();

        std::ostringstream oss;
        oss << "{\"event\":\"round_start\""
            << ",\"round_index\":" << g_state.round_index
            << ",\"completed_rounds_before\":" << g_state.round_start_completed_rounds
            << ",\"flags_before\":" << (g_state.round_start_completed_rounds * 2)
            << ",\"scene\":" << main_obj->Scene()
            << ",\"game_clock\":" << main_obj->GameClock()
            << ",\"sun\":" << g_state.last_sun
            << ",\"cards_reset\":" << cards_reset
            << ",\"lineup_placed\":" << (g_state.lineup_placed_this_round ? "true" : "false")
            << ",\"plants_placed\":" << g_state.last_placement_stats.plants_placed
            << ",\"plant_count\":" << CountLivePlants()
            << ",\"cob_count\":" << g_state.last_cob_count
            << ",\"cobs_reset\":" << cobs.changed
            << ",\"cobs_reset_executed\":" << (g_state.setup.reset_cobs ? "true" : "false")
            << ",\"cobs_reset_reason\":" << json::EscapeString(g_state.setup.reason)
            << ",\"cobs_reset_skipped\":" << cobs.skipped
            << ",\"zombies_present\":" << FormatIntArray(ReadPresentZombieTypes())
            << "}";
        WriteTelemetryLine(oss.str());
        telemetry::Start(*main_obj, g_state.cfg, g_state.round_index);
    }
};

class HarnessBeforeTickHook : public AOrderedBeforeTickHook<-10000> {
    void _BeforeTick() override {
        auto* pvz = AGetPvzBase();
        if (g_state.round_active && pvz && pvz->GameUi() == 3 && pvz->MainObject())
            telemetry::Before(*pvz->MainObject());
    }
};

class HarnessExitFightHook : public AOrderedExitFightHook<10000> {
protected:
    void _ExitFight() override { FinishRound(); }

public:
    static void FinishRound();
};

void RecordCheckpoint(int wave) {
    std::error_code ec;
    const auto file = SaveWaveCheckpoint(g_state.cfg, g_state.checkpoints, g_state.round_index,
                                         wave, AAsm::SaveGame, ec);
    if (ec)
        WriteTelemetryLine("{\"event\":\"harness_error\",\"stage\":\"checkpoint\",\"round_index\":" +
                           std::to_string(g_state.round_index) + ",\"message\":\"Checkpoint I/O error " +
                           std::to_string(ec.value()) + " at wave " + std::to_string(wave) + "\"}");
    if (file.empty())
        return;
    std::ostringstream oss;
    oss << "{\"event\":\"checkpoint\""
        << ",\"round_index\":" << g_state.round_index
        << ",\"wave\":" << wave
        << ",\"file\":" << json::EscapeString(file)
        << ",\"game_clock\":" << g_state.last_game_clock
        << ",\"sun\":" << g_state.last_sun
        << ",\"cob_count\":" << g_state.last_cob_count << "}";
    WriteTelemetryLine(oss.str());
}

class HarnessAfterTickHook : public AOrderedAfterTickHook<10000> {
protected:
    void _AfterTick() override {
        auto* pvz = AGetPvzBase();
        if (!pvz)
            return;

        if (!g_state.session_started)
            InitSessionIfNeeded();

        // ZOMBIES_WON can remain modal indefinitely. Finalize before leaving
        // the board, even if AvZ has not dispatched ExitFight yet.
        if (g_state.round_active && (pvz->GameUi() == 4 ||
                                     pvz->MRef<int>(kOffBoardResult) == kBoardResultLost)) {
            g_state.round_had_loss = true;
            if (g_state.last_loss_reason.empty())
                g_state.last_loss_reason = "brains_eaten";
            HarnessExitFightHook::FinishRound();
        }
        if (g_state.pending_return_to_main) {
            int ui = pvz->GameUi();
            if (ui == 2 || ui == 3 || ui == 4) {
                ForceBackToMain();
                ui = pvz->GameUi();
            }
            if (ui == 1 || ui == 0) {
                g_state.pending_return_to_main = false;
                EmitSessionEnd(g_state.pending_session_result);
                ASetReloadMode(AReloadMode::NONE);
                __aScriptManager.willBeExit = true;
            }
            return;
        }

        if (g_state.session_ended)
            return;

        int ui = pvz->GameUi();

        // Automatically advance from Title/Loading screen (GameUi == 0) to Main Menu (GameUi == 1)
        // as soon as TitleScreen::mLoadingThreadComplete and mLoadingZombiesThreadCompleted are true.
        // Mirrors TitleScreen::MouseDown (Lawn/Widget/TitleScreen.cpp:515-519).
        if (ui == 0) {
            if (!g_state.title_advance_requested) {
                auto* title_screen = pvz->MPtr<uint8_t>(kOffTitleScreen);
                const bool loading_zombies_done = pvz->MRef<bool>(kOffLoadingZombiesDone);
                if (title_screen && loading_zombies_done &&
                    *reinterpret_cast<const bool*>(title_screen + kOffTitleLoadingComplete)) {
                    g_state.title_advance_requested = true;
                    AdvanceTitleScreen();
                }
            }
            return;
        }

        // Automatically enter Survival Endless from Main UI (GameUi == 1).
        if (ui == 1 && !g_state.enter_game_requested) {
            // Note: in AvZ2 avz_script.cpp:292, hasContinueDialog=false clicks (280,370)
            // to dismiss the Continue/New Game dialog automatically.
            AEnterGame(g_state.cfg.game_mode, false);
            g_state.enter_game_requested = true;
            g_state.enter_game_wait_ticks = 0;
            g_state.enter_game_retries = 0;
            g_state.enter_game_stuck_logged = false;
            return;
        }
        if (ui == 1 && g_state.enter_game_requested) {
            ++g_state.enter_game_wait_ticks;
            if (g_state.enter_game_wait_ticks >= kEnterGameFirstRetryTick &&
                (g_state.enter_game_wait_ticks - kEnterGameFirstRetryTick) % kEnterGameRetryInterval == 0) {
                if (g_state.enter_game_retries < kEnterGameMaxRetries) {
                    ++g_state.enter_game_retries;
                    if (pvz->MouseWindow() && pvz->MouseWindow()->TopWindow() != nullptr) {
                        AAsm::MouseClick(280, 370, 1);
                    } else {
                        AEnterGame(g_state.cfg.game_mode, false);
                    }
                } else if (!g_state.enter_game_stuck_logged) {
                    g_state.enter_game_stuck_logged = true;
                    WriteTelemetryLine(
                        "{\"event\":\"harness_error\",\"stage\":\"enter_game\","
                        "\"message\":\"stuck on GameUi==1 after max retries\"}");
                }
            }
            return;
        }

        auto* main_obj = pvz->MainObject();
        if (ui != 3 || !main_obj)
            return;

        g_state.last_board_result = pvz->MRef<int>(kOffBoardResult);

        if (g_state.config_valid && g_state.cfg.unlimited_sun && main_obj->Sun() < 8000) {
            main_obj->Sun() = 8000;
        }

        int clock = main_obj->GameClock();
        if (g_state.config_valid && g_state.cfg.auto_collect && clock - g_state.last_collect_clock >= 10) {
            CollectBasicItems();
            g_state.last_collect_clock = clock;
        }

        g_state.last_game_clock = clock;
        g_state.last_sun = main_obj->Sun();
        g_state.last_cob_count = CountLiveCobs();
        g_state.last_completed_rounds = main_obj->CompletedRounds();

        if (g_state.round_active) {
            telemetry::After(*main_obj);
            if (g_state.cfg.fail_on_core_loss && telemetry::CoreLossTriggered()) {
                if (g_state.core_lost_trigger_clock < 0) {
                    g_state.core_lost_trigger_clock = clock;
                    g_state.round_had_loss = true;
                    g_state.last_loss_reason = "core_lost";
                    g_state.last_loss_detail = telemetry::LastCoreLoss();
                }
                // Wait 1 tick so BeforeTick at T+1 captures post_zombies before FinishRound().
                if (clock > g_state.core_lost_trigger_clock) {
                    HarnessExitFightHook::FinishRound();
                    return;
                }
            }
        }

        int wave = main_obj->Wave();
        int total_wave = main_obj->TotalWave();
        if (g_state.round_active && wave >= 1 && wave <= total_wave && wave > g_state.last_wave_logged) {
            g_state.last_wave_logged = wave;
            // Absolute wave number, including when a resumed round starts mid-wave.
            g_state.waves_seen_this_round = std::max(g_state.waves_seen_this_round, wave);
            std::ostringstream oss;
            oss << "{\"event\":\"wave\""
                << ",\"round_index\":" << g_state.round_index
                << ",\"wave\":" << wave
                << ",\"flags_completed\":" << (g_state.last_completed_rounds * 2)
                << ",\"game_clock\":" << clock
                << ",\"sun\":" << g_state.last_sun
                << ",\"plant_count\":" << CountLivePlants()
                << ",\"cob_count\":" << g_state.last_cob_count
                << ",\"zombie_count\":" << CountLiveZombies()
                << "}";
            WriteTelemetryLine(oss.str());
            RecordCheckpoint(wave);
        }
    }
};

void HarnessExitFightHook::FinishRound() {
    if (g_state.pending_return_to_main || g_state.session_ended)
        return;
    if (!g_state.round_active)
        return;
    g_state.round_active = false;

    auto* pvz = AGetPvzBase();
    auto* main_obj = pvz ? pvz->MainObject() : nullptr;
    int completed_after = g_state.last_completed_rounds;
    if (main_obj) {
        completed_after = main_obj->CompletedRounds();
        g_state.last_completed_rounds = completed_after;
    }
    int board_result = pvz ? pvz->MRef<int>(kOffBoardResult) : g_state.last_board_result;
    if (g_state.round_had_loss || (pvz && pvz->GameUi() == 4)) {
        board_result = kBoardResultLost;
        g_state.round_had_loss = true;
    }

    const bool round_won = !g_state.round_had_loss &&
                           board_result != kBoardResultLost &&
                           (completed_after > g_state.round_start_completed_rounds ||
                            g_state.waves_seen_this_round >= 20);
    const std::string result = (g_state.round_had_loss || board_result == kBoardResultLost)
                                   ? "loss"
                                   : (round_won ? "win" : "aborted");

    if (result == "loss") {
        if (g_state.last_loss_reason.empty())
            g_state.last_loss_reason = "brains_eaten";
        telemetry::Loss(main_obj);
    }
    telemetry::End(result == "loss");
    int waves_completed = g_state.waves_seen_this_round;
    if (round_won && waves_completed < 20)
        waves_completed = 20;

    g_state.total_waves += waves_completed;
    if (round_won) {
        ++g_state.rounds_completed;
        g_state.total_flags += 2;
    }

    std::ostringstream oss;
    oss << "{\"event\":\"round_end\""
        << ",\"round_index\":" << g_state.round_index
        << ",\"result\":" << json::EscapeString(result)
        << ",\"waves_completed\":" << waves_completed
        << ",\"flags_completed\":" << (completed_after * 2)
        << ",\"completed_rounds_after\":" << completed_after
        << ",\"game_clock\":" << g_state.last_game_clock
        << ",\"sun\":" << g_state.last_sun
        << ",\"cob_count_end\":" << g_state.last_cob_count
        << ",\"board_result\":" << board_result;
    if (result == "loss")
        AppendLossFields(oss);
    oss << "}";
    WriteTelemetryLine(oss.str());

    if (result == "loss") {
        g_state.pending_return_to_main = true;
        g_state.pending_session_result = "loss";
        ASetReloadMode(AReloadMode::MAIN_UI_OR_FIGHT_UI);
    } else if (g_state.rounds_completed >= g_state.cfg.target_rounds) {
        g_state.pending_return_to_main = true;
        g_state.pending_session_result = "win";
        ASetReloadMode(AReloadMode::MAIN_UI_OR_FIGHT_UI);
    } else if (result == "aborted") {
        g_state.pending_return_to_main = true;
        g_state.pending_session_result = "aborted";
        ASetReloadMode(AReloadMode::MAIN_UI_OR_FIGHT_UI);
    } else {
        // Continue into next Survival Endless round in-process.
        ASetReloadMode(AReloadMode::MAIN_UI_OR_FIGHT_UI);
    }
}

class HarnessBeforeExitHook : public AOrderedBeforeExitHook<10000> {
protected:
    void _BeforeExit() override {
        telemetry::FinishCaptures(true);
        if (g_state.bg_patch_applied) {
            SetBackgroundRunning(false);
            g_state.bg_patch_applied = false;
        }
    }
};

// Static hook instances (preserved by linker via -Wl,--whole-archive).
HarnessAfterInjectHook g_after_inject_hook;
HarnessBeforeScriptHook g_before_script_hook;
HarnessEnterFightHook g_enter_fight_hook;
HarnessBeforeTickHook g_before_tick_hook;
HarnessAfterTickHook g_after_tick_hook;
HarnessExitFightHook g_exit_fight_hook;
HarnessBeforeExitHook g_before_exit_hook;

} // namespace
} // namespace agent_pvz

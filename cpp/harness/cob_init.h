// SPDX-License-Identifier: GPL-3.0-only
#pragma once

#include "harness_config.h"
#include "avz.h"
#include <cassert>

namespace agent_pvz {

struct RoundSetup {
    bool place_lineup;
    bool reset_cobs;
    const char* reason;
};

inline RoundSetup DecideRoundSetup(const RunConfig& cfg, bool config_valid, int round) {
    if (!config_valid)
        return {false, false, "config_error"};
    if (cfg.resume_save_mode)
        return {false, false, "resume_save"};
    if (round == 1)
        return {true, true, "initial_round"};
    if (cfg.reset_cobs_each_round)
        return {cfg.reset_lineup_each_round, true, "explicit_each_round"};
    if (cfg.reset_lineup_each_round)
        return {true, false, "lineup_replaced_no_reset"};
    return {false, false, "carry_over"};
}

struct CobResetStats {
    int total = 0;
    int changed = 0;
    int unchanged = 0;
    int skipped = 0;
};

// Plant::UpdateCobCannon owns both state transitions and animation changes.
// external/PlantsVsZombies-decompilation/Lawn/Plant.cpp (PlantInitialize, UpdateCobCannon)
// external/AsmVsZombies/src/avz_memory.cpp (AGetCobRecoverTime)
inline CobResetStats ResetCobCountdowns(AMainObject& board) {
    CobResetStats stats;
    auto* plants = board.PlantArray();
    for (int i = 0; i < board.PlantCountMax(); ++i) {
        auto& p = plants[i];
        if (!p.Rank() || p.Index() != i || p.IsDisappeared() || p.IsCrushed() || p.Type() != ACOB_CANNON)
            continue;
        ++stats.total;
        switch (p.State()) {
        case 35: // ARMING
            if (p.StateCountdown() > 0) {
                p.StateCountdown() = 0;
                ++stats.changed;
                break;
            }
            [[fallthrough]]; // Already waiting for the engine's next update.
        case 36: // LOADING
        case 37: // READY
            ++stats.unchanged;
            break;
        case 38: // FIRING
        default:
            ++stats.skipped;
        }
    }
    assert(stats.total == stats.changed + stats.unchanged + stats.skipped);
    return stats;
}

struct RoundInitialization {
    int decided_round = 0;
    CobResetStats stats;

    bool InitializeCobsForRound(AMainObject& board, int round, const RoundSetup& setup) {
        if (round <= decided_round)
            return false;
        stats = setup.reset_cobs ? ResetCobCountdowns(board) : CobResetStats{};
        decided_round = round;
        return true;
    }
};

} // namespace agent_pvz

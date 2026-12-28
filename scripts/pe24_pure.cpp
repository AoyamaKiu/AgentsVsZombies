// Pure AvZ2 C++20 strategy script for PE 24-Cob Pool Endless (P6-2I).
//
// Official lineup code (PvZ Toolkit lineup.yml:241):
//   "[PE] 二十四炮": LI43bJyUlNTYBS00RdPXWnxsNHHS3FlXRbJUVHQGQ8pW
// Layout:
//   - 24 Cob Cannons occupying cols 1-8 across all 6 rows (tails at cols 1, 3, 5, 7)
//   - (3, 9): Twin Sunflower + Pumpkin (bungee-safe via MakesSun rule)
//   - (4, 9): Asleep Ice-shroom + Pumpkin (primary ice slot)
//
// Pure-script contract:
//   Game launch, reload looping, frame-1 lineup placement, Cob Cannon ready reset,
//   and telemetry are owned externally by libagent_harness.a. This file contains
//   ONLY AvZ2 card selection, cob/ice scheduling, and defensive responses.
//
// Clean-room original implementation referencing AvZ2 HEAD (external/AsmVsZombies/inc/)
// and verified mechanics in docs/knowledge/.

#include <avz.h>

#include <algorithm>
#include <array>
#include <memory>
#include <vector>

namespace {

// Exact 24 cob tail coordinates (1-based {row, col}) verified against
// `python -m agent_pvz analyze LI43bJyUlNTYBS00RdPXWnxsNHHS3FlXRbJUVHQGQ8pW`.
const std::vector<AGrid>& Pe24CobList() {
    static const std::vector<AGrid> kCobs = {
        {1, 1}, {1, 3}, {1, 5}, {1, 7},
        {2, 1}, {2, 3}, {2, 5}, {2, 7},
        {3, 1}, {3, 3}, {3, 5}, {3, 7},
        {4, 1}, {4, 3}, {4, 5}, {4, 7},
        {5, 1}, {5, 3}, {5, 5}, {5, 7},
        {6, 1}, {6, 3}, {6, 5}, {6, 7},
    };
    return kCobs;
}

// Non-blocking ready-cob counter. Uses GetRecoverList() rather than
// GetUsablePtr() so checking availability never triggers AvZ2's default
// AMsgBox error logger when cobs are temporarily cooling down.
int CountReadyCobs() {
    int count = 0;
    for (const auto& info : aCobManager.GetRecoverList()) {
        if (info.ptr != nullptr && info.recoverTime == 0) {
            ++count;
        }
    }
    return count;
}

// Fire up to `drops.size()` cobs without risking a modal error dialog if fewer
// cobs are ready. Returns the number of shots actually launched.
int SafeFire(const std::vector<APosition>& drops) {
    int ready = CountReadyCobs();
    int sent = 0;
    for (const auto& drop : drops) {
        if (sent >= ready) {
            break;
        }
        if (aCobManager.Fire(drop.row, drop.col) >= 0) {
            ++sent;
        }
    }
    return sent;
}

// Check whether an asleep Ice-shroom (normal or already-morphed imitater) is
// sitting in the primary slot (4, 9) and Coffee Bean is off cooldown.
bool CanWakeStoredIce() {
    return AGetPlantPtr(4, 9, AICE_SHROOM) != nullptr && AIsSeedUsable(ACOFFEE_BEAN);
}

// Return true if any living, non-bungee zombie still occupies the board.
// When `frontOnly` is true, ignore zombies that are far left off-screen or
// already in a dying state.
bool HasAliveThreat() {
    for (auto& z : aAliveZombieFilter) {
        if (z.IsDead() || z.IsDisappeared()) {
            continue;
        }
        if (z.Type() == ABUNGEE_ZOMBIE) {
            continue;
        }
        return true;
    }
    return false;
}

// Compute a safe cob landing column covering a target zombie's abscissa.
float ClampCobCol(float abscissa) {
    return std::clamp(abscissa / 80.0f, 1.5f, 8.8f);
}

// P6-2I Module 1: Precision Dance (PPDD) — 4 cobs.
//   P hits at 359 cs (row 2 & row 5, col 8.8) -> covers all 6 rows, kills
//   Pole Vaulters / Zombonis / Jacks / Balloons / Diggers / Dolphins /
//   Snorkels / Catapults / Footballs / Dancing and triggers Garg/Giga throws.
//   D hits at 359 + 107 = 466 cs (row 1 & row 5, col 7.7) -> intercepts flying
//   Imps and backup dancers without triggering fresh Gigas.
void SchedulePPDD(int wave) {
    constexpr int kActTime = 359;
    constexpr int kInterceptDelay = 107;
    constexpr int kFlyTime = 373;

    AConnect(ATime(wave, kActTime - kFlyTime), [] {
        SafeFire({{2, 8.8f}, {5, 8.8f}});
    });
    AConnect(ATime(wave, kActTime + kInterceptDelay - kFlyTime), [] {
        SafeFire({{1, 7.7f}, {5, 7.7f}});
    });
}

// P6-2I Module 2: Hot-transition Ice Wave (PPI with ICE2 sync) — 2 cobs + 1 ice.
//   P hits at ~295 cs (col 8.8) to clear Zombonis/Jacks/Diggers and stop
//   Dancing zombies before their 341 cs summon while triggering Garg/Giga throws.
//   Coffee Bean wakes (4, 9) at 295 - 298 = -3 cs so Ice hits synchronously
//   (well inside the 105 cs ICE2 deadline) to freeze throwing giants.
//   If (4, 9) ice is absent (e.g., stolen by a w10 Bungee or still on cooldown),
//   automatically falls back to a delayed D intercept (turning the wave into PPDD).
void SchedulePPI(int wave) {
    constexpr int kActTime = 295;
    constexpr int kCobFlyTime = 376;
    constexpr int kCoffeeLead = 298;
    constexpr int kFallbackDelay = 107;
    constexpr int kFallbackFly = 373;

    AConnect(ATime(wave, kActTime - kCobFlyTime), [] {
        SafeFire({{2, 8.8f}, {5, 8.8f}});
    });
    AConnect(ATime(wave, kActTime - kCoffeeLead), [wave] {
        if (CanWakeStoredIce()) {
            aIceFiller.Coffee(4, 9);
            return;
        }
        AConnect(ATime(wave, kActTime + kFallbackDelay - kFallbackFly), [] {
            SafeFire({{1, 7.7f}, {5, 7.7f}});
        });
    });
}

// P6-2I Module 3: Quad-Cob Sweep + Dual Intercept (PPSSDD) — 6 cobs.
//   Four cobs land together at ~295 cs (col 8.8) deleting every non-Giga zombie
//   (including frozen giants carried over from PPI) and pushing fresh Gigas
//   past their throw threshold. Two intercept cobs land +110 cs later (405 cs)
//   at rows 1 & 5, col 8.8 to clear flying Imps.
void SchedulePPSSDD(int wave) {
    constexpr int kActTime = 295;
    constexpr int kInterceptDelay = 110;
    constexpr int kCobFlyTime = 376;

    AConnect(ATime(wave, kActTime - kCobFlyTime), [] {
        SafeFire({{2, 8.8f}, {5, 8.8f}, {2, 8.8f}, {5, 8.8f}});
    });
    AConnect(ATime(wave, kActTime + kInterceptDelay - kCobFlyTime), [] {
        SafeFire({{1, 8.8f}, {5, 8.8f}});
    });
}

// Flag-wave three-stage blast (PPDDDD) — 6 cobs (or PADDDD with Cherry fallback).
//   P  at 341 cs (beats Dancing summon)
//   D1 at 341 + 57 = 398 cs (finishes Zombonis/Footballs/Gargs, triggers Gigas)
//   D2 at 341 + 57 + 110 = 508 cs (intercepts Giga Imps)
void ScheduleFlagPPDDDD(int wave) {
    constexpr int kActTime = 341;
    constexpr int kD1Delay = 57;
    constexpr int kD2Delay = 110;
    constexpr int kCobFlyTime = 376;
    constexpr int kCherryFuse = 100;

    AConnect(ATime(wave, kActTime - kCobFlyTime), [wave] {
        int ready = CountReadyCobs();
        if (ready >= 6 || !AIsSeedUsable(ACHERRY_BOMB)) {
            SafeFire({{2, 8.8f}, {5, 8.8f}});
            return;
        }
        // PADDDD fallback when fewer than 6 cobs are ready: replace one cob with Cherry.
        SafeFire({{2, 8.8f}});
        AConnect(ATime(wave, kActTime - kCherryFuse), [] {
            if (AIsSeedUsable(ACHERRY_BOMB) &&
                AAsm::GetPlantRejectType(ACHERRY_BOMB, 4, 8) == AAsm::NIL) {
                ACard(ACHERRY_BOMB, 5, 9);
            }
        });
    });

    AConnect(ATime(wave, kActTime + kD1Delay - kCobFlyTime), [] {
        SafeFire({{2, 8.8f}, {5, 8.8f}});
    });
    AConnect(ATime(wave, kActTime + kD1Delay + kD2Delay - kCobFlyTime), [] {
        SafeFire({{1, 8.8f}, {5, 8.8f}});
    });
}

// Dynamic pre-flag closing for w9 and w19: fires extra cob pairs every 601 cs
// only while the wave is still active and delayed beyond normal refresh.
void SchedulePreFlagClosing(int wave) {
    AConnect(ATime(wave, 580), [wave]() -> ACoroutine {
        for (int attempt = 0; attempt < 6; ++attempt) {
            auto* mainObj = AGetMainObject();
            if (mainObj == nullptr || ANowWave() != wave) {
                co_return;
            }
            if (mainObj->RefreshCountdown() <= 200 || !HasAliveThreat()) {
                co_return;
            }
            float upperCol = 8.8f;
            float lowerCol = 8.8f;
            bool hasUpper = false;
            bool hasLower = false;
            for (auto& z : aAliveZombieFilter) {
                if (z.IsDead() || z.IsDisappeared() || z.Type() == ABUNGEE_ZOMBIE) {
                    continue;
                }
                if (z.Row() <= 2) {
                    hasUpper = true;
                    upperCol = std::min(upperCol, ClampCobCol(z.Abscissa()));
                } else {
                    hasLower = true;
                    lowerCol = std::min(lowerCol, ClampCobCol(z.Abscissa()));
                }
            }
            std::vector<APosition> drops;
            if (hasUpper) {
                drops.push_back({2, upperCol});
            }
            if (hasLower) {
                drops.push_back({5, lowerCol});
            }
            if (!drops.empty()) {
                SafeFire(drops);
            }
            co_await 601;
        }
    });
}

// w10 refresh-delay eliminator: compares effective remaining HP across upper
// (rows 1-3) and lower (rows 4-6) halves and drops Cherry Bomb on the heavier side.
void ScheduleWave10SmartCherry() {
    AConnect(ATime(10, 405), [] {
        auto* mainObj = AGetMainObject();
        if (mainObj == nullptr || ANowWave() != 10) {
            return;
        }
        if (mainObj->RefreshCountdown() <= 200 || !AIsSeedUsable(ACHERRY_BOMB)) {
            return;
        }
        int upperHp = 0;
        int lowerHp = 0;
        for (auto& z : aAliveZombieFilter) {
            if (z.IsDead() || z.IsDisappeared() || z.AtWave() > 9) {
                continue;
            }
            int effHp = z.Hp() + z.OneHp() + z.TwoHp() / 5;
            if (z.Row() <= 2) {
                upperHp += effHp;
            } else {
                lowerHp += effHp;
            }
        }
        int targetRow = (upperHp >= lowerHp) ? 2 : 5;
        if (AAsm::GetPlantRejectType(ACHERRY_BOMB, targetRow - 1, 8) == AAsm::NIL) {
            ACard(ACHERRY_BOMB, targetRow, 9);
        }
    });
}

// w20 coral-ambush clear + final-wave full-board cleanup.
void ScheduleWave20() {
    // Pool coral ambush spawns around w20 + 200 cs; clear it proactively at 223 cs.
    AConnect(ATime(20, 223 - 373), [] {
        if (CountReadyCobs() >= 10) {
            SafeFire({{4, 7.0f}, {4, 8.2f}});
        } else {
            SafeFire({{4, 7.5875f}});
        }
    });

    ScheduleFlagPPDDDD(20);

    // Final-wave closing loop: sweep any surviving zombies until wave 20 ends.
    AConnect(ATime(20, 580), []() -> ACoroutine {
        for (int attempt = 0; attempt < 12; ++attempt) {
            if (AGetMainObject() == nullptr || ANowWave() != 20 || !HasAliveThreat()) {
                co_return;
            }
            bool hasUpper = false;
            bool hasLower = false;
            float upperCol = 8.8f;
            float lowerCol = 8.8f;
            for (auto& z : aAliveZombieFilter) {
                if (z.IsDead() || z.IsDisappeared() || z.Type() == ABUNGEE_ZOMBIE) {
                    continue;
                }
                if (z.Row() <= 2) {
                    hasUpper = true;
                    upperCol = std::min(upperCol, ClampCobCol(z.Abscissa()));
                } else {
                    hasLower = true;
                    lowerCol = std::min(lowerCol, ClampCobCol(z.Abscissa()));
                }
            }
            std::vector<APosition> drops;
            if (hasUpper) {
                drops.push_back({2, upperCol});
            }
            if (hasLower) {
                drops.push_back({5, lowerCol});
            }
            if (!drops.empty()) {
                SafeFire(drops);
            }
            co_await 601;
        }
    });
}

// Per-round state for the emergency leak-prevention guard.
struct RescueGuardState {
    std::array<int, 2> lastFireClock = {-1000, -1000};
};

// Lightweight defensive guard against rare leaks (e.g. stray Imp, surviving
// Digger emerging in col 1-3, or a delayed Balloon/Garg crossing col 5).
// Does not fire during normal P6-2I operation where zombies die at cols 7.7-9.
void RegisterRescueGuard() {
    auto state = std::make_shared<RescueGuardState>();
    AConnect(ATime(1, 0), [state]() -> bool {
        auto* mainObj = AGetMainObject();
        if (mainObj == nullptr) {
            return false;
        }
        int clock = mainObj->GameClock();
        if (clock % 10 != 0 || CountReadyCobs() == 0) {
            return true;
        }

        std::array<bool, 2> needRescue = {false, false};
        std::array<float, 2> targetCol = {8.8f, 8.8f};

        for (auto& z : aAliveZombieFilter) {
            if (z.IsDead() || z.IsDisappeared()) {
                continue;
            }
            if (z.Type() == ABUNGEE_ZOMBIE) {
                continue;
            }
            bool isDiggerThreat = (z.Type() == ADIGGER_ZOMBIE && z.Abscissa() < 240.0f);
            bool isLeakThreat = (z.Abscissa() < 430.0f);
            if (!isDiggerThreat && !isLeakThreat) {
                continue;
            }
            int half = (z.Row() <= 2) ? 0 : 1;
            if (clock - state->lastFireClock[half] < 390) {
                continue;
            }
            needRescue[half] = true;
            targetCol[half] = std::min(targetCol[half], ClampCobCol(z.Abscissa()));
        }

        for (int half = 0; half < 2; ++half) {
            if (!needRescue[half] || CountReadyCobs() == 0) {
                continue;
            }
            int cobRow = (half == 0) ? 2 : 5;
            if (aCobManager.Fire(cobRow, targetCol[half]) >= 0) {
                state->lastFireClock[half] = clock;
            }
        }
        return true;
    });
}

} // namespace

void AScript() {
    // Select 10 pure strategy cards (strictly one imitater: AM_ICE_SHROOM).
    // Uses AvZ2's default 17 cs interval so preview pan, card-selection
    // animation, and "Ready, Set, Plant!" play naturally before wave 1.
    ASelectCards({
        AICE_SHROOM,     // 寒冰菇（4-9 主存冰槽与 PPI 热过渡）
        AM_ICE_SHROOM,   // 模仿寒冰菇（与原版冰交替维持 6 波双冰 CD 账本）
        ACOFFEE_BEAN,    // 咖啡豆（白昼唤醒 4-9 存冰）
        ACHERRY_BOMB,    // 樱桃炸弹（w10/w20 缺炮降级与智能消延迟）
        AJALAPENO,       // 火爆辣椒（备用清行）
        APUMPKIN,        // 南瓜头（修补 3-9 与 4-9 南瓜）
        APUFF_SHROOM,    // 小喷菇（0 阳光备用垫材）
        ASCAREDY_SHROOM, // 胆小菇（廉价备用垫材）
        ASUN_SHROOM,     // 阳光菇（廉价备用垫材）
        ASQUASH,         // 倭瓜（紧急补杀备用）
    });

    // Initialize cob queue, primary ice slot, pumpkin maintenance, and item
    // collection on the very first fight frame (after the external harness
    // has placed the lineup and reset all 24 Cob Cannons to ready state).
    AConnect(ATime(1, -599), [] {
        aCobManager.SetList(Pe24CobList());
        aCobManager.SetSequentialMode(ACobManager::TIME);
        aIceFiller.Start({{4, 9}});
        aPlantFixer.Start(APUMPKIN, {{3, 9}, {4, 9}}, 1200);
        aItemCollector.Start();
    });

    // Core P6-2I cycle across non-flag waves: PPDD | PPI | PPSSDD (avg 4 cobs/wave).
    for (int w : {1, 4, 7, 11, 14, 17}) {
        SchedulePPDD(w);
    }
    for (int w : {2, 5, 8, 12, 15, 18}) {
        SchedulePPI(w);
    }
    for (int w : {3, 6, 13, 16}) {
        SchedulePPSSDD(w);
    }

    // Pre-flag waves (w9, w19): PPSSDD + dynamic closing coroutine.
    for (int w : {9, 19}) {
        SchedulePPSSDD(w);
        SchedulePreFlagClosing(w);
    }

    // Flag waves (w10, w20).
    ScheduleFlagPPDDDD(10);
    ScheduleWave10SmartCherry();
    ScheduleWave20();

    // Defensive rescue guard against rare leaks or emerging Diggers.
    RegisterRescueGuard();
}

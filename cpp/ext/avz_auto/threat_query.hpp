// SPDX-License-Identifier: GPL-3.0-only
#pragma once
#include <avz.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <functional>
#include <optional>
#include <vector>

// Read-only, single-tick snapshots. Public cells are one-based, x in px, time in cs.
// AvZ2 avz_pvz_struct.h, avz_iterator.h, avz_memory.cpp and avz_cob_manager.cpp
// https://github.com/vector-wlc/AsmVsZombies/tree/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94
// Mechanics and provenance: src/agents_vs_zombies/data/{mechanics,plants,zombies}.json
// and docs/knowledge/01-entities-and-numbers.md sections 2-4.
namespace avz_auto {

struct Field {
    int scene;
    bool Pool() const { return scene == 2 || scene == 3; }
    bool Roof() const { return scene == 4 || scene == 5; }
    int Rows() const { return Pool() ? 6 : 5; }
    bool Water(int row) const { return Pool() && (row == 3 || row == 4); }
    bool Valid(int row, int col) const {
        return row >= 1 && row <= Rows() && col >= 1 && col <= 9;
    }
    // Five lanes split 1..2 / 3..5. Aim rows cover both groups with a one-row reach.
    int Half(int row) const { return row <= Rows() / 2 ? 0 : 1; }
    int AimRow(int half) const { return half == 0 ? 2 : Rows() - 1; }
    int Flight(int row, float col, int tail) const {
        if (!Roof())
            return Water(row) ? 378 : 373;
        // https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/inc/avz_cob_manager.h#L273-L282
        // src/avz_cob_manager.cpp GetRoofFlyTime rounds to the nearest pixel.
        constexpr int table[][2] = {{515,359}, {499,362}, {515,364}, {499,367},
                                    {515,369}, {499,372}, {511,373}, {511,373}};
        if (tail < 1 || tail > 8)
            return -1;
        const auto& [threshold, base] = table[tail - 1];
        const int x = std::clamp(int(col * 80.0 + .5), 0, 799);
        return base + (std::max(0, threshold - x) + 31) / 32;
    }
    int CommandDelay(int row) const {
        // RoofFire queues a delay of 387 - GetRoofFlyTime before launching.
        return Roof() ? 387 : Flight(row, 0, 1);
    }
};

inline Field CurrentField() { return {AGetMainObject()->Scene()}; }

enum class Profile { k00, k0G, kG0, kGG };
struct ZombieProfile {
    Profile tier;
    bool has_dolphin, has_balloon, has_bungee, has_digger, has_zomboni;
    bool has_gargantuar, has_giga, has_jack, has_catapult, has_football;
};

inline ZombieProfile DetectZombieProfile() {
    const auto* z = AGetZombieTypeList();
    const bool white = z[AGARGANTUAR], red = z[AGIGA_GARGANTUAR];
    // docs/check-plan.md orders the two giant flags as red, white.
    return {red ? (white ? Profile::kGG : Profile::kG0) : (white ? Profile::k0G : Profile::k00),
            z[ADOLPHIN_RIDER_ZOMBIE], z[ABALLOON_ZOMBIE], z[ABUNGEE_ZOMBIE],
            z[ADIGGER_ZOMBIE], z[AZOMBONI], white, red, z[AJACK_IN_THE_BOX_ZOMBIE],
            z[ACATAPULT_ZOMBIE], z[AFOOTBALL_ZOMBIE]};
}

// GetRecoverList restores the cursor and uses AGetCobRecoverTime internally.
// Locked or missing entries have negative time and a null pointer.
inline std::vector<int> GetCobRecoverTimes() {
    std::vector<int> times;
    for (auto [plant, time] : aCobManager.GetRecoverList())
        if (plant && time >= 0)
            times.push_back(time);
    return times;
}

inline int CountReadyCobs() {
    auto times = GetCobRecoverTimes();
    return int(std::count(times.begin(), times.end(), 0));
}

inline std::optional<int> NextCobRecoverTime() {
    auto times = GetCobRecoverTimes();
    if (times.empty())
        return std::nullopt;
    return times.front();
}

inline int CountStoredIce() {
    int count = 0;
    for (auto& plant : aAlivePlantFilter)
        count += plant.Type() == AICE_SHROOM;
    return count;
}

inline bool HighRisk(int type) {
    return type == AGIGA_GARGANTUAR || type == AGARGANTUAR || type == AZOMBONI
        || type == AFOOTBALL_ZOMBIE || type == AJACK_IN_THE_BOX_ZOMBIE
        || type == ACATAPULT_ZOMBIE || type == ADOLPHIN_RIDER_ZOMBIE
        || type == APOLE_VAULTING_ZOMBIE || type == APOGO_ZOMBIE || type == ALADDER_ZOMBIE;
}

struct ThreatConfig {
    std::vector<int> ignore_types;
    bool ignore_miners_behind_gloom = false;
    int min_threat_hp = 1;
    std::function<bool(AZombie&)> custom_filter;
    // Explicit columns refer to their right edge. Per-row arrays use indices 1..6.
    int defense_col = 0;
    std::array<int, 7> row_defense_col{};
    std::array<std::optional<double>, 7> defense_x{};
};

namespace detail {
inline int GridX(int col) { return 40 + (col - 1) * 80; }

// Same contact edges as analyzer/geometry.py front(), measured from plant origin.
inline int Contact(int type) {
    if (type == ACOB_CANNON) return 120;
    if (type == APUMPKIN) return 80;
    if (type == ATALL_NUT) return 70;
    return 50;
}

// Pessimistic normal speed parameters from zombies.json, not animation phase predictions.
inline double MaxSpeed(int type) {
    switch (type) {
    case ADOLPHIN_RIDER_ZOMBIE: case ANEWSPAPER_ZOMBIE: return .91;
    case ALADDER_ZOMBIE: return .81;
    case AFOOTBALL_ZOMBIE: case APOLE_VAULTING_ZOMBIE: case AJACK_IN_THE_BOX_ZOMBIE:
    case ADIGGER_ZOMBIE: case ASNORKEL_ZOMBIE: return .68;
    case ADANCING_ZOMBIE: return .5;
    case AFLAG_ZOMBIE: case APOGO_ZOMBIE: case ABACKUP_DANCER: return .45;
    case AZOMBONI: return .25;
    default: return .37;
    }
}

inline bool GuardedMiner(AZombie& z) {
    // ZombiePhase PHASE_DIGGER_STUNNED through PHASE_DIGGER_WALKING_WITHOUT_AXE
    // https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/ConstEnums.h
    if (z.Type() != ADIGGER_ZOMBIE || z.State() < 36 || z.State() > 38)
        return false;
    for (auto& p : aAlivePlantFilter)
        if (p.Type() == AGLOOM_SHROOM && !p.IsSleeping() && p.Col() < 3
            && std::abs(p.Row() - z.Row()) <= 1 && z.Abscissa() <= GridX(p.Col() + 1) + 160)
            return true;
    return false;
}
} // namespace detail

struct Threat {
    AZombie* zombie; // Valid only during this tick.
    int type, row, hp, freeze, slow;
    double x, speed, defense_x;

    // Freeze and chill counters run concurrently. See compiler/physics.py walk_time.
    double Predict(int dt) const {
        const int moving = std::max(0, dt - freeze);
        return x - speed * (moving - .5 * std::min(moving, std::max(0, slow - freeze)));
    }
    double Ttc() const {
        if (x <= defense_x) return 0;
        const double normal = (x - defense_x) / speed;
        return freeze + normal + std::min(normal, .5 * std::max(0, slow - freeze));
    }
    double Deadline(int flight, int margin) const { return Ttc() - flight - margin; }
};

struct ThreatSnapshot {
    std::array<double, 7> defense_x{};
    std::vector<Threat> threats;
    std::array<int, 7> count{}, total_hp{};
};

inline ThreatSnapshot QueryThreats(const ThreatConfig& cfg = {}) {
    const Field field = CurrentField();
    ThreatSnapshot out;
    for (auto& plant : aAlivePlantFilter) {
        const int row = plant.Row() + 1;
        if (!field.Valid(row, plant.Col() + 1)) continue;
        const double edge = detail::GridX(plant.Col() + 1) + detail::Contact(plant.Type());
        out.defense_x[row] = std::max(out.defense_x[row], edge);
    }
    for (int r = 1; r <= field.Rows(); ++r) {
        int col = cfg.row_defense_col[r] ? cfg.row_defense_col[r] : cfg.defense_col;
        if (field.Valid(r, col)) out.defense_x[r] = detail::GridX(col) + 80;
        if (cfg.defense_x[r]) out.defense_x[r] = *cfg.defense_x[r];
    }
    for (auto& z : aAliveZombieFilter) {
        // Ash bypasses both armor categories (plants.json cob_cannon).
        const int type = z.Type(), row = z.Row() + 1, hp = z.Hp();
        if (!field.Valid(row, 1) || hp <= 0 || hp < cfg.min_threat_hp
            || std::find(cfg.ignore_types.begin(), cfg.ignore_types.end(), type) != cfg.ignore_types.end()
            || (cfg.ignore_miners_behind_gloom && detail::GuardedMiner(z))
            || (cfg.custom_filter && !cfg.custom_filter(z)))
            continue;
        const double speed = std::max(detail::MaxSpeed(type), std::abs(double(z.Speed())));
        out.threats.push_back({&z, type, row, hp, z.FreezeCountdown(), z.SlowCountdown(),
                               z.Abscissa(), speed, out.defense_x[row]});
        ++out.count[row];
        out.total_hp[row] += hp;
    }
    return out;
}

} // namespace avz_auto

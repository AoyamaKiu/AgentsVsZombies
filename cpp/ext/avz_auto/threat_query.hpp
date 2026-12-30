// SPDX-License-Identifier: GPL-3.0-only
#pragma once
#include <avz.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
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

// https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Zombie.cpp
// Phases: ConstEnums.h:1218ff. Zombie.cpp PickRandomSpeed:1096-1158,
// UpdateZamboni:3909-3918, UpdateZombieWalking:3996-4039, ApplyAnimRate and
// UpdateAnimSpeed:6553-6615. Segment counts and ranges: 01-entities-and-numbers.md
// section 3.2 and zombies.json. Use the upper endpoint when v is unavailable.
struct Motion {
    double max_v, scale, chill;
};

inline Motion Walk(double max_v, int segments) {
    return {max_v, .47 * (segments + 1) / segments, .5};
}

inline bool IsPogoBounceState(int state) {
    return state >= 20 && state <= 28; // IsBouncingPogo:1363
}

inline Motion MotionFor(int type, int state, bool water) {
    switch (type) {
    case AZOMBONI: return {.25, 1, 1};
    case ACATAPULT_ZOMBIE: return {.37, 1, .4};
    case ADIGGER_ZOMBIE:
        if (state == 32) return {.68, 1, 1};
        return Walk(state == 33 || state == 36 || state == 37 ? .12 : .37, 36);
    case ADANCING_ZOMBIE: case ABACKUP_DANCER:
        return state == 40 ? Walk(.5, 26) : Walk(.45, 20); // Spawn:583-584
    case ADOLPHIN_RIDER_ZOMBIE:
        if (state == 53) return {.91, 1, .4};
        if (state == 54) return {.5, 1, 1}; // Jump:1814-1815
        return state == 55 ? Walk(.37, 41) : Walk(.91, 38);
    case ASNORKEL_ZOMBIE:
        if (state == 58) return {.2, 1, 1}; // Pool entry:1887
        if (state == 59) return {.3, 1, .4};
        return Walk(.68, 36);
    case APOGO_ZOMBIE:
        if (IsPogoBounceState(state)) return {.45, 1, .4};
        return Walk(.45, 46);
    case ABALLOON_ZOMBIE:
        if (state == 73) return {.37, 1, .4};
        return Walk(.37, 40);
    case APOLE_VAULTING_ZOMBIE:
        if (state == 12) return {.68, 1, 1}; // Live vault velocity:1680
        return state == 11 ? Walk(.68, 36) : Walk(.37, 44);
    case ANEWSPAPER_ZOMBIE: return Walk(state == 31 ? .91 : .37, 46);
    case ALADDER_ZOMBIE: return Walk(state == 76 ? .81 : .37, 46);
    case AFOOTBALL_ZOMBIE: return Walk(.68, 29);
    case AJACK_IN_THE_BOX_ZOMBIE: return Walk(.68, 18);
    case AGARGANTUAR: case AGIGA_GARGANTUAR: return Walk(.37, 48);
    case AIMP: return Walk(.37, 32);
    case AZOMBIE_BOBSLED_TEAM:
        if (state >= 17 && state <= 19) return {.6, 1, 1}; // Sled:491
        return Walk(.37, 38);
    default: return Walk(type == AFLAG_ZOMBIE ? .45 : .37, water ? 41 : 46);
    }
}

// Zombie.cpp CanBeChilled:7986-8010, CanBeFrozen:8013-8034, ApplyButter:8483-8491.
inline bool ImmuneToChill(int type, int state) {
    return type == AZOMBONI || (state >= 17 && state <= 19)
        || (state >= 32 && state <= 35) || state == 14 || state == 50;
}

inline bool ImmuneToStop(int state) {
    return state == 12 || state == 16 || IsPogoBounceState(state)
        || state == 52 || state == 54 || state == 58 || (state >= 71 && state <= 74);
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

    double chill = .5, aim_speed = speed; // signed px/cs towards the left for aim
    int aim_pause = 0, aim_limit = 0; // zero limit means uncapped
    int aim_slow = slow;

    // Chill expires in wall time. Immobilization suspends the phase counter
    // (Zombie.cpp:4234-4237), so a timed pause starts after the stop.
    double MovingTime(int dt, int pause, int limit, int slow_cs) const {
        const int start = freeze + pause;
        int moving = std::max(0, dt - start);
        if (limit > 0) moving = std::min(moving, limit);
        return moving - (1 - chill) * std::clamp(slow_cs - start, 0, moving);
    }
    double Predict(int dt) const { return x - speed * MovingTime(dt, 0, 0, slow); }
    double PredictAim(int dt) const {
        return x - aim_speed * MovingTime(dt, aim_pause, aim_limit, aim_slow);
    }
    double Ttc() const {
        if (x <= defense_x) return 0;
        const double normal = (x - defense_x) / speed;
        const double chilled = std::min(normal / chill, double(std::max(0, slow - freeze)));
        return freeze + normal + (1 - chill) * chilled;
    }
    double Deadline(int flight, int margin) const { return Ttc() - flight - margin; }
};

namespace detail {
// IsMovingAtChilledSpeed: a troupe shares chill while its leader survives.
// https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Zombie.cpp#L6507-L6545
// https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Zombie.h#L142-L143
inline int TroupeSlow(AZombie& z) {
    auto* leader = z.Type() == ADANCING_ZOMBIE ? &z
        : AZombie::FromId(z.MRef<std::uint32_t>(0xF0));
    if (!leader || !leader->IsExist() || leader->Type() != ADANCING_ZOMBIE)
        return z.SlowCountdown();

    int slow = std::max(z.SlowCountdown(), leader->SlowCountdown());
    for (int i = 0; i < 4; ++i) {
        const auto id = leader->MRef<std::uint32_t>(0xF4 + i * sizeof(std::uint32_t));
        auto* follower = AZombie::FromId(id);
        if (follower && follower->IsExist() && follower->Type() == ABACKUP_DANCER)
            slow = std::max(slow, follower->SlowCountdown());
    }
    return slow;
}

inline Threat Snapshot(AZombie& z, int row, double defense, bool water) {
    const int type = z.Type(), state = z.State();
    const auto motion = MotionFor(type, state, water);
    // Pogo vaults override mVelX for one bounce. Use the steady rate for both predictions.
    // Zombie.cpp:1126-1129, 1447-1458; ConstEnums.h:1238-1246.
    const bool bouncing = type == APOGO_ZOMBIE && IsPogoBounceState(state);
    const double v = !bouncing && z.Speed() > 0 ? z.Speed() : motion.max_v;
    const bool immune = ImmuneToChill(type, state);
    const int stop = immune || ImmuneToStop(state) ? 0
        : std::max({0, z.FreezeCountdown(), z.FixationCountdown()});
    Threat t{&z, type, row, z.Hp(), stop, immune ? 0 : z.SlowCountdown(), z.Abscissa(),
             std::max(v, motion.max_v) * motion.scale, defense, motion.chill, v * motion.scale};

    // Keep warnings on individual chill in case the leader dies before impact.
    if (type == ADANCING_ZOMBIE || type == ABACKUP_DANCER)
        t.aim_slow = TroupeSlow(z);

    // ZombieNotWalking:3837-3906. Only aim accounts for actions and direction.
    if (z.IsEat() || state == 16 || state == 30 || state == 52
        || (state >= 67 && state <= 72) || state == 77 || type == ABUNGEE_ZOMBIE) {
        t.aim_speed = 0;
    } else if (state == 40) {
        // UpdateZombieDancer:2947-2982. Snapping and a 200 cs hold follow the slide.
        t.aim_limit = std::max(0, z.StateCountdown());
    } else if (state >= 41 && state <= 50) {
        // GetDancerFrame:6071-6096, GetDancerPhase:6099-6109. Only frames
        // 0..11 advance. Keep the full walking rate for the warning.
        if (state <= 43 || state == 50) t.aim_pause = std::max(0, z.StateCountdown());
        t.aim_speed *= 12.0 / 23;
    } else if (state >= 33 && state <= 37) {
        // UpdateZombieDigger:2700-2774, IsWalkingBackwards:4980-5007.
        // 33 -> 36 -> 37 walks right. Losing the axe (34 -> 35 -> 38) walks left.
        if (state != 37) t.aim_pause = std::max(0, z.StateCountdown());
        if (state == 33 || state >= 36) t.aim_speed = -t.aim_speed;
    }
    return t;
}
} // namespace detail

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
        out.threats.push_back(detail::Snapshot(z, row, out.defense_x[row], field.Water(row)));
        ++out.count[row];
        out.total_hp[row] += hp;
    }
    return out;
}

} // namespace avz_auto

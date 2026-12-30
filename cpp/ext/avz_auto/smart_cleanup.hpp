// SPDX-License-Identifier: GPL-3.0-only
#pragma once
#include <avz.h>

#include "threat_query.hpp"
#include <climits>
#include <utility>

// Tail cleanup after specials and full-health giants have been handled.
// Grounded targets only. Blast geometry follows compiler/physics.py blast_center,
// _span and coverage, mechanics.json refresh, plants.json cob_cannon.
// https://github.com/ruslan831/PlantsVsZombies-decompilation/tree/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn
// Projectile.cpp:499-508,611-613 and Board.cpp:9099-9152,9713-9735.
// Coroutine and firing contracts: AvZ2 avz_coroutine.h and src/avz_cob_manager.cpp.
namespace avz_auto {

namespace detail {
// AvZ2 src/avz_time_queue.cpp:3-26,242-255 and inc/avz_pvz_struct.h:365-382.
// https://github.com/vector-wlc/AsmVsZombies/tree/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94
// Board::UpdateZombieSpawning: flag warning, countdown reset and spawn.
// https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Board.cpp#L5403-L5489
inline bool ShouldCancelForRefresh(Field field, auto* board, int wave) {
    const int total = board->TotalWave();
    if (wave > total) return true;
    if (wave == total) return board->LevelEndCountdown() > 0;

    // Both aim rows are land lanes or both use RoofFire. Impact must precede refresh.
    const int delay = field.CommandDelay(field.AimRow(0));
    const int next = ANowTime(wave + 1);
    // Includes configured wavelengths and the last tick after the huge timer reaches zero.
    if (next != INT_MIN && next >= -delay) return true;
    if (wave % 10 == 9) {
        // RefreshCountdown can be held at <= 5 during the flag warning.
        const int huge = board->HugeWaveCountdown();
        return huge > 0 && huge <= delay;
    }
    // Natural refresh can be too close even before AvZ2 knows the next wave time.
    return board->RefreshCountdown() <= delay;
}

struct Shot {
    int row, aim_x, impact;
    static constexpr int radius = 115;
    static constexpr int damage = 1800;

    // https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Zombie.cpp#L8107-L8110
    static constexpr int kRightEdge = 800;
    // Allow for 220 cs of stationary dance frames (~25.5 px of aim drift).
    static constexpr int kLaunchRightMargin = 30;

    bool Covers(Field field, const Threat& t, int now, int max_left = kRightEdge) const {
        if (std::abs(t.row - row) > 1) return false;
        const int x = int(t.PredictAim(impact - now));
        const int cx = aim_x - 7;
        const int pitch = field.scene < 2 ? 100 : 85;
        // Both ordinates relative to the impact lane origin.
        int cy = 40, top = (t.row - row) * pitch - 30 + t.zombie->BulletOrdinate();
        if (field.Roof()) {
            const int grid = std::max(0, (cx - 120) / 80);
            cy += std::max(0, 5 - grid) * 20;
            top += std::max(0, 400 - x) / 4;
        }
        const int left = x + t.zombie->BulletAbscissa();
        if (left > max_left) return false;
        const int dx = std::max({0, left - cx, cx - left - t.zombie->HurtWidth()});
        const int dy = std::max({0, top - cy, cy - top - t.zombie->HurtHeight()});
        return dx * dx + dy * dy <= radius * radius;
    }

    bool CoversForLaunch(Field field, const Threat& t, int now) const {
        const int now_left = int(t.x) + t.zombie->BulletAbscissa();
        const bool inside = now_left <= kRightEdge && t.aim_speed >= 0;
        return Covers(field, t, now, inside ? kRightEdge : kRightEdge - kLaunchRightMargin);
    }

    void Deduct(Field field, std::vector<Threat>& threats, int now) const {
        for (auto& t : threats)
            if (t.hp > 0 && Covers(field, t, now))
                t.hp = std::max(0, t.hp - damage);
    }
};

// Slide over integer click pixels. The anchor's rectangle bounds the window,
// and the circle test narrows it for adjacent rows and roof height changes.
inline std::optional<Shot> BestShot(Field field, const Threat& anchor,
                                    const std::vector<Threat>& threats, int now) {
    const int row = field.AimRow(field.Half(anchor.row));
    const int delay = field.CommandDelay(row);
    const int left = int(anchor.PredictAim(delay)) + anchor.zombie->BulletAbscissa() + 7;
    const int right = left + anchor.zombie->HurtWidth();
    std::optional<Shot> best;
    int score = -1;
    const int center = (left + right) / 2;
    for (int x = std::max(0, left - Shot::radius); x <= std::min(799, right + Shot::radius); ++x) {
        Shot shot{row, x, now + delay};
        if (!shot.CoversForLaunch(field, anchor, now)) continue;
        int value = 0;
        for (const auto& t : threats)
            if (t.hp > 0 && shot.CoversForLaunch(field, t, now))
                value += std::min(t.hp, Shot::damage) * (HighRisk(t.type) ? 2 : 1);
        if (!best || value > score
            || (value == score && std::abs(x - center) < std::abs(best->aim_x - center))) {
            score = value;
            best = shot;
        }
    }
    return best;
}
} // namespace detail

class SmartCleanup {
public:
    struct Config : ThreatConfig {
        Config() { ignore_types = {ADIGGER_ZOMBIE, AIMP, ABUNGEE_ZOMBIE, ABALLOON_ZOMBIE}; }
        int target_wave = 0; // Zero binds to the wave at coroutine startup.
        // Strategy settings, measured from Launch, independent of wave time.
        int poll_interval_cs = 30, debounce_cs = 50, margin_cs = 50;
        int min_hold_time = 0, target_ready_cobs = 0, target_stored_ice = 0;
        int reserve_cobs = 0, critical_margin_cs = 30;
        bool allow_break_reserve = false;
        std::function<void()> on_cob_shortage, on_reserve_broken;
    };

    static ACoroutine Run(Config cfg) {
        const int current = ANowWave();
        if (cfg.target_wave > 0 && current != cfg.target_wave) co_return;
        const int wave = current;
        const int start = AGetMainObject()->GameClock();
        SmartCleanup session;
        while (ANowWave() == wave) {
            auto* board = AGetMainObject();
            const Field field = CurrentField();
            if (detail::ShouldCancelForRefresh(field, board, wave)) co_return;
            if (!session.Poll(cfg, field, board->GameClock(), start) && wave == board->TotalWave())
                co_return;
            co_await std::clamp(cfg.poll_interval_cs, 25, 50);
        }
    }

    static void Launch(Config cfg) {
        ACoFunctor{[cfg = std::move(cfg)] { return Run(cfg); }}();
    }

private:
    std::vector<detail::Shot> pending_;
    std::array<int, 2> next_{};
    bool clearing_ = false;

    bool Poll(const Config& cfg, Field field, int now, int start) {
        std::erase_if(pending_, [now](const auto& s) { return s.impact <= now; });
        auto threats = QueryThreats(cfg).threats;
        if (threats.empty()) return !pending_.empty();
        for (auto& s : pending_) s.Deduct(field, threats, now);
        int ready = CountReadyCobs();
        if (now - start >= cfg.min_hold_time && ready >= cfg.target_ready_cobs
            && CountStoredIce() >= cfg.target_stored_ice)
            clearing_ = true;

        // Damage changes eligibility but never the order of deadlines this tick.
        // Only scan click pixels for the first reachable anchor in that order.
        auto deadline = [&](const Threat& t) {
            return t.Deadline(field.CommandDelay(field.AimRow(field.Half(t.row))), cfg.margin_cs);
        };
        std::stable_sort(threats.begin(), threats.end(), [&](const Threat& a, const Threat& b) {
            return deadline(a) < deadline(b);
        });
        // Debounce subsequent polls, leaving room for two shots per half now.
        std::array<int, 2> used{};
        for (;;) {
            const bool reserve = ready <= cfg.reserve_cobs;
            bool shortage = false;
            std::optional<detail::Shot> chosen;
            int side = 0;
            for (const auto& t : threats) {
                const int h = field.Half(t.row);
                const int flight = field.CommandDelay(field.AimRow(h));
                const double ttc = t.Ttc();
                const bool rescue = reserve && cfg.allow_break_reserve && ttc <= flight + cfg.critical_margin_cs;
                if (!clearing_ && !rescue && ttc > flight + cfg.margin_cs) break;
                if (!t.hp || used[h] >= 2 || (!used[h] && now < next_[h])) continue;
                if (ready <= 0 || (reserve && !rescue)) {
                    shortage = true;
                    continue;
                }
                if (auto shot = detail::BestShot(field, t, threats, now)) {
                    chosen = shot;
                    side = h;
                    break;
                }
            }
            if (!chosen) {
                if (shortage && cfg.on_cob_shortage) cfg.on_cob_shortage();
                break;
            }
            const float col = chosen->aim_x / 80.f;
            const int index = field.Roof() ? aCobManager.RoofFire(chosen->row, col)
                                           : aCobManager.Fire(chosen->row, col);
            if (index < 0) {
                if (cfg.on_cob_shortage) cfg.on_cob_shortage();
                break;
            }
            --ready;
            ++used[side];
            next_[side] = now + cfg.debounce_cs;
            pending_.push_back(*chosen);
            chosen->Deduct(field, threats, now);
            if (reserve && cfg.on_reserve_broken) cfg.on_reserve_broken();
        }
        return true;
    }
};

} // namespace avz_auto

// SPDX-License-Identifier: GPL-3.0-only
#pragma once
#include <avz.h>

#include "safe_plant.hpp"
#include <utility>

// Gated repairs and a single, interruptible cob replacement per controller.
// AvZ2 src/avz_memory.cpp AGetCobRecoverTime (35/36 loading, 37 ready, 38 firing),
// avz_cob_manager.cpp EraseFromList/AutoSetList and avz_smart.cpp _UseSeed.
// https://github.com/vector-wlc/AsmVsZombies/tree/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/src
namespace avz_auto {

class AutoRepair {
public:
    // Thresholds are script policy. Positive absolute HP takes precedence.
    struct Target {
        int row, col;
        APlantType type;
        double hp_ratio = .5;
        int hp_threshold = 0;
    };
    struct Config {
        std::vector<Target> targets;
        int min_sun = 1000, danger_radius_px = 160, cell_cooldown_cs = 100;
        ThreatConfig filter;
        bool replace_cobs = true, allow_giants = false;
        int cob_replace_min_sun = 2000, cob_timeout_cs = 3000;
        double cob_hp_ratio = .5;
        int cob_hp_threshold = 0;
        std::function<void()> on_cob_abort;
    };

    void Start(Config cfg) {
        Stop();
        cfg_ = std::move(cfg);
        next_ = {};
        runner_.Start([this] { Tick(); });
    }
    void Stop() {
        runner_.Stop();
        if (job_) Finish(false);
    }
    bool Replacing() const { return job_.has_value(); }

private:
    struct Job {
        int row, col, expires;
    };
    Config cfg_;
    std::array<std::array<int, 10>, 7> next_{};
    std::optional<Job> job_;
    ATickRunner runner_;

    static bool Damaged(APlant& p, double ratio, int hp) {
        return p.Hp() < (hp > 0 ? hp : p.HpMax() * ratio);
    }

    void Finish(bool ok) {
        job_.reset();
        aCobManager.AutoSetList();
        if (!ok && cfg_.on_cob_abort) cfg_.on_cob_abort();
    }

    void Repair(int now) {
        if (cfg_.targets.empty() || AGetMainObject()->Sun() < cfg_.min_sun) return;
        const auto snapshot = QueryThreats(cfg_.filter);
        for (const auto& target : cfg_.targets) {
            const auto [row, col, type, ratio, hp] = target;
            if (!CurrentField().Valid(row, col) || now < next_[row][col]) continue;
            const bool support = type == ALILY_PAD || type == AFLOWER_POT;
            if (!support && type != APUMPKIN && type != ATALL_NUT && type != AWALL_NUT) continue;
            auto* p = AGetPlantPtr(row, col, type);
            if (!p || !Damaged(*p, ratio, hp)) continue;
            if (std::any_of(snapshot.threats.begin(), snapshot.threats.end(), [&](const Threat& t) {
                    return std::abs(t.row - row) <= 1 && HighRisk(t.type)
                        && std::abs(t.x - col * 80) <= cfg_.danger_radius_px;
                })) continue;
            if (detail::SelectCard(type).status != PlantStatus::kOk) continue;
            // Accept direct in-place upgrades when allowed. Never strip a loaded support.
            if (AAsm::GetPlantRejectType(type, row - 1, col - 1) != AAsm::NIL) {
                if (support && (AGetPlantPtr(row, col) || AGetPlantPtr(row, col, APUMPKIN)
                    || (col > 1 && AGetPlantPtr(row, col - 1, ACOB_CANNON)))) continue;
                SafeRemove(row, col, type);
            }
            next_[row][col] = now + cfg_.cell_cooldown_cs;
            SafePlant(type, row, col);
            return;
        }
    }

    // Before removing anything, require selected cards and budget both cells.
    bool Funded(int row, int col) const {
        // AAsm::IsSeedUsable calls SeedPacket::CanPickUp, which requires an
        // existing kernel pair (Board.cpp PlantingRequirementsMet). Only check
        // packet activation here. SafePlant checks the full rule after planting.
        auto* cob = AGetSeedPtr(ACOB_CANNON);
        auto kernel = detail::SelectCard(AKERNEL_PULT);
        if (!cob || !cob->IsUsable() || kernel.status != PlantStatus::kOk) return false;
        int cost = AGetSeedSunVal(cob) + 2 * kernel.cost;
        int base = detail::Carrier(CurrentField(), row, AKERNEL_PULT);
        if (base >= 0) {
            for (int c : {col, col + 1}) {
                if (AGetPlantPtr(row, c, base)) continue;
                auto card = detail::SelectCard(base);
                if (card.status != PlantStatus::kOk) return false;
                cost += card.cost;
            }
        }
        return AGetMainObject()->Sun() >= cost;
    }

    void Begin(int now) {
        if (!cfg_.replace_cobs || AGetMainObject()->Sun() < cfg_.cob_replace_min_sun
            || (!cfg_.allow_giants && DetectZombieProfile().tier != Profile::k00)) return;
        for (auto& p : aAlivePlantFilter) {
            if (p.Type() != ACOB_CANNON || (p.State() != 35 && p.State() != 36)
                || !Damaged(p, cfg_.cob_hp_ratio, cfg_.cob_hp_threshold)) continue;
            const int row = p.Row() + 1, col = p.Col() + 1;
            if (!CurrentField().Valid(row, col + 1) || !Funded(row, col)) continue;
            job_ = Job{row, col, now + cfg_.cob_timeout_cs};
            aCobManager.EraseFromList(row, col);
            SafeRemove(row, col, ACOB_CANNON);
            return;
        }
    }

    // The board is the source of truth between ticks. A copy becomes a new
    // object on morph, and a single original may need to cool before cell two.
    void Advance(int now) {
        const auto [row, col, expires] = *job_;
        if (now >= expires || AGetPlantPtr(row, col, ACOB_CANNON)) {
            Finish(false);
            return;
        }
        const int base = detail::Carrier(CurrentField(), row, AKERNEL_PULT);
        for (int c : {col, col + 1}) {
            if (base < 0 || AGetPlantPtr(row, c, base)) continue;
            if (AGetPlantPtr(row, c, AIMITATOR)) return;
            auto status = SafePlant(static_cast<APlantType>(base), row, c);
            if (status == PlantStatus::kRejected || status == PlantStatus::kInvalidCell) {
                Finish(false);
                return;
            }
            if (!AGetPlantPtr(row, c, base)) return;
        }
        for (int c : {col, col + 1}) {
            if (AGetPlantPtr(row, c, AKERNEL_PULT)) continue;
            if (AGetPlantPtr(row, c, AIMITATOR)) continue;
            if (AGetPlantPtr(row, c)) {
                Finish(false);
                return;
            }
            const auto status = SafePlant(AKERNEL_PULT, row, c);
            if (status == PlantStatus::kRejected || status == PlantStatus::kCarrierFailed
                || status == PlantStatus::kInvalidCell) {
                Finish(false);
                return;
            }
        }
        if (!AGetPlantPtr(row, col, AKERNEL_PULT) || !AGetPlantPtr(row, col + 1, AKERNEL_PULT))
            return;
        auto status = SafePlant(ACOB_CANNON, row, col);
        if (status != PlantStatus::kCardUnavailable && status != PlantStatus::kInsufficientSun)
            Finish(status == PlantStatus::kOk);
    }

    void Tick() {
        int now = AGetMainObject()->GameClock();
        if (!job_) Begin(now);
        if (job_) Advance(now);
        else Repair(now);
    }
};

} // namespace avz_auto

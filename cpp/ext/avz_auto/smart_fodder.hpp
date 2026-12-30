// SPDX-License-Identifier: GPL-3.0-only
#pragma once
#include <avz.h>

#include "safe_plant.hpp"
#include <cstdint>
#include <utility>

// Per-instance bait scheduling. AvZ2 avz_tick_runner.h and avz_pvz_struct.h
// provide fight-scoped ticks, GameClock and generation-bearing APlant::Id.
// https://github.com/vector-wlc/AsmVsZombies/tree/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/inc
namespace avz_auto {

class SmartFodder {
public:
    struct Config {
        std::vector<int> rows; // Empty selects all lanes.
        int col = 9;
        double trigger_x = 720;
        int shovel_delay_cs = 100, cell_cooldown_cs = 150;
        std::vector<APlantType> cards{APUFF_SHROOM, ASUN_SHROOM, AFLOWER_POT, ASCAREDY_SHROOM};
        ThreatConfig filter;
    };

    void Start(Config cfg) {
        Stop();
        cfg_ = std::move(cfg);
        cells_ = {};
        runner_.Start([this] { Tick(); });
    }
    void Stop() { runner_.Stop(); }

private:
    struct Cell {
        std::uint32_t id = 0;
        int type = -1, due = 0, next = 0;
    };
    Config cfg_;
    std::array<Cell, 7> cells_{};
    ATickRunner runner_;

    void Tick() {
        const auto field = CurrentField();
        const int col = cfg_.col, now = AGetMainObject()->GameClock();
        const auto snapshot = QueryThreats(cfg_.filter);
        for (int row = 1; row <= field.Rows(); ++row) {
            if (!field.Valid(row, col)) continue;
            auto& cell = cells_[row];
            if (cell.type >= 0) {
                if (now < cell.due) continue;
                auto* p = AGetPlantPtr(row, col, cell.type);
                if (p && p->Id() == cell.id
                    && (cell.type != AFLOWER_POT || (!AGetPlantPtr(row, col)
                        && !AGetPlantPtr(row, col, APUMPKIN))))
                    SafeRemove(row, col, cell.type);
                cell.type = -1;
                continue;
            }
            if (now < cell.next || (!cfg_.rows.empty()
                && std::find(cfg_.rows.begin(), cfg_.rows.end(), row) == cfg_.rows.end()))
                continue;
            if (std::none_of(snapshot.threats.begin(), snapshot.threats.end(), [&](const Threat& t) {
                    return t.row == row && HighRisk(t.type) && t.x <= cfg_.trigger_x;
                })) continue;
            // Original cards keep stable IDs. Never own a permanent support or shell.
            for (auto type : cfg_.cards) {
                if (type == ALILY_PAD || type == APUMPKIN || type >= AIMITATOR
                    || (type == AFLOWER_POT && (field.Roof() || field.Water(row)
                        || AGetPlantPtr(row, col, APUMPKIN)))) continue;
                APlant* p = nullptr;
                if (SafePlant(type, row, col, false, &p) != PlantStatus::kOk) continue;
                cell = {p->Id(), int(type), now + cfg_.shovel_delay_cs, now + cfg_.cell_cooldown_cs};
                break;
            }
        }
    }
};

} // namespace avz_auto

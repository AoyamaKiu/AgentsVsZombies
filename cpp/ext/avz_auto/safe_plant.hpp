// SPDX-License-Identifier: GPL-3.0-only
#pragma once
#include <avz.h>

#include "threat_query.hpp"

// Checked one-based placement and type-restricted removal.
// AvZ2 src/avz_memory.cpp AGetSeedIndex, ARemovePlant and avz_card.cpp _CardWithoutCheck
// https://github.com/vector-wlc/AsmVsZombies/tree/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/src
// Carrier rules: Lawn/Board.cpp CanPlantAt, Lawn/Plant.cpp IsAquatic, ImitaterMorph
// https://github.com/ruslan831/PlantsVsZombies-decompilation/tree/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn
namespace avz_auto {

enum class PlantStatus {
    kOk, kCardUnavailable, kNeedCarrier, kCarrierFailed, kRejected,
    kInvalidCell, kInsufficientSun, kCarrierPending
};

inline void SafeRemove(int row, int col, const std::vector<int>& types) {
    if (CurrentField().Valid(row, col))
        ARemovePlant(row, col, types);
}

inline void SafeRemove(int row, int col, int type) {
    SafeRemove(row, col, std::vector<int>{type});
}

namespace detail {
struct Card {
    int index = -1, cost = 0;
    PlantStatus status = PlantStatus::kCardUnavailable;
};

inline Card SelectCard(int type, bool allow_copy = true, bool copy_only = false) {
    Card result;
    for (int copy = copy_only; copy <= int(allow_copy); ++copy) {
        auto* seed = AGetSeedPtr(type, copy);
        if (!seed) continue;
        int cost = AGetSeedSunVal(seed);
        if (AGetMainObject()->Sun() < cost) {
            result.status = PlantStatus::kInsufficientSun;
            continue;
        }
        if (AIsSeedUsable(seed))
            return {AGetSeedIndex(type, copy) + 1, cost, PlantStatus::kOk};
    }
    return result;
}

inline int Carrier(Field field, int row, int type) {
    if (type == AFLOWER_POT || type == ALILY_PAD || type == ASEA_SHROOM
        || type == ATANGLE_KELP || type == AGRAVE_BUSTER || type == ACOFFEE_BEAN)
        return -1;
    return field.Roof() ? int(AFLOWER_POT) : field.Water(row) ? int(ALILY_PAD) : -1;
}

inline APlant* Place(int type, int row, int col, Card card) {
    if (AAsm::GetPlantRejectType(type, row - 1, col - 1) != AAsm::NIL)
        return nullptr;
    return ACard(card.index, row, col);
}
} // namespace detail

// Optional output identifies the actual planted object (possibly an untransformed copy).
inline PlantStatus SafePlant(APlantType card, int row, int col, bool allow_copy = true,
                             APlant** planted = nullptr) {
    if (planted) *planted = nullptr;
    const auto field = CurrentField();
    if (!field.Valid(row, col) || (card == ACOB_CANNON && col == 9))
        return PlantStatus::kInvalidCell;
    const bool copy_only = card >= AM_PEASHOOTER;
    const int type = copy_only ? int(card) - AM_PEASHOOTER : int(card);
    if (type < 0 || type >= AIMITATOR) return PlantStatus::kCardUnavailable;
    if ((field.Water(row) && type == APOTATO_MINE)
        || ((field.Roof() || field.Water(row)) && (type == ASPIKEWEED || type == ASPIKEROCK)))
        return PlantStatus::kRejected;
    // Cattails consume their lily pad and can still be shelled in place.
    const bool shell_cattail = type == APUMPKIN && field.Water(row) && AGetPlantPtr(row, col, ACATTAIL);
    const int carrier = shell_cattail ? -1 : detail::Carrier(field, row, type);
    auto target = detail::SelectCard(type, copy_only || allow_copy, copy_only);
    if (carrier >= 0 && !AGetPlantPtr(row, col, carrier)) {
        if (AGetPlantPtr(row, col, AIMITATOR)) return PlantStatus::kCarrierPending;
        const auto base = detail::SelectCard(carrier);
        if (base.status == PlantStatus::kCardUnavailable) return PlantStatus::kNeedCarrier;
        if (base.status != PlantStatus::kOk) return base.status;
        // Board::PlantingRequirementsMet requires an empty pad for cattail.
        if (type == ACATTAIL && carrier == ALILY_PAD) {
            auto* seed = AGetSeedPtr(ACATTAIL);
            if (!seed || !seed->IsUsable()) return PlantStatus::kCardUnavailable;
            target.cost = AGetSeedSunVal(seed);
            target.status = PlantStatus::kOk;
        }
        if (target.status != PlantStatus::kOk) return target.status;
        if (AGetMainObject()->Sun() < base.cost + target.cost) return PlantStatus::kInsufficientSun;
        auto* p = detail::Place(carrier, row, col, base);
        if (!p) return PlantStatus::kCarrierFailed;
        if (p->Type() == AIMITATOR) return PlantStatus::kCarrierPending;
        target = detail::SelectCard(type, copy_only || allow_copy, copy_only);
    }
    if (target.status != PlantStatus::kOk) return target.status;
    auto* p = detail::Place(type, row, col, target);
    if (!p) return PlantStatus::kRejected;
    if (planted) *planted = p;
    return PlantStatus::kOk;
}

} // namespace avz_auto

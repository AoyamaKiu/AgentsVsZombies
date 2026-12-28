// In-process PvZ 1.0.0.1051 EN lineup placement and Cob Cannon reset helpers.
// All addresses and offsets verified against:
//   - external/pvztoolkit/src/data.cpp (data_1_0_0_1051_en, lines 417-605)
//   - external/pvztoolkit/src/pvz.cpp (asm_put_plant, SetLineup, ClearAllPlants, ClearGridItems)
//   - external/pvztoolkit/inc/lineup.h (may_sleep table, lines 27-32)
//   - external/AsmVsZombies/inc/avz_pvz_struct.h
//   - external/PlantsVsZombies-decompilation/Lawn/Plant.cpp (lines 1697, 4448)
//   - external/PlantsVsZombies-decompilation/LawnApp.cpp (line 643)
// License: GPL-3.0 (see cpp/LICENSE).

#include "pvz_lineup_ops.h"

#include "avz.h"

#include <algorithm>
#include <cstdint>

namespace agent_pvz {
namespace {

// Native PvZ 1.0.0.1051 EN addresses from external/pvztoolkit/src/data.cpp:417-605.
constexpr size_t kPlantStructSize = 0x14c;

// Plant state constant from external/AsmVsZombies/inc/avz_pvz_struct.h:596
// and external/PlantsVsZombies-decompilation/Lawn/Plant.cpp:1697.
constexpr int kStateCobCannonReady = 37;

// Mushroom sleep mask verbatim from external/pvztoolkit/inc/lineup.h:27-32.
constexpr bool kMaySleep[48] = {
    false, false, false, false, false, false, false, false, // 0..7
    true,  true,  true,  false, true,  true,  true,  true,  // 8..15
    false, false, false, false, false, false, false, false, // 16..23
    true,  false, false, false, false, false, false, true,  // 24..31
    false, false, false, false, false, false, false, false, // 32..39
    false, false, true,  false, false, false, false, false, // 40..47
};

void CallSetPlantSleeping(APlant* plant, bool sleeping) {
    if (!plant)
        return;
    uint32_t sleep_flag = sleeping ? 1u : 0u;
    // call_set_plant_sleeping = 0x0045e860 (eax=plant, push 0).
    // Matches external/pvztoolkit/src/pvz.cpp:1769-1771, 2163-2164.
    asm volatile(
        "movl %[plant], %%eax;"
        "pushl %[flag];"
        "movl $0x0045e860, %%ecx;"
        "call *%%ecx;"
        :
        : [plant] "rm"(plant), [flag] "rm"(sleep_flag)
        : ASaveAllRegister, "memory", "cc");
}

void CallDeleteGridItem(APlaceItem* item) {
    if (!item)
        return;
    // call_delete_grid_item = 0x0044d000 (esi=item).
    // Matches external/pvztoolkit/src/pvz.cpp:1602-1603.
    asm volatile(
        "movl %[item], %%esi;"
        "movl $0x0044d000, %%eax;"
        "call *%%eax;"
        :
        : [item] "rm"(item)
        : ASaveAllRegister, "memory", "cc");
}

void CallPutGrave(int row0, int col0) {
    // call_put_grave = 0x00426620 (push challenge, edi=row, ebx=col).
    // lawn=0x6a9ec0, board=+0x768, challenge=+0x160.
    // Matches external/pvztoolkit/src/pvz.cpp:1199-1204.
    asm volatile(
        "movl 0x6a9ec0, %%edx;"
        "movl 0x768(%%edx), %%edx;"
        "movl 0x160(%%edx), %%edx;"
        "pushl %%edx;"
        "movl %[row], %%edi;"
        "movl %[col], %%ebx;"
        "movl $0x00426620, %%eax;"
        "call *%%eax;"
        :
        : [row] "rm"(row0), [col] "rm"(col0)
        : ASaveAllRegister, "memory", "cc");
}

void CallPutLadder(int row0, int col0) {
    // call_put_ladder = 0x00408f40 (edi=row, push col, eax=board).
    // Matches external/pvztoolkit/src/pvz.cpp:1249-1253.
    asm volatile(
        "movl %[row], %%edi;"
        "pushl %[col];"
        "movl 0x6a9ec0, %%eax;"
        "movl 0x768(%%eax), %%eax;"
        "movl $0x00408f40, %%ecx;"
        "call *%%ecx;"
        :
        : [row] "rm"(row0), [col] "rm"(col0)
        : ASaveAllRegister, "memory", "cc");
}

} // namespace

void ClearGridItems(const std::vector<int>& types) {
    auto* main_obj = AGetMainObject();
    if (!main_obj)
        return;
    int count_max = main_obj->PlaceItemCountMax();
    auto* arr = main_obj->PlaceItemArray();
    for (int i = 0; i < count_max; ++i) {
        APlaceItem* item = arr + i;
        if (!item->IsDisappeared() &&
            std::find(types.begin(), types.end(), item->Type()) != types.end()) {
            CallDeleteGridItem(item);
        }
    }
}

void ClearAllPlants() {
    auto* main_obj = AGetMainObject();
    if (!main_obj)
        return;
    int count_max = main_obj->PlantCountMax();
    auto* arr = main_obj->PlantArray();
    for (int i = 0; i < count_max; ++i) {
        APlant* p = arr + i;
        if (p->Rank() && p->Index() == i && !p->IsDisappeared() && !p->IsCrushed()) {
            AAsm::RemovePlant(p);
        }
    }
}

APlant* PutPlantNative(int row0, int col0, int type, bool imitater) {
    if (row0 < 0 || row0 > 5 || col0 < 0 || col0 > 8 || type < 0 || type > 47)
        return nullptr;
    // Upgrade plants (40..47) cannot be imitated in PvZ.
    if (type >= 40)
        imitater = false;

    int arg_type = imitater ? 48 : type;
    int arg_im = imitater ? type : -1;
    APlant* placed = nullptr;

    // Matches external/pvztoolkit/src/pvz.cpp:984-1035.
    // call_put_plant = 0x0040d120(push im, push type, eax=row, push col, push board) -> eax=plant*
    // Use ebx instead of ebp for board pointer to preserve frame pointer.
    auto* board = AGetMainObject();
    if (!board)
        return nullptr;
    asm volatile(
        "pushl %[arg_im];"
        "pushl %[arg_type];"
        "movl %[row], %%eax;"
        "pushl %[col];"
        "pushl %[board];"
        "movl $0x0040d120, %%edx;"
        "call *%%edx;"
        "movl %%eax, %[out];"
        : [out] "=m"(placed)
        : [arg_im] "rm"(arg_im),
          [arg_type] "rm"(arg_type),
          [row] "rm"(row0),
          [col] "rm"(col0),
          [board] "rm"(board)
        : ASaveAllRegister, "memory", "cc");

    if (imitater && placed) {
        // Compute target slot address before ImitaterMorph (pvz.cpp:1016-1031).
        // call_put_plant_imitater = 0x00466b80 (esi=im_plant).
        uintptr_t base_arr = reinterpret_cast<uintptr_t>(board->PlantArray());
        uint32_t next_pos = board->PlantNext();
        APlant* morphed = reinterpret_cast<APlant*>(base_arr + next_pos * kPlantStructSize);

        asm volatile(
            "movl %[im_plant], %%esi;"
            "movl $0x00466b80, %%eax;"
            "call *%%eax;"
            :
            : [im_plant] "rm"(placed)
            : ASaveAllRegister, "memory", "cc");
        placed = morphed;
    }

    return placed;
}

std::pair<int, int> ResetAllCobCannonsReady() {
    int total = 0;
    int reset = 0;
    auto* main_obj = AGetMainObject();
    if (!main_obj)
        return {0, 0};
    int count_max = main_obj->PlantCountMax();
    auto* arr = main_obj->PlantArray();
    for (int i = 0; i < count_max; ++i) {
        APlant* p = arr + i;
        if (p->Rank() && p->Index() == i && !p->IsDisappeared() && !p->IsCrushed() && p->Type() == ACOB_CANNON) {
            ++total;
            if (p->State() != kStateCobCannonReady || p->StateCountdown() != 0) {
                p->State() = kStateCobCannonReady;
                p->StateCountdown() = 0;
                ++reset;
            }
        }
    }
    return {total, reset};
}

PlacementStats ApplyLineupToBoard(const RunConfig& cfg) {
    PlacementStats stats;
    auto* main_obj = AGetMainObject();
    if (!main_obj)
        return stats;

    // 0. Clear existing grid items (grave=1, crater=2, ladder=3, rake=11) and all plants.
    //    Matches external/pvztoolkit/src/pvz.cpp:2108-2109.
    ClearGridItems({1, 2, 3, 11});
    ClearAllPlants();

    const bool is_day_scene = (cfg.scene == 0 || cfg.scene == 2 || cfg.scene == 4);

    // 1. Base layer: Lily Pad (16) and Flower Pot (33).
    for (const auto& cell : cfg.lineup_cells) {
        if (cell.base == BaseType::LilyPad) {
            if (PutPlantNative(cell.row - 1, cell.col - 1, ALILY_PAD, cell.base_im))
                ++stats.plants_placed;
        } else if (cell.base == BaseType::FlowerPot) {
            if (PutPlantNative(cell.row - 1, cell.col - 1, AFLOWER_POT, cell.base_im))
                ++stats.plants_placed;
        }
    }

    // 2. Main plant layer (excluding 16=lily, 33=pot, 30=pumpkin, 35=coffee).
    //    Matches external/pvztoolkit/src/pvz.cpp:2133-2180.
    for (const auto& cell : cfg.lineup_cells) {
        int pt = cell.plant;
        if (pt < 0 || pt > 47 || pt == ALILY_PAD || pt == AFLOWER_POT ||
            pt == APUMPKIN || pt == ACOFFEE_BEAN) {
            continue;
        }
        APlant* p = PutPlantNative(cell.row - 1, cell.col - 1, pt, cell.imitater);
        if (!p)
            continue;
        ++stats.plants_placed;

        // Wake sleeping mushrooms on daytime scenes (DE=0, PE=2, RE=4).
        if (is_day_scene && kMaySleep[pt] && cell.wake) {
            CallSetPlantSleeping(p, false);
        }

        // Grow Potato Mine (4) and Sun-shroom (9) immediately (StateCountdown = 1 at +0x54).
        // Matches external/pvztoolkit/src/pvz.cpp:2169-2179.
        if (pt == APOTATO_MINE || pt == ASUN_SHROOM) {
            p->StateCountdown() = 1;
        }
    }

    // 3. Pumpkin layer (30).
    for (const auto& cell : cfg.lineup_cells) {
        if (cell.pumpkin) {
            if (PutPlantNative(cell.row - 1, cell.col - 1, APUMPKIN, cell.pumpkin_im))
                ++stats.plants_placed;
        }
    }

    // 4. Coffee Bean layer (35).
    for (const auto& cell : cfg.lineup_cells) {
        if (cell.coffee) {
            if (PutPlantNative(cell.row - 1, cell.col - 1, ACOFFEE_BEAN, cell.coffee_im))
                ++stats.plants_placed;
        }
    }

    // 5. Grave layer.
    for (const auto& cell : cfg.lineup_cells) {
        if (cell.grave) {
            CallPutGrave(cell.row - 1, cell.col - 1);
            ++stats.graves_placed;
        }
    }

    // 6. Ladder layer.
    for (const auto& cell : cfg.lineup_cells) {
        if (cell.ladder) {
            CallPutLadder(cell.row - 1, cell.col - 1);
            ++stats.ladders_placed;
        }
    }

    // 7. Reset all Cob Cannons to READY (37) with zero countdown.
    auto [cob_count, cobs_reset] = ResetAllCobCannonsReady();
    stats.cob_count = cob_count;
    stats.cobs_reset = cobs_reset;
    return stats;
}

int CountLivePlants() {
    auto* main_obj = AGetMainObject();
    if (!main_obj)
        return 0;
    int count = 0;
    int count_max = main_obj->PlantCountMax();
    auto* arr = main_obj->PlantArray();
    for (int i = 0; i < count_max; ++i) {
        if (arr[i].Rank() && arr[i].Index() == i && !arr[i].IsDisappeared() && !arr[i].IsCrushed())
            ++count;
    }
    return count;
}

int CountLiveCobs() {
    auto* main_obj = AGetMainObject();
    if (!main_obj)
        return 0;
    int count = 0;
    int count_max = main_obj->PlantCountMax();
    auto* arr = main_obj->PlantArray();
    for (int i = 0; i < count_max; ++i) {
        if (arr[i].Rank() && arr[i].Index() == i && !arr[i].IsDisappeared() &&
            !arr[i].IsCrushed() && arr[i].Type() == ACOB_CANNON)
            ++count;
    }
    return count;
}

void ForceBackToMain() {
    auto* pvz = AGetPvzBase();
    if (!pvz)
        return;
    int ui = pvz->GameUi();
    // Safe on LEVEL_INTRO(2), PLAYING(3), ZOMBIES_WON(4).
    if (ui != 2 && ui != 3 && ui != 4)
        return;
    // LawnApp::DoBackToMain = 0x0044feb0 (eax=LawnApp*).
    // Matches external/PlantsVsZombies-decompilation/LawnApp.cpp:643,
    // external/AsmVsZombies/src/avz_asm.cpp:964.
    asm volatile(
        "movl %[pvz], %%eax;"
        "movl $0x0044feb0, %%ecx;"
        "call *%%ecx;"
        :
        : [pvz] "rm"(pvz)
        : ASaveAllRegister, "memory", "cc");
}

void AdvanceTitleScreen() {
    auto* pvz = AGetPvzBase();
    if (!pvz || pvz->GameUi() != 0)
        return;
    // LawnApp::LoadingCompleted = 0x00452cb0 (ecx=LawnApp*).
    // Matches external/PlantsVsZombies-decompilation/LawnApp.cpp:1765-1775
    // and external/AsmVsZombies/src/avz_asm.cpp:927-933.
    asm volatile(
        "movl %[pvz], %%ecx;"
        "movl $0x00452cb0, %%eax;"
        "call *%%eax;"
        :
        : [pvz] "rm"(pvz)
        : ASaveAllRegister, "memory", "cc");
}

bool SetBackgroundRunning(bool enable) {
    // PvZ 1.0.0.1051 EN background_running patch verified at:
    //   external/pvztoolkit/src/data.cpp:576
    //   external/pvztoolkit/src/pvz.cpp:101, 2542-2548
    // Original: 0x2e74 (je +0x2e); Patched: 0x00eb (jmp +0x00).
    constexpr uintptr_t kBgRunningAddr = 0x0054eba8;
    constexpr uint16_t kBgOrig = 0x2e74;
    constexpr uint16_t kBgPatch = 0x00eb;

    auto* target = reinterpret_cast<uint16_t*>(kBgRunningAddr);
    const uint16_t expected = enable ? kBgOrig : kBgPatch;
    const uint16_t desired = enable ? kBgPatch : kBgOrig;
    if (*target == desired)
        return false;
    if (*target != expected)
        return false;

    DWORD old_prot = 0;
    if (!VirtualProtect(target, sizeof(uint16_t), PAGE_EXECUTE_READWRITE, &old_prot))
        return false;
    *target = desired;
    DWORD ignored = 0;
    VirtualProtect(target, sizeof(uint16_t), old_prot, &ignored);
    FlushInstructionCache(GetCurrentProcess(), target, sizeof(uint16_t));
    return true;
}

} // namespace agent_pvz

// SPDX-License-Identifier: GPL-3.0-only
// Synthetic frames, no game or injection. See cpp/README.md for build flags.
#include "avz.h"
#include "../telemetry.h"
#include <cassert>
#include <iostream>

using namespace agent_pvz;
using namespace agent_pvz::telemetry;

namespace {
std::vector<json::Value> events;
const json::Value* Find(std::string_view kind, int clock) {
    for (const auto& event : events) {
        auto* key = event.get("kind");
        if (!key) key = event.get("event");
        if (key->str_val == kind && event.get("clock")->as_int() == clock) return &event;
    }
    return nullptr;
}

// Storage for the AvZ views, which have no public owning constructors.
template<class T, int count = 1>
T* Storage() {
    alignas(std::max_align_t) static unsigned char data[sizeof(T) * count]{};
    return reinterpret_cast<T*>(data);
}
} // namespace

void agent_pvz::WriteTelemetryLine(const std::string& line, bool) {
    std::string err;
    json::Value event;
    assert(json::Parse(line, event, err));
    std::cout << line << '\n';
    events.push_back(std::move(event));
}

int main() {
    auto& b = *Storage<AMainObject>();
    auto* plants = Storage<APlant, 10>();
    auto* zombies = Storage<AZombie, 3>();
    auto* shots = Storage<AProjectile, 2>();
    // external/AsmVsZombies/inc/avz_pvz_struct.h AMainObject array pointers.
    b.MRef<APlant*>(0xac) = plants;
    b.MRef<AZombie*>(0x90) = zombies;
    b.MRef<AProjectile*>(0xc8) = shots;
    b.PlantLimit() = b.PlantCountMax() = 10;
    b.ZombieLimit() = b.ZombieCountMax() = 3;
    b.ProjectileLimit() = b.ProjectileCountMax() = 2;
    b.Scene() = 2;
    b.Wave() = 1;
    b.TotalWave() = 20;
    b.InitialCountdown() = b.RefreshCountdown() = 700;
    b.GameClock() = 100;
    zombies[0].Id() = 0xfffe0000;
    zombies[0].AtWave() = -2;
    // external/PlantsVsZombies-decompilation/Lawn/Zombie.h:131-140
    zombies[0].MRef<int>(0xc8) = 123;
    zombies[0].MRef<int>(0xcc) = 234;
    zombies[0].MRef<int>(0xd0) = 345;
    zombies[0].MRef<int>(0xd4) = 456;
    zombies[0].MRef<int>(0xdc) = 567;
    zombies[0].MRef<int>(0xe0) = 678;
    zombies[1].Id() = 1; // free list
    zombies[2].Id() = 0x10002;
    zombies[2].State() = 1; // dying

    auto add = [&](int slot, int type, int col) -> APlant& {
        auto& p = plants[slot];
        p.Id() = 0x10000 + slot;
        p.Type() = type;
        p.Hp() = 100;
        p.Col() = col;
        p.Xi() = 40 + col * 80;
        return p;
    };
    add(0, ACOB_CANNON, 0).State() = 37;
    add(1, ACOB_CANNON, 2).State() = 37;
    add(2, APUMPKIN, 0);
    RunConfig cfg;
    cfg.lineup_cells.push_back({.plant = ACOB_CANNON, .pumpkin = true});
    cfg.sampling_rules.merge_window_cs = 0;
    cfg.sampling_rules.extra_probes.push_back({1, 0, "中文\"探针"});
    cfg.sampling_rules.capture_incidents = true;
    cfg.sampling_rules.incidents_dir = "unused";
    Start(b, cfg, 1);
    assert(events.empty());
    // Lawn/Plant.h:162-163,184. Two identical targets, reversed launch slots.
    for (int i = 0; i < 2; ++i) {
        plants[i].State() = 38;
        plants[i].MRef<int>(0x80) = 633;
        plants[i].MRef<int>(0x84) = 205;
    }
    plants[2].Id() = 0x20002; // script replacement
    add(3, AIMITATOR, 4).MRef<int>(0x138) = ACHERRY_BOMB;
    add(4, AICE_SHROOM, 5).IsSleeping() = true;
    add(5, ACOFFEE_BEAN, 5).ExplodeCountdown() = 1;
    After(b);
    auto count = events.size();
    Before(b);
    After(b);
    assert(events.size() == count);
    assert(Find("script_removed", 100));
    assert(Find("cob", 100)->get("target_row")->as_int() == 2);

    ++b.GameClock();
    b.RefreshCountdown() = 200;
    plants[3].Id() = 0;
    auto& cherry = add(6, ACHERRY_BOMB, 4);
    cherry.MRef<int>(0x138) = AIMITATOR;
    cherry.ExplodeCountdown() = 1;
    plants[4].MushroomCountdown() = 1;
    plants[5].ExplodeCountdown() = 0;
    // Lawn/Projectile.h:30-35,50-51. GameObject.h:14-22 mRow defaults to 0.
    for (int i = 0; i < 2; ++i) {
        auto& q = shots[i];
        q.Id() = 0x30000 + i;
        q.Type() = 11;
        q.MRef<float>(0x44) = -8;
        q.MRef<float>(0x30) = plants[1 - i].Xi() - 44;
        q.MRef<float>(0x80) = 593;
        q.CobTargetRow() = 1;
    }
    Before(b);
    assert(!Find("plant", 101));
    assert(!Find("plant_lost", 100));
    const auto& sample = Find("extra_probe", 100)->get("zombies")->arr_val;
    assert(sample.size() == 1 && sample[0].arr_val[0].num_val == 0xfffe0000);
    const auto& fields = sample[0].arr_val;
    assert(fields.size() == 13 && fields[6].as_int() == -2);
    assert(fields[3].as_int() == 123 && fields[4].as_int() == 234);
    assert(fields[9].as_int() == 345 && fields[10].as_int() == 456);
    assert(fields[11].as_int() == 567 && fields[12].as_int() == 678);
    After(b);

    ++b.GameClock();
    plants[6].Id() = 0;
    plants[4].IsSleeping() = false;
    plants[4].MushroomCountdown() = 0;
    plants[4].ExplodeCountdown() = 1;
    for (int i = 0; i < 2; ++i) shots[i].MRef<float>(0x44) = 8;
    Before(b);
    After(b);
    ++b.GameClock();
    plants[0].IsCrushed() = true;
    plants[4].Id() = 0;
    shots[0].Id() = 0x40000;
    shots[1].Id() = 0;
    b.Wave() = 2;
    Before(b);
    After(b);
    ++b.GameClock();
    Before(b);
    After(b);
    End(false);
    assert(Find("wave_refresh", 103)->get("trigger_mode")->str_val == "hp_threshold");
    assert(Find("special", 102)->get("op_id")->as_int() == Find("plant", 100)->get("op_id")->as_int());
    assert(Find("special", 103)->get("parent_op_id")->as_int() == Find("wakeup", 102)->get("op_id")->as_int());
    assert(Find("plant_lost", 103) && !Find("incident_capture", 103)->get("ok")->as_bool());
    int owners = 0, cobs = 0;
    for (const auto& e : events) {
        if (e.get("event")->str_val != "op_impact" || e.get("clock")->as_int() != 103) continue;
        if (e.get("pre_zombies")) {
            ++owners;
            assert(e.get("pre_clock")->as_int() == 102 && e.get("post_clock")->as_int() == 104);
        }
        if (e.get("kind")->str_val == "cob") {
            ++cobs;
            assert(e.get("cob_id")->as_int() + e.get("projectile_id")->as_int() == 0x40001);
        }
    }
    assert(owners == 1 && cobs == 2);

    events.clear();
    cfg.sampling_rules.merge_window_cs = 5;
    assert(cfg.sampling_rules.damage_merge_window_cs == 50);
    cfg.sampling_rules.extra_probes.clear();
    b.GameClock() = 100; // same clock in another round
    Start(b, cfg, 2);
    add(7, ASQUASH, 6).State() = 6; // Lawn/Plant.h:28-35
    plants[7].StateCountdown() = 6;
    b.RefreshCountdown() = 2;
    After(b);
    ++b.GameClock();
    plants[7].StateCountdown() = 5;
    plants[2].Hp() -= 1;
    Before(b);
    add(8, AJALAPENO, 7).ExplodeCountdown() = 1;
    After(b);
    ++b.GameClock();
    plants[2].Hp() -= 1;
    plants[8].Id() = 0;
    ++b.Wave();
    Before(b);
    After(b);
    while (b.GameClock() < 107) {
        ++b.GameClock();
        if (b.GameClock() >= 106) plants[8].Id() = 0;
        Before(b);
        if (b.GameClock() == 105 || b.GameClock() == 106) {
            auto& pepper = add(8, AJALAPENO, 7);
            pepper.Id() = b.GameClock() == 105 ? 0x20008 : 0x30008;
            pepper.ExplodeCountdown() = 1;
        }
        After(b);
    }
    while (b.GameClock() < 204) {
        ++b.GameClock();
        if (b.GameClock() == 152 || b.GameClock() == 203)
            --plants[2].Hp();
        Before(b);
        After(b);
    }
    End(false);
    assert(Find("wave_refresh", 102)->get("trigger_mode")->str_val == "script_forced");
    auto* damage = Find("plant_damaged", 203);
    assert(damage && damage->get("layer")->str_val == "armor" && damage->get("damage")->as_int() == 3);
    assert(damage->get("first_clock")->as_int() == 101 && damage->get("last_clock")->as_int() == 152);
    auto* next_damage = Find("plant_damaged", 204);
    assert(next_damage && next_damage->get("damage")->as_int() == 1);
    int damage_count = 0;
    for (const auto& ev : events)
        if (ev.get("kind") && ev.get("kind")->str_val == "plant_damaged") ++damage_count;
    assert(damage_count == 2);
    auto* squash = Find("squash", 101);
    assert(squash && squash->get("pre_clock")->as_int() == 100 && squash->get("post_clock")->as_int() == 107);
    const int snapshot = squash->get("snapshot_id")->as_int();
    assert(snapshot == Find("special", 102)->get("snapshot_id")->as_int());
    assert(snapshot == Find("special", 106)->get("snapshot_id")->as_int());
    assert(snapshot != Find("special", 107)->get("snapshot_id")->as_int());

    events.clear();
    cfg.sampling_rules.enabled = false;
    Start(b, cfg, 3);
    Before(b);
    After(b);
    End(true);
    assert(events.empty());
    Log(3, false, "not ready\n\"test\"");
    Log(3, true, "empty list");
    assert(events.size() == 2 && Find("avz_warn", 0) && Find("avz_error", 0));

    events.clear();
    cfg.sampling_rules.enabled = true;
    cfg.sampling_rules.merge_window_cs = 0;
    b.GameClock() = 200;
    b.RefreshCountdown() = 201;
    auto& hammer = zombies[0];
    hammer.State() = 70;
    hammer.Type() = AGARGANTUAR;
    hammer.Abscissa() = 600;
    hammer.MRef<int>(0xa4) = 80; // Lawn/Zombie.h:118 attack rectangle width
    Start(b, cfg, 4);
    auto& ash = add(9, ACHERRY_BOMB, 7);
    ash.HurtWidth() = 80;
    ash.ExplodeCountdown() = 50;
    After(b);
    ++b.GameClock();
    b.RefreshCountdown() = 200;
    ash.Id() = 0;
    auto& bungee = zombies[1];
    bungee.Id() = 0x30001;
    bungee.Type() = ABUNGEE_ZOMBIE;
    bungee.MRef<uint32_t>(0x128) = plants[2].Id(); // Lawn/Zombie.h:153
    plants[2].BungeeState() = 1;
    Before(b);
    After(b);
    ++b.GameClock();
    ++b.Wave();
    Before(b);
    After(b);
    End(false);
    assert(Find("wave_refresh", 202)->get("trigger_mode")->str_val == "timeout");
    assert(Find("squished_special", 201));
    auto* lost = Find("plant_lost", 201);
    assert(lost && lost->get("cause")->str_val == "bungee" && lost->get("confidence")->str_val == "high");
    assert(!Find("incident_capture", 201));
}

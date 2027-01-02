// SPDX-License-Identifier: GPL-3.0-only
// Synthetic frames, no game or injection. See cpp/README.md for build flags.
#include "avz.h"
#include "../checkpoints.h"
#include "../cob_init.h"
#include "../telemetry.h"
#include <cassert>
#include <filesystem>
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
    // Default purple-card monitoring: ACOB_CANNON (47) at 1-1 triggers fail-fast.
    assert(CoreLossTriggered());
    const auto& loss1 = LastCoreLoss();
    assert(loss1.wave == 2 && loss1.clock == 103 && loss1.row == 1 && loss1.col == 1);
    assert(loss1.plant_type == ACOB_CANNON && loss1.cause == "crushed");
    std::ostringstream detail_oss;
    WriteLossDetailJson(detail_oss, loss1);
    std::string detail_err;
    json::Value detail_val;
    assert(json::Parse(detail_oss.str(), detail_val, detail_err));
    assert(detail_val.get("row")->as_int() == 1 && detail_val.get("col")->as_int() == 1);
    assert(detail_val.get("plant_type")->as_int() == ACOB_CANNON);
    assert(detail_val.get("cause")->str_val == "crushed");
    assert(detail_val.get("attacker_type") != nullptr);
    assert(detail_val.get("attacker_wave") != nullptr);
    assert(detail_val.get("attacker_x") != nullptr);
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
    plants[2].BungeeState() = 2; // RISING_WITH_BUNGEE triggers loss
    ++b.Wave();
    Before(b);
    After(b);
    End(false);
    assert(Find("wave_refresh", 202)->get("trigger_mode")->str_val == "timeout");
    assert(Find("squished_special", 201));
    // BungeeState()==1 must NOT trigger loss; BungeeState()==2 triggers loss.
    assert(!Find("plant_lost", 201));
    auto* lost = Find("plant_lost", 202);
    assert(lost && lost->get("cause")->str_val == "bungee" && lost->get("confidence")->str_val == "high");
    // APUMPKIN (armor) dying on a monitored cell must NOT trigger fail-fast.
    assert(!CoreLossTriggered());
    assert(!Find("incident_capture", 201));

    // ---- Fail-Fast synthetic tests ----
    auto reset_plants = [&]() {
        for (int i = 0; i < 10; ++i) {
            plants[i].Id() = 0;
            plants[i].Type() = 0;
            plants[i].Row() = 0;
            plants[i].Col() = 0;
            plants[i].Hp() = 0;
            plants[i].State() = 0;
            plants[i].IsCrushed() = false;
            plants[i].MRef<bool>(0x141) = false;
            plants[i].BungeeState() = 0;
            plants[i].MRef<int>(0x138) = 0;
        }
        for (int i = 0; i < 3; ++i) {
            zombies[i].Id() = 0;
            zombies[i].Type() = 0;
            zombies[i].State() = 0;
            zombies[i].MRef<uint32_t>(0x128) = 0;
        }
        for (int i = 0; i < 2; ++i) {
            shots[i].Id() = 0;
        }
    };

    // Helper to place a plant at 1-based (row, col).
    auto add_rc = [&](int slot, int type, int row1, int col1, int hp = 300) -> APlant& {
        auto& p = plants[slot];
        p.Id() = 0x50000 + slot;
        p.Type() = type;
        p.Row() = row1 - 1;
        p.Col() = col1 - 1;
        p.Xi() = 40 + (col1 - 1) * 80;
        p.HurtWidth() = 80;
        p.Hp() = hp;
        p.IsCrushed() = false;
        p.MRef<bool>(0x141) = false;
        p.BungeeState() = 0;
        return p;
    };

    // A resume protects the lineup and cannon cooldowns for the entire session.
    for (bool lineup : {false, true}) {
        for (bool cobs : {false, true}) {
            RunConfig options;
            options.reset_lineup_each_round = lineup;
            options.reset_cobs_each_round = cobs;
            for (int round : {1, 2, 3}) {
                auto check = [&](bool valid, bool place, bool reset, std::string_view reason) {
                    const auto setup = DecideRoundSetup(options, valid, round);
                    assert(setup.place_lineup == place && setup.reset_cobs == reset && setup.reason == reason);
                };
                options.resume_save_mode = true;
                check(false, false, false, "config_error");
                check(true, false, false, "resume_save");
                options.resume_save_mode = false;
                check(false, false, false, "config_error");
                if (round == 1)
                    check(true, true, true, "initial_round");
                else if (cobs)
                    check(true, lineup, true, "explicit_each_round");
                else if (lineup)
                    check(true, true, false, "lineup_replaced_no_reset");
                else
                    check(true, false, false, "carry_over");
            }
        }
    }

    {
        reset_plants();
        const int states[] = {35, 36, 37, 38, 35, 35, 35, 35, 35, 35};
        for (int i = 0; i < 10; ++i) {
            auto& p = add(i, i == 7 ? APUMPKIN : ACOB_CANNON, 0);
            p.State() = states[i];
            p.StateCountdown() = 500;
        }
        plants[4].StateCountdown() = 0;
        plants[5].IsCrushed() = true;
        plants[6].MRef<bool>(0x141) = true; // avz_pvz_struct.h: IsDisappeared
        plants[8].Id() = 0;
        plants[9].StateCountdown() = -1;
        RunConfig options;
        RoundInitialization init;
        const auto first = DecideRoundSetup(options, true, 1);
        assert(init.InitializeCobsForRound(b, 1, first));
        const auto& stats = init.stats;
        assert(stats.total == 6 && stats.changed == 1 && stats.unchanged == 4 && stats.skipped == 1);
        assert(stats.total == stats.changed + stats.unchanged + stats.skipped);
        for (int i = 0; i < 10; ++i) {
            assert(plants[i].State() == states[i]);
            assert(plants[i].StateCountdown() == (i == 9 ? -1 : i == 0 || i == 4 ? 0 : 500));
        }
        plants[0].StateCountdown() = 500;
        assert(!init.InitializeCobsForRound(b, 1, first));
        assert(plants[0].StateCountdown() == 500 && stats.changed == 1);
        options.reset_lineup_each_round = true;
        assert(init.InitializeCobsForRound(b, 2, DecideRoundSetup(options, true, 2)));
        assert(stats.changed == 0 && stats.skipped == 0);
        options.reset_cobs_each_round = true;
        assert(!init.InitializeCobsForRound(b, 2, DecideRoundSetup(options, true, 2)));
        assert(plants[0].StateCountdown() == 500);
        assert(init.InitializeCobsForRound(b, 3, DecideRoundSetup(options, true, 3)));
        assert(plants[0].StateCountdown() == 0 && stats.changed == 1);
    }

    // FF-1: Independent Lily Pad and Flower Pot death do NOT trigger fail-fast.
    events.clear();
    reset_plants();
    b.GameClock() = 300;
    b.Wave() = 3;
    b.RefreshCountdown() = 500;
    RunConfig ff_cfg;
    ff_cfg.sampling_rules.merge_window_cs = 0;
    ff_cfg.lineup_cells.push_back({.row = 3, .col = 6, .base = BaseType::LilyPad, .plant = -1});
    ff_cfg.lineup_cells.push_back({.row = 4, .col = 6, .base = BaseType::LilyPad, .plant = ALILY_PAD});
    ff_cfg.lineup_cells.push_back({.row = 1, .col = 5, .base = BaseType::FlowerPot, .plant = -1});
    ff_cfg.has_fail_fast_cells = true;
    ff_cfg.fail_fast_cells = {{3, 6}, {4, 6}, {1, 5}};
    add_rc(0, ALILY_PAD, 3, 6);
    add_rc(1, ALILY_PAD, 4, 6);
    add_rc(2, AFLOWER_POT, 1, 5);
    Start(b, ff_cfg, 5);
    ++b.GameClock();
    plants[0].Id() = 0;
    plants[1].Id() = 0;
    plants[2].Id() = 0;
    Before(b);
    After(b);
    End(false);
    assert(!CoreLossTriggered());

    // FF-2: Script Pass::Script shovel/replace of monitored cob does NOT trigger fail-fast.
    events.clear();
    reset_plants();
    b.GameClock() = 310;
    ff_cfg = RunConfig{};
    ff_cfg.sampling_rules.merge_window_cs = 0;
    ff_cfg.lineup_cells.push_back({.row = 2, .col = 1, .plant = ACOB_CANNON});
    add_rc(0, ACOB_CANNON, 2, 1).State() = 37;
    Start(b, ff_cfg, 6);
    plants[0].Id() = 0; // removed during script pass
    After(b);
    ++b.GameClock();
    Before(b);
    After(b);
    End(false);
    assert(Find("script_removed", 310));
    assert(!Find("plant_lost", 310));
    assert(!CoreLossTriggered());

    // FF-3: Monitored purple card BungeeState()==1 does NOT trigger; ==2 DOES trigger;
    // rescue (1 -> 0) stays alive with zero false alarms.
    events.clear();
    reset_plants();
    b.GameClock() = 320;
    ff_cfg = RunConfig{};
    ff_cfg.sampling_rules.merge_window_cs = 0;
    ff_cfg.lineup_cells.push_back({.row = 3, .col = 6, .base = BaseType::LilyPad, .plant = ACATTAIL});
    ff_cfg.lineup_cells.push_back({.row = 2, .col = 5, .plant = AGLOOM_SHROOM, .pumpkin = true});
    auto& cattail = add_rc(0, ACATTAIL, 3, 6);
    auto& gloom = add_rc(1, AGLOOM_SHROOM, 2, 5);
    add_rc(2, APUMPKIN, 2, 5);
    auto& b1 = zombies[0];
    b1.Id() = 0x60000;
    b1.Type() = ABUNGEE_ZOMBIE;
    b1.MRef<uint32_t>(0x128) = gloom.Id();
    Start(b, ff_cfg, 7);
    // Pumpkin on monitored gloom cell dies -> NO fail-fast.
    ++b.GameClock();
    plants[2].Hp() = 0;
    Before(b);
    After(b);
    assert(!CoreLossTriggered());
    // Gloom grabbed (state 1) -> NO loss, NO fail-fast.
    ++b.GameClock();
    gloom.BungeeState() = 1;
    Before(b);
    After(b);
    assert(Find("plant_lost", 321));
    assert(!CoreLossTriggered());
    // Gloom rescued (1 -> 0) -> still alive, NO fail-fast.
    ++b.GameClock();
    gloom.BungeeState() = 0;
    Before(b);
    After(b);
    assert(!Find("plant_lost", 323) && !CoreLossTriggered());
    // Cattail (43) grabbed (state 1) -> NO fail-fast, then state 2 -> TRIGGERS fail-fast!
    b1.MRef<uint32_t>(0x128) = cattail.Id();
    ++b.GameClock();
    cattail.BungeeState() = 1;
    Before(b);
    After(b);
    assert(!CoreLossTriggered());
    ++b.GameClock();
    cattail.BungeeState() = 2;
    Before(b);
    After(b);
    End(false);
    assert(!Find("plant_lost", 324));
    assert(Find("plant_lost", 325));
    assert(CoreLossTriggered());
    assert(LastCoreLoss().row == 3 && LastCoreLoss().col == 6);
    assert(LastCoreLoss().plant_type == ACATTAIL);
    assert(LastCoreLoss().cause == "bungee");
    assert(LastCoreLoss().has_attacker && LastCoreLoss().attacker_type == ABUNGEE_ZOMBIE);

    // FF-4: Explicit empty fail_fast_cells [] disables monitoring even for purple cards.
    events.clear();
    reset_plants();
    b.GameClock() = 340;
    ff_cfg = RunConfig{};
    ff_cfg.sampling_rules.merge_window_cs = 0;
    ff_cfg.has_fail_fast_cells = true;
    ff_cfg.fail_fast_cells.clear();
    ff_cfg.lineup_cells.push_back({.row = 1, .col = 1, .plant = ACOB_CANNON});
    add_rc(0, ACOB_CANNON, 1, 1);
    Start(b, ff_cfg, 8);
    ++b.GameClock();
    plants[0].IsCrushed() = true;
    Before(b);
    After(b);
    End(false);
    assert(Find("plant_lost", 341));
    assert(!CoreLossTriggered());

    // FF-5: Custom fail_fast_cells adds non-purple core plant and excludes removed purple card.
    events.clear();
    reset_plants();
    b.GameClock() = 350;
    ff_cfg = RunConfig{};
    ff_cfg.sampling_rules.merge_window_cs = 0;
    ff_cfg.has_fail_fast_cells = true;
    ff_cfg.fail_fast_cells = {{2, 4}};
    ff_cfg.lineup_cells.push_back({.row = 1, .col = 1, .plant = ACOB_CANNON});
    ff_cfg.lineup_cells.push_back({.row = 2, .col = 4, .plant = AUMBRELLA_LEAF});
    add_rc(0, ACOB_CANNON, 1, 1);
    add_rc(1, AUMBRELLA_LEAF, 2, 4);
    Start(b, ff_cfg, 9);
    // Removed purple card (1, 1) dies -> NO fail-fast.
    ++b.GameClock();
    plants[0].Id() = 0;
    Before(b);
    After(b);
    assert(!CoreLossTriggered());
    // Added non-purple core plant (2, 4) dies -> TRIGGERS fail-fast.
    ++b.GameClock();
    plants[1].Id() = 0;
    Before(b);
    After(b);
    End(false);
    assert(Find("plant_lost", 351));
    assert(CoreLossTriggered());
    assert(LastCoreLoss().row == 2 && LastCoreLoss().col == 4);
    assert(LastCoreLoss().plant_type == AUMBRELLA_LEAF);

    // FF-6: LoadRunConfig parses fail_on_core_loss and fail_fast_cells (omitted vs [] vs list).
    {
        auto tmp_dir = std::filesystem::temp_directory_path();
        auto write_and_load = [&](const std::string& name, const std::string& content, RunConfig& out) {
            auto p = tmp_dir / name;
            std::ofstream ofs(p, std::ios::binary | std::ios::trunc);
            ofs << content;
            ofs.close();
            SetEnvironmentVariableA("AGENT_PVZ_RUN_CONFIG", p.string().c_str());
            std::string err;
            bool ok = LoadRunConfig(out, err);
            std::filesystem::remove(p);
            return ok;
        };
        RunConfig parsed;
        assert(write_and_load("ff_omit.json", "{}", parsed));
        assert(!RunConfig{}.reset_cobs_each_round && !parsed.reset_cobs_each_round);
        assert(parsed.fail_on_core_loss == true && parsed.has_fail_fast_cells == false);
        RunConfig guard;
        assert(write_and_load("cobs.json", R"({"reset_cobs_each_round":true,"lineup_cells":[
            {"row":1,"col":1,"plant":47,"base":"none"},{"row":2,"col":1,"plant":null,"base":"lily_pad"}]})", guard));
        assert(guard.reset_cobs_each_round && guard.lineup_cells.size() == 2);
        for (auto bad : {R"({"reset_cobs_each_round":"true"})", R"({"resume_save_mode":1})",
                         R"({"reset_lineup_each_round":null})", R"({"scene":-1})", R"({"target_rounds":0})",
                         R"({"lineup_cells":{}})", R"({"lineup_cells":[{"row":1,"col":2,"plant":47},{"row":0,"col":1}]})",
                         R"({"game_speed":0})", R"({"lineup_cells":[{"row":1,"col":1}]})",
                         R"({"lineup_cells":[{"row":1,"col":1,"base":"unknown"}]})",
                         R"({"lineup_cells":[{"row":1,"col":1,"plant":47.5}]})", "{"}) {
            const bool valid = write_and_load("bad_config.json", bad, guard);
            const auto setup = DecideRoundSetup(guard, valid, 1);
            assert(!valid && !setup.place_lineup && !setup.reset_cobs);
            assert(std::string_view(setup.reason) == "config_error");
        }
        assert(parsed.initial_sun == 8000 && parsed.reset_card_cds_on_start == true);
        assert(parsed.checkpoints_dir.empty() && parsed.checkpoint_window == 5 && !parsed.PreserveSave(1));
        RunConfig resumed;
        assert(write_and_load("resume.json",
            R"({"checkpoints_dir":"checkpoints","checkpoint_window":2,"resume_save_mode":true,"target_rounds":3})",
            resumed));
        assert(resumed.PreserveSave(1) && !resumed.PreserveSave(2) && resumed.target_rounds == 3);
        assert(resumed.checkpoints_dir == "checkpoints" && resumed.checkpoint_window == 2);
        const auto dir = tmp_dir / ("avz_frames_" + std::to_string(GetCurrentProcessId()));
        assert(std::filesystem::create_directory(dir));
        resumed.checkpoints_dir = dir.string();
        std::deque<CheckpointEntry> window;
        std::error_code ec;
        auto save = [](const std::string& path) { std::ofstream(path, std::ios::binary) << "save"; };
        assert(SaveWaveCheckpoint(resumed, window, 1, 19, save, ec) == "r1_w19.dat");
        assert(SaveWaveCheckpoint(resumed, window, 1, 20, save, ec) == "r1_w20.dat");
        auto empty = [](const std::string& path) { std::ofstream file(path); };
        assert(SaveWaveCheckpoint(resumed, window, 2, 1, empty, ec).empty() && ec);
        assert(window.size() == 2 && std::filesystem::exists(dir / "r1_w19.dat"));
        assert(SaveWaveCheckpoint(resumed, window, 2, 2, save, ec) == "r2_w2.dat" && !ec);
        assert(window.size() == 2 && !std::filesystem::exists(dir / "r1_w19.dat"));
        assert(std::filesystem::file_size(dir / "r1_w20.dat") == 4);
        assert(std::filesystem::file_size(dir / "r2_w2.dat") == 4);
        resumed.checkpoint_window = 0;
        assert(SaveWaveCheckpoint(resumed, window, 2, 3, save, ec).empty());
        assert(!std::filesystem::exists(dir / "r2_w3.dat"));
        for (const auto& entry : window)
            std::filesystem::remove(entry.path);
        assert(std::filesystem::remove(dir));
        assert(!write_and_load("bad_window.json", R"({"checkpoint_window":-1})", resumed));
        assert(!write_and_load("bad_dir.json", R"({"checkpoints_dir":"中文"})", resumed));

        assert(write_and_load(
            "ff_empty.json",
            "{\"fail_on_core_loss\":false,\"fail_fast_cells\":[],\"initial_sun\":null,\"reset_card_cds_on_start\":false}",
            parsed));
        assert(parsed.fail_on_core_loss == false && parsed.has_fail_fast_cells == true && parsed.fail_fast_cells.empty());
        assert(parsed.initial_sun == -1 && parsed.reset_card_cds_on_start == false);

        assert(write_and_load("ff_sun_zero.json", "{\"initial_sun\":0}", parsed));
        assert(parsed.initial_sun == 0);
        assert(write_and_load("ff_sun_neg.json", "{\"initial_sun\":-1}", parsed));
        assert(parsed.initial_sun == -1);
        assert(write_and_load("ff_sun_custom.json", "{\"initial_sun\":5000}", parsed));
        assert(parsed.initial_sun == 5000);
        assert(!write_and_load("ff_sun_float.json", "{\"initial_sun\":12.5}", parsed));
        assert(!write_and_load("ff_sun_str.json", "{\"initial_sun\":\"8000\"}", parsed));

        assert(write_and_load("ff_list.json", "{\"fail_fast_cells\":[[2,3],[6,4],[2,3]]}", parsed));
        assert(parsed.fail_on_core_loss == true && parsed.has_fail_fast_cells == true);
        assert(parsed.fail_fast_cells.size() == 2);
        assert(parsed.fail_fast_cells[0].first == 2 && parsed.fail_fast_cells[0].second == 3);
        assert(parsed.fail_fast_cells[1].first == 6 && parsed.fail_fast_cells[1].second == 4);

        assert(!write_and_load("ff_bad.json", "{\"fail_fast_cells\":\"bad\"}", parsed));
        SetEnvironmentVariableA("AGENT_PVZ_RUN_CONFIG", nullptr);
    }

    // FF-7: Advancing 1 tick after CoreLossTriggered populates post_zombies on terminal plant_lost
    // and End(true) skips duplicate capture.
    events.clear();
    reset_plants();
    b.GameClock() = 360;
    b.Wave() = 4;
    b.RefreshCountdown() = 500;
    ff_cfg = RunConfig{};
    ff_cfg.sampling_rules.merge_window_cs = 0;
    ff_cfg.sampling_rules.capture_incidents = true;
    ff_cfg.sampling_rules.incidents_dir = "unused";
    ff_cfg.lineup_cells.push_back({.row = 1, .col = 1, .plant = ACOB_CANNON});
    add_rc(0, ACOB_CANNON, 1, 1);
    auto& z_post = zombies[0];
    z_post.Id() = 0x70000;
    z_post.Type() = AGARGANTUAR;
    z_post.Row() = 0;
    z_post.Abscissa() = 180.0f;
    z_post.Hp() = 3000;
    Start(b, ff_cfg, 10);
    // Tick 361: cob crushed -> triggers fail-fast at T=361
    ++b.GameClock();
    plants[0].IsCrushed() = true;
    Before(b);
    After(b);
    assert(CoreLossTriggered());
    // Tick 362 (T+1): BeforeTick flushes checkpoint with post_clock=362 and non-null post_zombies
    ++b.GameClock();
    z_post.Abscissa() = 175.0f;
    Before(b);
    After(b);
    Loss(&b);
    End(true);
    auto* ff7_lost = Find("plant_lost", 361);
    assert(ff7_lost != nullptr);
    assert(ff7_lost->get("pre_clock")->as_int() == 360);
    assert(ff7_lost->get("post_clock")->as_int() == 362);
    assert(ff7_lost->get("post_zombies") != nullptr && ff7_lost->get("post_zombies")->is_array());
    assert(ff7_lost->get("post_zombies")->arr_val.size() == 1);
    int ff7_captures = 0;
    for (const auto& ev : events) {
        if (ev.get("event")->str_val == "incident_capture") ++ff7_captures;
    }
    assert(ff7_captures == 1);
}

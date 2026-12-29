// SPDX-License-Identifier: GPL-3.0-only
// AvZ fields below are named accessors from external/AsmVsZombies/inc/
// avz_pvz_struct.h. Raw fields and enum references are relative to
// external/PlantsVsZombies-decompilation/. No game object pointer survives a tick.
#include "telemetry.h"
#include "avz.h"
#include <cmath>

namespace agent_pvz::telemetry {
namespace {
using Id = uint32_t;
using Stream = std::ostringstream;

// Sexy.TodLib/DataArray.h:11-12,83-84,117,142,152-156. Freed entries
// contain a free-list index. A slot alone is never an object identity.
bool Valid(auto& object, int i) {
    return object.Rank() && object.Index() == i && !object.IsDisappeared();
}

// Same full-ID check as APlant/AProjectile::FromId, scoped to this board.
// The caller may inspect terminal flags before discarding a dead object.
template<class T>
T* FindById(T* array, int count, Id id) {
    int index = id & 0xffff;
    return (id >> 16) && index < count && array[index].Id() == id ? array + index : nullptr;
}

enum Status { Chilled = 1, Frozen = 2, Eating = 4, Rising = 8, Throwing = 16,
              Crushed = 32, MindControlled = 64 };

struct ZombieSample {
    Id id;
    int row, type, hp, max_hp;
    float x;
    int from_wave, phase, flags, one_hp, one_max_hp, two_hp, two_max_hp;
    // Internal evidence only. Lawn/Zombie.h:118,153 (attack rect, target PlantID).
    int attack_x, attack_width;
    Id target;
};
struct Snapshot {
    int clock = -1;
    std::vector<ZombieSample> zombies;

    void Read(AMainObject& b) {
        clock = b.GameClock();
        zombies.clear();
        for (int i = 0; i < b.ZombieCountMax(); ++i) {
            auto& z = b.ZombieArray()[i];
            if (!Valid(z, i) || z.IsDead()) continue;
            const int phase = z.State();
            // ConstEnums.h:1216-1289 ZombiePhase. Mowered (3) is already
            // excluded by IsDead; there is no separate live mSquished in Zombie.h.
            // Lawn/Zombie.h:118-138,153: attack rect width, mind, max body, target.
            const int flags = (z.SlowCountdown() > 0 ? Chilled : 0) |
                (z.FreezeCountdown() > 0 ? Frozen : 0) | (z.IsEat() ? Eating : 0) |
                (phase == 14 || phase == 33 || phase == 50 ? Rising : 0) |
                (phase == 69 ? Throwing : 0) |
                (z.MRef<bool>(0xb8) ? MindControlled : 0);
            const int wave = z.AtWave();
            // Lawn/Zombie.h:131-140: body C8/CC, helm D0/D4, shield DC/E0.
            zombies.push_back({z.Id(), z.Row() + 1, z.Type(), z.Hp(), z.MRef<int>(0xcc),
                z.Abscissa(), wave < 0 ? wave : wave + 1, phase, flags,
                z.OneHp(), z.MRef<int>(0xd4), z.TwoHp(), z.MRef<int>(0xe0),
                int(z.Abscissa()) + z.AttackAbscissa(), z.MRef<int>(0xa4), z.MRef<Id>(0x128)});
        }
    }

    void Write(Stream& s) const {
        if (clock < 0) { s << "null"; return; }
        s << '[';
        bool first = true;
        for (const auto& z : zombies) {
            if (!first) s << ',';
            first = false;
            s << '[' << z.id << ',' << z.row << ',' << z.type << ',' << z.hp << ',' << z.max_hp
              << ',' << z.x << ',' << z.from_wave << ',' << z.phase << ',' << z.flags << ','
              << z.one_hp << ',' << z.one_max_hp << ',' << z.two_hp << ',' << z.two_max_hp << ']';
        }
        s << ']';
    }
};

struct Plant {
    Id id = 0;
    int type, row, col, x, width, hp, state, countdown, special, wake, imitater;
    bool sleeping;
    int op = 0, parent = 0;
    Id coffee_id = 0;
    const char* layer = nullptr;
    int damage = 0, first_damage = 0, last_damage = 0;
    ZombieSample damage_source{};

    bool SameCell(const Plant& p) const { return row == p.row && col == p.col; }
};

struct Shot {
    Id cob, projectile;
    int op, row, col, x, target_x, target_y, target_row;
    bool descending = false;
};

// One set of pre/post arrays per group. Only the first event owns the
// arrays. Hold the t+1 frame while waiting for a possible second landing.
struct Window {
    int first = -1, last = -1;
    Snapshot pre, post;
    std::vector<std::string> events;

    void Add(std::string event, int clock, const Snapshot& previous) {
        if (events.empty()) {
            first = clock;
            pre.clock = -1;
            if (previous.clock == clock - 1) pre = previous;
        }
        last = clock;
        post.clock = -1;
        events.push_back(std::move(event));
    }
    void Advance(const Snapshot& now, int span, bool ending = false, bool checkpoint = false) {
        if (events.empty()) return;
        if (now.clock == last + 1) post = now;
        if (!ending && now.clock - first <= span) return;
        bool owner = true;
        for (auto& event : events) {
            Stream s;
            s << event << ",\"snapshot_id\":" << (2LL * first + checkpoint);
            if (owner) {
                s << ",\"pre_clock\":" << pre.clock << ",\"post_clock\":" << post.clock
                  << ",\"pre_zombies\":";
                pre.Write(s);
                s << ",\"post_zombies\":";
                post.Write(s);
                owner = false;
            }
            WriteTelemetryLine(s.str() + "}");
        }
        events.clear();
    }
};

struct Monitor {
    const RunConfig* cfg = nullptr;
    int round = 0, wave = 0, after_clock = -1, next_op = 0;
    int wave_start = 0, countdown = 0, threshold = 0, initial = 0, trigger_clock = -1;
    const char* trigger = "timeout";
    bool core_lost = false, loss_seen = false;
    CoreLossInfo core_loss;
    std::vector<std::pair<int, int>> fail_fast_cells;
    Snapshot previous, now;
    Window impacts, checkpoints;
    std::vector<Plant> plants, scratch;
    std::vector<Id> lost;
    std::vector<Shot> shots;
    std::vector<Probe> probes;
};
Monitor m;

Stream Event(const char* event, int round, int wave, int clock) {
    Stream s;
    s << "{\"event\":\"" << event << "\",\"round_index\":" << round
      << ",\"wave\":" << wave << ",\"clock\":" << clock;
    return s;
}

Stream Event(const char* event) { return Event(event, m.round, m.wave, m.now.clock); }

void Checkpoint(Stream& s) {
    s << ",\"zombies\":";
    m.now.Write(s);
    m.checkpoints.Add(s.str(), m.now.clock, m.previous);
}

bool Ash(int type) {
    return type == ACHERRY_BOMB || type == AJALAPENO || type == AICE_SHROOM || type == ADOOM_SHROOM;
}
bool Operation(int type) { return Ash(type) || type == ASQUASH || type == ACOFFEE_BEAN; }

// Only main body plants trigger fail-fast; armor, support, and one-shot ops never do.
// Cattail (ACATTAIL=43) replaces Lily Pad as a single object so it counts as body.
bool IsMonitorableBody(const Plant& p) {
    const int t = p.type == AIMITATOR ? p.imitater : p.type;
    if (t == APUMPKIN || t == ALILY_PAD || t == AFLOWER_POT) return false;
    if (Operation(t)) return false;
    return true;
}

bool IsFailFastCell(int row, int col) {
    for (const auto& cell : m.fail_fast_cells) {
        if (cell.first == row && cell.second == col) return true;
    }
    return false;
}

bool IsFailFastLoss(const Plant& p) {
    return p.layer && std::string_view(p.layer) == "core" &&
           IsMonitorableBody(p) && IsFailFastCell(p.row, p.col);
}

// Only bind fixed slots explicitly present in the M1 input. Re-evaluate
// on creation (including a repaired shell), never by counting live plants.
const char* Layer(const Plant& p) {
    for (const auto& cell : m.cfg->lineup_cells) {
        if (cell.row != p.row || cell.col != p.col) continue;
        if (p.type == APUMPKIN && cell.pumpkin) return "armor";
        if ((p.type == ALILY_PAD && cell.base == BaseType::LilyPad) ||
            (p.type == AFLOWER_POT && cell.base == BaseType::FlowerPot)) return "support";
        if (p.type == cell.plant && !Operation(p.type) && p.type != APUFF_SHROOM &&
            p.type != ASUN_SHROOM && p.type != ASEA_SHROOM && p.type != APOTATO_MINE &&
            p.type != ATANGLE_KELP && p.type != ABLOVER && p.type != AGRAVE_BUSTER)
            return "core";
    }
    return nullptr;
}

void Identity(Stream& s, const Plant& p) {
    s << ",\"plant_id\":" << p.id << ",\"type\":" << (p.type == AIMITATOR ? p.imitater : p.type)
      << ",\"row\":" << p.row << ",\"col\":" << p.col;
}

void Placed(const Plant& p, bool removed, bool baseline = false) {
    auto s = Event("op_placed");
    Identity(s, p);
    s << ",\"kind\":\"" << (removed ? "script_removed" : "plant") << "\",\"op_id\":"
      << (removed ? ++m.next_op : p.op) << ",\"imitater\":" << (p.type == AIMITATOR ? "true" : "false");
    if (removed && p.op) s << ",\"parent_op_id\":" << p.op;
    if (baseline) s << ",\"baseline\":true";
    WriteTelemetryLine(s.str() + "}");
}

void Impact(const Plant& p, const char* kind, Id woken = 0) {
    auto s = Event("op_impact");
    Identity(s, p);
    s << ",\"kind\":\"" << kind << "\",\"op_id\":" << p.op;
    if (p.parent) s << ",\"parent_op_id\":" << p.parent;
    if (woken) s << ",\"woken_plant_id\":" << woken;
    m.impacts.Add(s.str(), m.now.clock, m.previous);
}

// Lawn/Plant.cpp:4505-4514,4811-4812, Lawn/Board.cpp:9013-9078,
// GameConstants.h:17-18. The board converts the shifted X, including on roofs.
int TargetRow(int x, int y, int scene) {
    const bool roof = scene == 4 || scene == 5;
    const bool pool = scene == 2 || scene == 3;
    int col = (std::max(x, 80) - 40) / 80;
    if (roof && col < 5) y -= (4 - col) * 20;
    return 1 + std::clamp((y - 80) / (roof || pool ? 85 : 100), 0, pool ? 5 : 4);
}

void EmitShot(const Shot& shot) {
    auto s = Event(shot.projectile ? "op_impact" : "op_placed");
    // external/AsmVsZombies/src/avz_click.cpp:46-53 (pixel-quantized AvZ column).
    s << ",\"kind\":\"cob\",\"op_id\":" << shot.op << ",\"cob_id\":" << shot.cob
      << ",\"row\":" << shot.row << ",\"col\":" << shot.col << ",\"target_x\":" << shot.target_x
      << ",\"target_y\":" << shot.target_y << ",\"target_row\":" << shot.target_row
      << ",\"target_col\":" << shot.target_x / 80.0;
    if (shot.projectile) {
        s << ",\"projectile_id\":" << shot.projectile;
        m.impacts.Add(s.str(), m.now.clock, m.previous);
    } else WriteTelemetryLine(s.str() + "}");
}

void Fire(APlant& raw, const Plant& p, int scene) {
    // Lawn/Plant.h:162-163 mTargetX/Y; Plant.cpp:4513-4514.
    int x = raw.MRef<int>(0x80), y = raw.MRef<int>(0x84);
    m.shots.push_back({p.id, 0, ++m.next_op, p.row, p.col, p.x, x + 47, y, TargetRow(x, y, scene)});
    EmitShot(m.shots.back());
}

void Projectiles(AMainObject& b) {
    if (m.shots.empty()) return;
    // ConstEnums.h:788 PROJECTILE_COBBIG. Lawn/Plant.cpp:4693-4696,4724,4803-4812;
    // Projectile.h:30-35,50-51; GameObject.h:14-22 mRow (+0x1c). Match launch coordinates as well as target,
    // so two shots to the same tile cannot silently exchange identities.
    for (int i = 0; i < b.ProjectileCountMax(); ++i) {
        auto& q = b.ProjectileArray()[i];
        if (!Valid(q, i) || q.Type() != 11 || q.MRef<float>(0x44) >= 0) continue;
        for (auto& shot : m.shots) {
            if (shot.projectile == q.Id()) break;
            if (!shot.projectile && q.CobTargetAbscissa() == shot.target_x &&
                int(std::round(q.MRef<float>(0x30))) == shot.x - 44 &&
                q.MRef<int>(0x1c) + 1 == shot.row) {
                shot.projectile = q.Id();
                shot.target_row = q.CobTargetRow() + 1;
                break;
            }
        }
    }
    std::erase_if(m.shots, [&b](Shot& shot) {
        if (!shot.projectile) {
            auto* p = FindById(b.PlantArray(), b.PlantCountMax(), shot.cob);
            return !p || p->IsDisappeared() || p->IsCrushed() || p->State() != 38;
        }
        // Lawn/Projectile.cpp:497-520,548-581,611-615. Observe removal
        // after descent, not a hardcoded flight duration or a reused slot.
        auto* q = FindById(b.ProjectileArray(), b.ProjectileCountMax(), shot.projectile);
        if (q && !q->IsDisappeared()) {
            shot.descending = q->MRef<float>(0x44) > 0;
            return false;
        }
        if (shot.descending) EmitShot(shot);
        return true;
    });
}

// Lawn/Plant.cpp:5179-5201 and Lawn/Zombie.cpp:6336-6352,6472-6487,
// 8278-8299. Horizontal overlap is evidence, not a guaranteed causal link.
const ZombieSample* Attacker(const Plant& p, bool grab, bool crush) {
    const int left = p.x + (p.type == APUMPKIN || p.type == ACOB_CANNON ? 0 : 10);
    const int right = left + (p.type == ACOB_CANNON ? 140 : p.width - (p.type == ATALL_NUT ? 0 : 20));
    const ZombieSample* best = nullptr;
    for (auto* snapshot : {&m.previous, &m.now}) {
        for (const auto& z : snapshot->zombies) {
            if (z.flags & MindControlled) continue;
            if (grab) {
                if (z.type == ABUNGEE_ZOMBIE && z.target == p.id) return &z;
                continue;
            }
            if (z.row != p.row) continue;
            // Zombie.cpp:2048-2063,4136-4139. AZombie::IsHammering == phase 70.
            bool heavy = z.phase == 70 || z.type == AZOMBONI || z.type == ACATAPULT_ZOMBIE;
            if (crush ? !heavy : !(z.flags & Eating) && !heavy) continue;
            if (std::min(right, z.attack_x + z.attack_width) - std::max(left, z.attack_x) < 20) continue;
            if (!best || std::abs(z.x - right) < std::abs(best->x - right)) best = &z;
        }
    }
    return best;
}

void Anomaly(const Plant& p, bool lost, bool grab = false, bool crush = false) {
    auto s = Event("anomaly");
    Identity(s, p);
    s << ",\"kind\":\"" << (lost ? "plant_lost" : "plant_damaged") << "\",\"layer\":\""
      << p.layer << "\",\"hp\":" << p.hp;
    if (!lost)
        s << ",\"damage\":" << p.damage << ",\"first_clock\":" << p.first_damage
          << ",\"last_clock\":" << p.last_damage;
    const auto* z = lost ? Attacker(p, grab, crush) :
                    (p.damage_source.id ? &p.damage_source : nullptr);
    const char* cause = grab ? "bungee" : crush ? "crushed" : !z ? "unknown" :
                        (z->flags & Eating) ? "eating" : z->phase == 70 ? "hammer" : "drive_over";
    s << ",\"cause\":\"" << cause << "\"";
    if (z)
        s << ",\"attacker_type\":" << z->type << ",\"attacker_wave\":" << z->from_wave
          << ",\"attacker_x\":" << z->x << ",\"confidence\":\"" << (grab ? "high" : "low") << "\"";
    else
        s << ",\"attacker_type\":null,\"attacker_wave\":null,\"attacker_x\":null,\"confidence\":\"unknown\"";
    Checkpoint(s);
    const bool first_fail_fast = lost && !m.core_loss.triggered && IsFailFastLoss(p);
    if (first_fail_fast) {
        m.core_loss.triggered = true;
        m.core_loss.wave = m.wave;
        m.core_loss.clock = m.now.clock;
        m.core_loss.row = p.row;
        m.core_loss.col = p.col;
        m.core_loss.plant_type = (p.type == AIMITATOR ? p.imitater : p.type);
        m.core_loss.cause = cause;
        if (z) {
            m.core_loss.has_attacker = true;
            m.core_loss.attacker_type = z->type;
            m.core_loss.attacker_wave = z->from_wave;
            m.core_loss.attacker_x = z->x;
        }
    }
    if (lost && std::string_view(p.layer) == "core" && (!m.core_lost || first_fail_fast)) {
        m.core_lost = true;
        Capture(m.cfg->sampling_rules, m.round, m.wave, m.now.clock);
    }
}

void Damage(const Plant& old, Plant& p) {
    if (p.damage && (m.now.clock - p.last_damage > m.cfg->sampling_rules.damage_merge_window_cs ||
                     p.hp > old.hp)) {
        Anomaly(old, false);
        p.damage = 0;
        p.damage_source = {};
    }
    if (old.hp > p.hp) {
        if (!p.damage) p.first_damage = m.now.clock;
        p.damage += old.hp - p.hp;
        p.last_damage = m.now.clock;
        // The eater may be gone by the time the aggregate is flushed.
        if (const auto* z = Attacker(p, false, false)) p.damage_source = *z;
    }
}

enum class Pass { Baseline, Game, Script };

void NewPlant(Plant& p, Pass pass) {
    p.layer = Layer(p);
    if (!Operation(p.type == AIMITATOR ? p.imitater : p.type)) return;
    // Lawn/Plant.cpp:4448-4456. Morph kills the shell and creates a new
    // object marked SEED_IMITATER. Transfer only across the same game step.
    if (pass == Pass::Game && p.imitater == AIMITATOR) {
        for (auto& old : m.plants) {
            if (old.id && old.type == AIMITATOR && old.imitater == p.type && old.SameCell(p)) {
                p.op = old.op;
                return;
            }
        }
    }
    p.op = ++m.next_op;
    Placed(p, false, pass == Pass::Baseline);
}

void Removed(AMainObject& b, const Plant& old, Pass pass) {
    if (old.damage) Anomaly(old, false);
    if (pass == Pass::Script) {
        Placed(old, true);
        return;
    }
    auto* raw = FindById(b.PlantArray(), b.PlantCountMax(), old.id);
    // Lawn/Plant.h:20-25 PlantOnBungeeState: 1=GETTING_GRABBED_BY_BUNGEE (rescuable),
    // 2=RISING_WITH_BUNGEE (lost).
    bool grab = raw && raw->BungeeState() == 2;
    bool crushed = raw && raw->IsCrushed();
    // A failed Bungee grab can return the very same object to the board.
    // Suppress a second loss for that generation only.
    if (old.layer && std::find(m.lost.begin(), m.lost.end(), old.id) == m.lost.end()) {
        m.lost.push_back(old.id);
        Anomaly(old, true, grab, crushed);
    }
    // Lawn/Plant.cpp:2337-2351,2601-2607,4337-4414. Squish of awake ash
    // calls DoSpecial and Die directly, without setting mSquished.
    if (Ash(old.type) && !old.sleeping && !grab) {
        if (old.special == 1) Impact(old, "special");
        else if (old.special > 1 && (crushed || Attacker(old, false, true)))
            Impact(old, "squished_special");
    }
}

void ObservePlants(AMainObject& b, Pass pass) {
    auto& next = m.scratch;
    next.resize(b.PlantCountMax());
    for (size_t i = 0; i < next.size(); ++i) {
        auto& raw = b.PlantArray()[i];
        auto& p = next[i];
        p.id = 0;
        // Lawn/Plant.h:20-25: only RISING_WITH_BUNGEE (2) counts as lost; state 1 is rescuable.
        if (!Valid(raw, int(i)) || raw.IsCrushed() || raw.BungeeState() == 2 || raw.Hp() <= 0) continue;
        const Plant* old = i < m.plants.size() ? &m.plants[i] : nullptr;
        bool same = old && old->id == raw.Id();
        if (same) p = *old;
        else {
            // Lawn/Plant.h:155-188 mImitaterType. All other fields via APlant.
            p = {};
            p.id = raw.Id();
            p.type = raw.Type();
            p.imitater = raw.MRef<int>(0x138);
            p.row = raw.Row() + 1;
            p.col = raw.Col() + 1;
        }
        p.x = raw.Xi();
        p.width = raw.HurtWidth();
        p.hp = raw.Hp();
        p.state = raw.State();
        p.countdown = raw.StateCountdown();
        p.special = raw.ExplodeCountdown();
        p.wake = raw.MushroomCountdown();
        p.sleeping = raw.IsSleeping();
        if (!same) {
            NewPlant(p, pass);
            continue;
        }
        // Lawn/Plant.h:28-67, Plant.cpp:1542-1550,2566-2576,4505-4514.
        if (pass == Pass::Script && p.type == ACOB_CANNON && old->state == 37 && p.state == 38)
            Fire(raw, p, b.Scene());
        if (pass != Pass::Game) continue;
        if (p.layer) Damage(*old, p);
        if (p.type == ASQUASH && p.state == 6 && p.countdown == 5 && old->countdown != 5)
            Impact(p, "squash");
        // Lawn/Plant.cpp:2547-2558,4431-4443. Bind to the mushroom's
        // full ID when coffee sets its wake counter, not when coffee dies.
        if (p.wake > 0 && !old->wake && p.sleeping) {
            for (const auto& bean : m.plants) {
                if (bean.id && bean.type == ACOFFEE_BEAN && bean.special == 1 && bean.SameCell(p)) {
                    p.parent = bean.op;
                    p.coffee_id = bean.id;
                    break;
                }
            }
        }
        if (old->sleeping && !p.sleeping && p.parent) {
            Plant bean = p;
            bean.type = ACOFFEE_BEAN;
            bean.op = p.parent;
            bean.parent = 0;
            bean.id = p.coffee_id;
            Impact(bean, "wakeup", p.id);
        }
    }
    for (size_t i = 0; i < m.plants.size(); ++i) {
        const auto& old = m.plants[i];
        if (old.id && (i >= next.size() || old.id != next[i].id))
            Removed(b, old, pass);
    }
    m.plants.swap(next);
}

void Resources(Stream& s, AMainObject& b) {
    // AvZ src/avz_memory.cpp:440-458 and avz_card.cpp:250-261,
    // inc/avz_types.h:315-320. SeedPacket.cpp:152-155 (strict > refresh).
    s << ",\"sun\":" << b.Sun() << ",\"cob_cds\":[";
    bool first = true;
    for (const auto& p : m.plants) {
        if (!p.id || p.type != ACOB_CANNON) continue;
        auto* raw = FindById(b.PlantArray(), b.PlantCountMax(), p.id);
        if (!raw || raw->IsDisappeared()) continue;
        if (!first) s << ',';
        first = false;
        s << '[' << p.id << ',' << p.row << ',' << p.col << ',' << AGetCobRecoverTime(raw) << ']';
    }
    s << "],\"card_cds\":{";
    auto* seeds = b.SeedArray();
    for (int i = 0; seeds && i < seeds->Count(); ++i) {
        auto& seed = seeds[i];
        if (i) s << ',';
        int card = seed.Type() == AIMITATOR ? AM_PEASHOOTER + seed.ImitatorType() : seed.Type();
        s << '"' << card << "\":" << (seed.IsUsable() ? 0 : std::max(0, seed.InitialCd() - seed.Cd() + 1));
    }
    s << "},\"stored_ice_cells\":[";
    first = true;
    for (const auto& p : m.plants) {
        if (!p.id || p.type != AICE_SHROOM || !p.sleeping || p.wake) continue;
        if (!first) s << ',';
        first = false;
        s << '[' << p.row << ',' << p.col << ']';
    }
    s << ']';
}

void SaveTimers(AMainObject& b) {
    m.countdown = b.RefreshCountdown();
    m.initial = b.InitialCountdown();
    m.threshold = b.ZombieRefreshHp();
}

void Wave(AMainObject& b, int previous_wave) {
    // Lawn/Board.cpp:5403-5412,5461-5513. Only a native jump down to
    // 200 (not ordinary decrement or flag-wave countdown) is HP-driven.
    if (m.wave != previous_wave) {
        auto s = Event("wave_refresh");
        s << ",\"previous_wave\":" << previous_wave
          << ",\"actual_len_cs\":" << m.now.clock - m.wave_start
          << ",\"trigger_mode\":\"" << m.trigger << "\",\"trigger_clock\":"
          << (m.trigger_clock < 0 ? m.now.clock : m.trigger_clock);
        Resources(s, b);
        Checkpoint(s);
        m.wave_start = m.now.clock;
        m.trigger = "timeout";
        m.trigger_clock = -1;
    } else if (m.countdown > 200 && b.RefreshCountdown() == 200 && m.trigger_clock < 0) {
        m.trigger = m.countdown > 201 ? "hp_threshold" : "timeout";
        m.trigger_clock = m.now.clock;
    }
    SaveTimers(b);
}
} // namespace

void Start(AMainObject& b, const RunConfig& cfg, int round) {
    m = Monitor{};
    if (!cfg.sampling_rules.enabled) return;
    m.cfg = &cfg;
    m.round = round;
    m.wave = b.Wave();
    m.wave_start = b.GameClock() + b.RefreshCountdown() - b.InitialCountdown();
    SaveTimers(b);
    // Board.cpp:48-50. Reserve from the runtime DataArray limits, not
    // the current high-water marks (which grow as new waves appear).
    m.plants.reserve(b.PlantLimit());
    m.scratch.reserve(b.PlantLimit());
    m.now.zombies.reserve(b.ZombieLimit());
    m.previous.zombies.reserve(b.ZombieLimit());
    m.impacts.pre.zombies.reserve(b.ZombieLimit());
    m.impacts.post.zombies.reserve(b.ZombieLimit());
    m.checkpoints.pre.zombies.reserve(b.ZombieLimit());
    m.checkpoints.post.zombies.reserve(b.ZombieLimit());
    m.probes = cfg.sampling_rules.extra_probes;
    if (cfg.has_fail_fast_cells) {
        m.fail_fast_cells = cfg.fail_fast_cells;
    } else {
        for (const auto& cell : cfg.lineup_cells) {
            if (!IsPurpleCardPlant(cell.plant)) continue;
            std::pair<int, int> rc{cell.row, cell.col};
            if (std::find(m.fail_fast_cells.begin(), m.fail_fast_cells.end(), rc) ==
                m.fail_fast_cells.end()) {
                m.fail_fast_cells.push_back(rc);
            }
        }
    }
    m.now.Read(b);
    ObservePlants(b, Pass::Baseline);
}

void Before(AMainObject& b) {
    if (!m.cfg || m.now.clock == b.GameClock()) return;
    int previous_wave = m.wave;
    m.wave = b.Wave();
    std::swap(m.previous, m.now);
    m.now.Read(b);
    m.impacts.Advance(m.now, m.cfg->sampling_rules.merge_window_cs);
    m.checkpoints.Advance(m.now, 0, false, true);
    ObservePlants(b, Pass::Game);
    Projectiles(b);
    Wave(b, previous_wave);
    FinishCaptures(false);
}

void After(AMainObject& b) {
    if (!m.cfg || m.after_clock == b.GameClock()) return;
    m.after_clock = b.GameClock();
    ObservePlants(b, Pass::Script);
    // external/AsmVsZombies/src/avz_time_queue.cpp:113-132 (SetWavelength)
    // and 242-255 (ANowTime). Same-clock edits precede the native update.
    if (m.countdown != b.RefreshCountdown() || m.initial != b.InitialCountdown() ||
        m.threshold != b.ZombieRefreshHp()) {
        m.trigger = "script_forced";
        m.trigger_clock = m.now.clock;
    }
    SaveTimers(b);
    std::erase_if(m.probes, [&](const Probe& p) {
        if (p.wave > b.TotalWave() || ANowTime(p.wave) != p.rel_t) return false;
        auto s = Event("extra_probe", m.round, p.wave, m.now.clock);
        s << ",\"rel_t\":" << p.rel_t << ",\"label\":" << json::EscapeString(p.label);
        Checkpoint(s);
        return true;
    });
}

void Loss(AMainObject* b) {
    if (!m.cfg || m.loss_seen) return;
    m.loss_seen = true;
    // Fail-fast already captured the core-loss frame in Anomaly(); skip duplicate T+1 shot.
    if (m.core_loss.triggered) return;
    Capture(m.cfg->sampling_rules, m.round, b ? b->Wave() : m.wave, b ? b->GameClock() : m.now.clock);
}

void End(bool loss) {
    if (!m.cfg) return;
    m.impacts.Advance(m.now, 0, true);
    for (const auto& p : m.plants)
        if (p.id && p.damage) Anomaly(p, false);
    m.checkpoints.Advance(m.now, 0, true, true);
    if (loss) Loss(nullptr);
    FinishCaptures(true);
    m.cfg = nullptr;
}

void Log(int round, bool error, const std::string& message) {
    auto* pvz = AGetPvzBase();
    auto* b = pvz ? pvz->MainObject() : nullptr;
    auto s = Event("anomaly", round, b ? b->Wave() : 0, b ? b->GameClock() : 0);
    s << ",\"kind\":\"" << (error ? "avz_error" : "avz_warn")
      << "\",\"message\":" << json::EscapeString(message);
    // Logger events must be visible even when the script aborts this tick.
    if (m.cfg && b && m.now.clock == b->GameClock()) {
        s << ",\"zombies\":";
        m.now.Write(s);
    }
    WriteTelemetryLine(s.str() + "}");
}

bool CoreLossTriggered() {
    return m.core_loss.triggered;
}

const CoreLossInfo& LastCoreLoss() {
    return m.core_loss;
}

void WriteLossDetailJson(std::ostringstream& oss, const CoreLossInfo& info) {
    oss << "{\"wave\":" << info.wave
        << ",\"clock\":" << info.clock
        << ",\"row\":" << info.row
        << ",\"col\":" << info.col
        << ",\"plant_type\":" << info.plant_type
        << ",\"cause\":" << json::EscapeString(info.cause)
        << ",\"attacker_type\":";
    if (info.has_attacker) {
        oss << info.attacker_type
            << ",\"attacker_wave\":" << info.attacker_wave
            << ",\"attacker_x\":" << info.attacker_x;
    } else {
        oss << "null,\"attacker_wave\":null,\"attacker_x\":null";
    }
    oss << "}";
}
} // namespace agent_pvz::telemetry

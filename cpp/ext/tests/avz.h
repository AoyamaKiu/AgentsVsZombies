// SPDX-License-Identifier: GPL-3.0-only
#pragma once
// Offline test doubles for the AvZ2 interfaces consumed by these headers.
// Enum values from avz_types.h. Costs, HP and timers in fixtures are synthetic inputs.
#include <algorithm>
#include <array>
#include <cassert>
#include <climits>
#include <coroutine>
#include <cstdint>
#include <exception>
#include <functional>
#include <list>
#include <utility>
#include <vector>

enum APlantType {
    APUFF_SHROOM=8, ASUN_SHROOM=9, AGRAVE_BUSTER=11, ASCAREDY_SHROOM=13,
    AICE_SHROOM=14, ALILY_PAD=16, ATANGLE_KELP=19, ATALL_NUT=23, ASEA_SHROOM=24,
    APUMPKIN=30, AFLOWER_POT=33, AKERNEL_PULT=34, ACOFFEE_BEAN=35,
    AGLOOM_SHROOM=42, ACOB_CANNON=47, AIMITATOR=48, AM_PEASHOOTER=49,
    AM_KERNEL_PULT=AM_PEASHOOTER+AKERNEL_PULT, AWALL_NUT=3, APOTATO_MINE=4,
    ASPIKEWEED=21, ACATTAIL=43, ASPIKEROCK=46, AM_LILY_PAD=AM_PEASHOOTER+ALILY_PAD
};
enum AZombieType {
    AZOMBIE=0, AFLAG_ZOMBIE=1, APOLE_VAULTING_ZOMBIE=3, ANEWSPAPER_ZOMBIE=5,
    AFOOTBALL_ZOMBIE=7, ADANCING_ZOMBIE=8, ABACKUP_DANCER=9, ASNORKEL_ZOMBIE=11,
    AZOMBONI=12, AZOMBIE_BOBSLED_TEAM=13, ADOLPHIN_RIDER_ZOMBIE=14, AJACK_IN_THE_BOX_ZOMBIE=15,
    ABALLOON_ZOMBIE=16, ADIGGER_ZOMBIE=17, APOGO_ZOMBIE=18, ABUNGEE_ZOMBIE=20,
    ALADDER_ZOMBIE=21, ACATAPULT_ZOMBIE=22, AGARGANTUAR=23, AIMP=24, AGIGA_GARGANTUAR=32
};

struct Board {
    int scene=0, clock=0, wave=1, huge=0, refresh=500, sun=5000;
    int total_wave=20, level_end=0;
    bool types[33]{};
    int Scene() { return scene; }
    int GameClock() { return clock; }
    int HugeWaveCountdown() { return huge; }
    int RefreshCountdown() { return refresh; }
    int TotalWave() { return total_wave; }
    int LevelEndCountdown() { return level_end; }
    int Sun() { return sun; }
};
inline Board board;
inline Board* AGetMainObject() { return &board; }
inline bool* AGetZombieTypeList() { return board.types; }
inline int ANowWave() { return board.wave; }
inline std::array<int, 32> next_wave_time;
inline int ANowTime(int wave) {
    assert(wave >= 0 && wave <= board.total_wave);
    return next_wave_time.at(wave);
}

struct AZombie {
    int type, row;
    float x;
    int hp=270, state=0, freeze=0, slow=0;
    float speed=0;
    bool eating=false;
    int countdown=0, fixation=0;
    std::uint32_t id=0, related_id=0;
    std::array<std::uint32_t,4> follower_ids{};
    bool exists=true;
    static AZombie* FromId(std::uint32_t id);
    bool IsExist() { return exists; }
    template<class T>
    T& MRef(std::uintptr_t offset) {
        if (offset==0xF0) return related_id;
        assert(offset>=0xF4 && offset<=0x100 && offset%4==0);
        return follower_ids.at((offset-0xF4)/4);
    }
    bool& IsEat() noexcept { return eating; }
    int& StateCountdown() noexcept { return countdown; }
    int& FixationCountdown() noexcept { return fixation; }
    int Type() { return type; }
    int Row() { return row-1; }
    int Hp() { return hp; }
    int State() { return state; }
    float Abscissa() { return x; }
    float Speed() { return speed; }
    int FreezeCountdown() { return freeze; }
    int SlowCountdown() { return slow; }
    int BulletAbscissa() { return 36; }
    int BulletOrdinate() { return 0; }
    int HurtWidth() { return 42; }
    int HurtHeight() { return 115; }
};
inline std::vector<AZombie> aAliveZombieFilter;
inline AZombie* AZombie::FromId(std::uint32_t id) {
    if (id==0) return nullptr;
    for (auto& z : aAliveZombieFilter)
        if (z.id==id) return &z;
    return nullptr;
}

struct APlant {
    int type, row, col;
    std::uint32_t id;
    int hp=300, state=0;
    bool sleeping=false;
    int Type() { return type; }
    int Row() { return row-1; }
    int Col() { return col-1; }
    int Hp() { return hp; }
    int HpMax() { return 300; }
    int State() { return state; }
    bool IsSleeping() { return sleeping; }
    std::uint32_t Id() { return id; }
};
inline std::uint32_t sequence;
inline std::list<APlant> aAlivePlantFilter;
inline APlant& Add(int type, int row, int col, int hp=300, int state=0) {
    return aAlivePlantFilter.emplace_back(APlant{type,row,col,++sequence,hp,state});
}
inline APlant* AGetPlantPtr(int row, int col, int type=-1) {
    for (auto& p : aAlivePlantFilter) {
        if (p.row != row || p.col != col) continue;
        if (type == p.type || (type == -1 && p.type != APUMPKIN && p.type != ALILY_PAD
            && p.type != AFLOWER_POT && p.type != ACOFFEE_BEAN)) return &p;
    }
    return nullptr;
}
inline std::vector<int> removed, planted, checked;
inline void ARemovePlant(int, float, int) = delete;
inline void ARemovePlant(int row, float col, const std::vector<int>& types) {
    for (int type : types) {
        if (auto* p = AGetPlantPtr(row, int(col), type)) {
            removed.push_back(type);
            aAlivePlantFilter.remove_if([p](APlant& other) { return p == &other; });
            return;
        }
    }
}

struct ASeed {
    int type, cost;
    bool ready;
    bool IsUsable() { return ready; }
};
inline std::vector<ASeed> seeds;
inline void Give(int type, int cost=0, bool ready=true) { seeds.push_back({type,cost,ready}); }
inline int AGetSeedIndex(int type, bool copy=false) {
    for (int i=0; i<int(seeds.size()); ++i)
        if (seeds[i].type == type + (copy ? AM_PEASHOOTER : 0)) return i;
    return -1;
}
inline ASeed* AGetSeedPtr(int type, bool copy=false) {
    int idx = AGetSeedIndex(type,copy);
    return idx < 0 ? nullptr : &seeds[idx];
}
inline int AGetSeedSunVal(ASeed* s) { return s->cost; }
inline bool AIsSeedUsable(ASeed* s) {
    if (!s->ready || board.sun < s->cost) return false;
    if (s->type == ACOB_CANNON || s->type == ACATTAIL) {
        for (auto& p : aAlivePlantFilter) {
            if (s->type == ACOB_CANNON && p.type == AKERNEL_PULT
                && AGetPlantPtr(p.row,p.col+1,AKERNEL_PULT)) return true;
            if (s->type == ACATTAIL && p.type == ALILY_PAD && !AGetPlantPtr(p.row,p.col)) return true;
        }
        return false;
    }
    return true;
}

struct AAsm {
    static constexpr int NIL = 0;
    static inline int reject = -1;
    static int GetPlantRejectType(int type, int r, int c) {
        checked.push_back(type);
        assert(r >= 0 && r < 6 && c >= 0 && c < 9);
        if (type == reject || AGetPlantPtr(r+1,c+1,type)) return 1;
        if (type == ACOB_CANNON)
            return !AGetPlantPtr(r+1,c+1,AKERNEL_PULT) || !AGetPlantPtr(r+1,c+2,AKERNEL_PULT);
        if (type == APUMPKIN || type == ALILY_PAD || type == AFLOWER_POT) return NIL;
        return AGetPlantPtr(r+1,c+1) != nullptr;
    }
};
inline APlant* ACard(int index, int row, float col) {
    auto& seed = seeds.at(index-1);
    assert(AIsSeedUsable(&seed));
    board.sun -= seed.cost;
    seed.ready = false;
    planted.push_back(seed.type);
    if (seed.type == ACOB_CANNON)
        aAlivePlantFilter.remove_if([=](const auto& p) {
            return p.type == AKERNEL_PULT && p.row == row && (p.col == col || p.col == col+1);
        });
    return &Add(seed.type >= AM_PEASHOOTER ? AIMITATOR : seed.type,row,int(col));
}

struct ACobManager {
    struct Info { APlant* ptr; int recoverTime; };
    struct Shot { int row; float col; bool roof; };
    std::vector<int> times;
    std::vector<Shot> shots;
    int erased=0, resets=0;
    bool fail=false;
    APlant dummy{ACOB_CANNON,1,1,0};
    std::vector<Info> GetRecoverList() {
        std::vector<Info> list;
        for (int time : times) list.push_back({time < 0 ? nullptr : &dummy,time});
        return list;
    }
    int Dispatch(int r, float c, bool roof) {
        if (fail) return -1;
        auto it = std::find(times.begin(),times.end(),0);
        assert(it != times.end());
        times.erase(it);
        shots.push_back({r,c,roof});
        return int(shots.size())-1;
    }
    int Fire(int r, float c) { return Dispatch(r,c,false); }
    int RoofFire(int r, float c) { return Dispatch(r,c,true); }
    void EraseFromList(int r,int c) {
        assert(AGetPlantPtr(r,c,ACOB_CANNON));
        ++erased;
    }
    void AutoSetList() { ++resets; }
};
inline ACobManager aCobManager;

struct ATickRunner {
    static inline std::vector<ATickRunner*> active;
    std::function<void()> tick;
    void Start(std::function<void()> f) {
        tick = std::move(f);
        active.push_back(this);
    }
    void Stop() { std::erase(active,this); }
    ~ATickRunner() { Stop(); }
};

struct ACoroutine {
    struct promise_type {
        int delay=0;
        ACoroutine get_return_object() {
            return {std::coroutine_handle<promise_type>::from_promise(*this)};
        }
        std::suspend_always initial_suspend() noexcept { return {}; }
        std::suspend_always final_suspend() noexcept { return {}; }
        std::suspend_always await_transform(int cs) { delay=cs; return {}; }
        void return_void() {}
        void unhandled_exception() { std::terminate(); }
    };
    std::coroutine_handle<promise_type> handle;
};
inline ACoroutine task{};
struct ACoFunctor {
    std::function<ACoroutine()> make;
    void operator()() {
        assert(!task.handle);
        task = make();
        task.handle.resume();
    }
};

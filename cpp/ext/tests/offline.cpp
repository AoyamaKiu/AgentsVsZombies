// SPDX-License-Identifier: GPL-3.0-only
// Compile with cpp/ext/tests before cpp/ext. No game process or wall clock.
#include <avz_auto/all.hpp>
#include <cstdio>

using namespace avz_auto;
static_assert(sizeof(void*) == 4);

void Reset(int scene=0) {
    if (task.handle) task.handle.destroy();
    task = {};
    assert(ATickRunner::active.empty());
    board = {};
    board.scene = scene;
    aCobManager = {};
    AAsm::reject = -1;
    seeds.clear();
    planted.clear();
    removed.clear();
    checked.clear();
    aAlivePlantFilter.clear();
    aAliveZombieFilter.clear();
}

void Poll() {
    assert(!task.handle.done());
    const int delay = task.handle.promise().delay;
    assert(delay >= 25 && delay <= 50);
    board.clock += delay;
    task.handle.resume();
}

void Tick(int now=0) {
    board.clock = now;
    for (auto* runner : ATickRunner::active) runner->tick();
}

void Scenes() {
    for (int scene=0; scene<6; ++scene) {
        Reset(scene);
        auto field = CurrentField();
        const bool pool = scene == 2 || scene == 3;
        assert(field.Rows() == (pool ? 6 : 5));
        assert(field.Roof() == (scene >= 4));
        for (int r=1; r<=field.Rows(); ++r) {
            assert(field.Half(r) == int(r > (pool ? 3 : 2)));
            assert(std::abs(field.AimRow(field.Half(r))-r) <= 1);
            const bool water = pool && (r==3 || r==4);
            assert(field.Water(r) == water);
            assert(field.Flight(r,9,1) == (scene >= 4 ? 359 : water ? 378 : 373));
        }
        if (!field.Roof()) continue;
        constexpr int threshold[] = {515,499,515,499,515,499,511,511};
        constexpr int base[] = {359,362,364,367,369,372,373,373};
        for (int t=1; t<=8; ++t) {
            for (int x=0; x<800; ++x) {
                int offset = threshold[t-1]-x;
                int extra = offset > 0 ? 1+(offset-1)/32 : 0;
                assert(field.Flight(2,x/80.f,t) == base[t-1]+extra);
            }
        }
        assert(field.CommandDelay(2)==387 && field.Flight(2,8,0)==-1);
    }
}

void Queries() {
    Reset(2);
    Add(ACOB_CANNON,1,4);
    Add(APUMPKIN,2,6);
    Add(ATALL_NUT,3,7);
    Add(AICE_SHROOM,4,1);
    auto& gloom = Add(AGLOOM_SHROOM,5,2);
    auto s = QueryThreats();
    assert(s.defense_x[1]==400 && s.defense_x[2]==520 && s.defense_x[3]==590);
    assert(CountStoredIce()==1 && !NextCobRecoverTime());
    aCobManager.times = {-1,0,0,27};
    assert(CountReadyCobs()==2 && NextCobRecoverTime()==0);
    assert(GetCobRecoverTimes()==std::vector<int>({0,0,27}));
    assert(aCobManager.times.size()==4);
    ThreatConfig cfg;
    cfg.defense_col=2;
    cfg.row_defense_col[1]=5;
    cfg.defense_x[2]=77;
    cfg.ignore_miners_behind_gloom=true;
    cfg.ignore_types={AIMP};
    cfg.min_threat_hp=100;
    cfg.custom_filter=[](AZombie& z) { return z.Row()!=2; };
    aAliveZombieFilter={{ADIGGER_ZOMBIE,6,40,200,37}, {ADIGGER_ZOMBIE,6,40,200,32},
                        {ADIGGER_ZOMBIE,5,350,200,36}, {AIMP,1,500}, {AZOMBIE,3,600},
                        {AZOMBIE,2,600,99}, {AZOMBIE,1,600,200,0,100,300,.5f}};
    s=QueryThreats(cfg);
    assert(s.defense_x[1]==440 && s.defense_x[2]==77 && s.defense_x[3]==200);
    assert(s.threats.size()==3 && s.count[6]==1 && s.total_hp[5]==200);
    auto t = s.threats.back();
    assert(t.Ttc()==520 && t.Deadline(373,50)==97);
    assert(t.Predict(100)==600 && t.Predict(300)==550 && t.Predict(520)==440);
    t.defense_x=575;
    assert(t.Ttc()==200);
    gloom.sleeping=true;
    assert(QueryThreats(cfg).count[6]==2);
    assert(DetectZombieProfile().tier==Profile::k00);
    board.types[AGARGANTUAR]=true;
    assert(DetectZombieProfile().tier==Profile::k0G);
    board.types[AGARGANTUAR]=false;
    board.types[AGIGA_GARGANTUAR]=true;
    assert(DetectZombieProfile().tier==Profile::kG0);
    std::fill_n(board.types,33,true);
    auto p=DetectZombieProfile();
    assert(p.tier==Profile::kGG && p.has_dolphin && p.has_balloon && p.has_bungee
        && p.has_digger && p.has_zomboni && p.has_gargantuar && p.has_giga && p.has_jack
        && p.has_catapult && p.has_football);
}

void CleanupGuards() {
    for (int wave : {9,19,5,20}) {
        Reset();
        board.wave=wave;
        board.refresh=wave==5 ? 201 : 1;
        aAliveZombieFilter={{AZOMBIE,1,600}};
        SmartCleanup::Launch({});
        assert(!task.handle.done());
        if (wave==20) aAliveZombieFilter.clear();
        else if (wave==5) board.refresh=200;
        else board.huge=1;
        Poll();
        assert(task.handle.done());
        Reset();
        board.wave=wave;
        aAliveZombieFilter={{AZOMBIE,2,600}};
        SmartCleanup::Launch({});
        ++board.wave;
        Poll();
        assert(task.handle.done());
    }
    Reset();
    board.wave=20;
    aAliveZombieFilter={{ADIGGER_ZOMBIE,1,700},{AIMP,2,400},{ABUNGEE_ZOMBIE,4,450},{ABALLOON_ZOMBIE,2,500}};
    SmartCleanup::Launch({});
    assert(task.handle.done());
}

void CleanupTiming() {
    Reset(2);
    SmartCleanup::Config cfg;
    cfg.min_hold_time=60;
    cfg.target_ready_cobs=2;
    cfg.target_stored_ice=1;
    aAliveZombieFilter={{AZOMBIE,1,700}};
    aCobManager.times={0};
    SmartCleanup::Launch(cfg);
    Poll();
    Poll();
    assert(aCobManager.shots.empty());
    aCobManager.times.push_back(0);
    Poll();
    assert(aCobManager.shots.empty());
    Add(AICE_SHROOM,3,1);
    Poll();
    assert(aCobManager.shots.size()==1 && aCobManager.shots.front().row==2);
    aAliveZombieFilter.push_back({AZOMBIE,2,300});
    aAliveZombieFilter.push_back({AZOMBIE,6,400});
    Poll();
    assert(aCobManager.shots.size()==2 && aCobManager.shots.back().row==5);
    aCobManager.times={0,0};
    Poll();
    assert(aCobManager.shots.size()==3 && aCobManager.shots.back().row==2);
    Poll();
    assert(aCobManager.shots.size()==3);

    Reset(4);
    board.wave=20;
    aCobManager.times={0,0};
    aAliveZombieFilter={{AGARGANTUAR,1,600,1800,0,0,0,.5f}};
    cfg.defense_x[1]=380;
    SmartCleanup::Launch(cfg);
    assert(aCobManager.shots.empty());
    aAliveZombieFilter.front().x=598;
    Poll();
    assert(aCobManager.shots.size()==1 && aCobManager.shots[0].roof);
    aAliveZombieFilter.clear();
    for (int i=0; i<12; ++i) Poll();
    assert(!task.handle.done());
    Poll();
    assert(task.handle.done());
}

void CleanupAim() {
    Reset();
    aAliveZombieFilter={{AZOMBIE,2,500,200,0,500}, {AZOMBIE,2,280,300,0,500},
                        {AGARGANTUAR,2,720,250,0,500}};
    ThreatConfig cfg;
    cfg.defense_x[2]=0;
    auto list=QueryThreats(cfg).threats;
    auto shot=detail::BestShot(CurrentField(),list[0],list,0);
    assert(shot && shot->Covers(CurrentField(),list[0],0));
    assert(!shot->Covers(CurrentField(),list[1],0) && shot->Covers(CurrentField(),list[2],0));
    list[0].hp=2000;
    shot->Deduct(CurrentField(),list,0);
    assert(list[0].hp==200 && list[1].hp==300 && list[2].hp==0);

    Reset();
    aAliveZombieFilter={{AZOMBIE,2,300},{AZOMBIE,2,750}};
    aCobManager.times={0,0,0};
    SmartCleanup::Launch({});
    assert(aCobManager.shots.size()==2 && aCobManager.shots[0].col<aCobManager.shots[1].col);
    Reset();
    aAliveZombieFilter={{AGARGANTUAR,2,500,1801}};
    aCobManager.times={0,0,0};
    SmartCleanup::Launch({});
    assert(aCobManager.shots.size()==2);
    Poll();
    Poll();
    assert(aCobManager.shots.size()==2);
    Reset();
    aAliveZombieFilter={{AZOMBIE,1,700},{AZOMBIE,5,320}};
    aCobManager.times={0};
    SmartCleanup::Launch({});
    assert(aCobManager.shots.size()==1 && aCobManager.shots.front().row==4);
}

void Reserves() {
    int shortage=0,broken=0;
    SmartCleanup::Config cfg;
    cfg.reserve_cobs=1;
    cfg.defense_x[2]=300;
    cfg.on_cob_shortage=[&] { ++shortage; };
    cfg.on_reserve_broken=[&] { ++broken; };
    Reset();
    aAliveZombieFilter={{AGARGANTUAR,2,400}};
    aCobManager.times={0};
    SmartCleanup::Launch(cfg);
    assert(shortage==1 && !broken && aCobManager.shots.empty());
    Reset();
    cfg.allow_break_reserve=true;
    aAliveZombieFilter={{AGARGANTUAR,2,700}};
    aCobManager.times={0};
    SmartCleanup::Launch(cfg);
    assert(shortage==2 && !broken && aCobManager.shots.empty());
    aAliveZombieFilter.front().x=400;
    aCobManager.fail=true;
    Poll();
    assert(shortage==3 && !broken && aCobManager.shots.empty());
    aCobManager.fail=false;
    Poll();
    assert(broken==1 && aCobManager.shots.size()==1);
    aAliveZombieFilter.push_back({AGARGANTUAR,5,130});
    Poll();
    assert(shortage==4 && broken==1);
}

void Planting() {
    for (int scene : {2,3,4,5}) {
        Reset(scene);
        int row=scene<4 ? 3 : 1;
        auto base=scene<4 ? ALILY_PAD : AFLOWER_POT;
        Give(APUFF_SHROOM,10);
        assert(SafePlant(APUFF_SHROOM,row,1)==PlantStatus::kNeedCarrier);
        Give(base,10);
        board.sun=15;
        assert(SafePlant(APUFF_SHROOM,row,1)==PlantStatus::kInsufficientSun && planted.empty());
        board.sun=100;
        AAsm::reject=base;
        assert(SafePlant(APUFF_SHROOM,row,1)==PlantStatus::kCarrierFailed);
        AAsm::reject=-1;
        checked.clear();
        assert(SafePlant(APUFF_SHROOM,row,1)==PlantStatus::kOk);
        assert(checked==std::vector<int>({base,APUFF_SHROOM}) && checked==planted);
        Add(APUMPKIN,row,1);
        SafeRemove(row,1,APUFF_SHROOM);
        SafeRemove(row,1,std::vector<int>{APUFF_SHROOM,ASUN_SHROOM});
        assert(AGetPlantPtr(row,1,base) && AGetPlantPtr(row,1,APUMPKIN) && removed.size()==1);
    }
    Reset();
    assert(SafePlant(AKERNEL_PULT,0,1)==PlantStatus::kInvalidCell);
    assert(SafePlant(AKERNEL_PULT,1,1)==PlantStatus::kCardUnavailable);
    Give(AKERNEL_PULT,0,false);
    Give(AM_KERNEL_PULT);
    AAsm::reject=AKERNEL_PULT;
    assert(SafePlant(AKERNEL_PULT,1,1)==PlantStatus::kRejected);
    AAsm::reject=-1;
    assert(SafePlant(AKERNEL_PULT,1,1)==PlantStatus::kOk && planted.back()==AM_KERNEL_PULT);
    Reset(2);
    Give(ASEA_SHROOM);
    assert(SafePlant(ASEA_SHROOM,4,1)==PlantStatus::kOk);
    Add(ACATTAIL,4,2);
    Give(APUMPKIN);
    assert(SafePlant(APUMPKIN,4,2)==PlantStatus::kOk);
    Give(AM_LILY_PAD);
    Give(APUFF_SHROOM);
    assert(SafePlant(APUFF_SHROOM,3,1)==PlantStatus::kCarrierPending);
    assert(SafePlant(ASPIKEWEED,3,2)==PlantStatus::kRejected);
    assert(planted.back()==AM_LILY_PAD);
    Reset(3);
    Give(ALILY_PAD);
    Give(ACATTAIL);
    assert(!AIsSeedUsable(AGetSeedPtr(ACATTAIL)));
    assert(SafePlant(ACATTAIL,4,2)==PlantStatus::kOk);
}

void Fodder() {
    Reset(2);
    Add(ALILY_PAD,3,7);
    Add(APUMPKIN,3,7);
    Give(APUFF_SHROOM,0,false);
    Give(ASUN_SHROOM);
    SmartFodder controller;
    SmartFodder::Config cfg;
    cfg.rows={3};
    cfg.trigger_x=500;
    cfg.col=7;
    cfg.shovel_delay_cs=10;
    cfg.cell_cooldown_cs=20;
    controller.Start(cfg);
    aAliveZombieFilter={{AZOMBIE,3,450},{AGARGANTUAR,4,400},{AGIGA_GARGANTUAR,3,510}};
    Tick();
    assert(planted.empty());
    aAliveZombieFilter.back().x=500;
    Tick(1);
    assert(planted==std::vector<int>{ASUN_SHROOM});
    Tick(10);
    assert(removed.empty());
    Tick(11);
    assert(removed==std::vector<int>{ASUN_SHROOM} && aAlivePlantFilter.size()==2);
    seeds[0].ready=true;
    Tick(20);
    assert(planted.size()==1);
    Tick(21);
    assert(planted.back()==APUFF_SHROOM);
    SafeRemove(3,7,APUFF_SHROOM);
    Add(APUFF_SHROOM,3,7);
    Tick(31);
    assert(AGetPlantPtr(3,7,APUFF_SHROOM));
    controller.Stop();
    assert(ATickRunner::active.empty());
}

void Repair() {
    Reset();
    AutoRepair repair;
    AutoRepair::Config cfg;
    cfg.targets={{1,4,APUMPKIN}, {2,4,ATALL_NUT,.1,200}};
    cfg.min_sun=500;
    Add(APUMPKIN,1,4,100);
    Add(ATALL_NUT,2,4,150);
    Give(APUMPKIN);
    Give(ATALL_NUT);
    repair.Start(cfg);
    board.sun=499;
    Tick();
    board.sun=500;
    aAliveZombieFilter={{AGARGANTUAR,1,350}};
    Tick(1);
    assert(removed.empty());
    aAliveZombieFilter.clear();
    Tick(2);
    assert(removed==std::vector<int>{APUMPKIN} && planted==removed);
    AGetPlantPtr(1,4,APUMPKIN)->hp=1;
    seeds.front().ready=true;
    Tick(3);
    assert(planted==std::vector<int>({APUMPKIN,ATALL_NUT}));
    repair.Stop();
    Reset(2);
    Add(ALILY_PAD,3,4,10);
    Give(ALILY_PAD);
    cfg.targets={{3,4,ALILY_PAD}};
    repair.Start(cfg);
    Tick();
    assert(planted==std::vector<int>{ALILY_PAD});
    repair.Stop();
}

void Replace() {
    AutoRepair repair;
    AutoRepair::Config cfg;
    int aborted=0;
    cfg.on_cob_abort=[&] { ++aborted; };
    for (int state : {35,36}) {
        Reset(state==35 ? 2 : 4);
        const auto base=state==35 ? ALILY_PAD : AFLOWER_POT;
        auto& cannon=Add(ACOB_CANNON,3,4,20,37);
        Add(base,3,4);
        Give(base);
        Give(AKERNEL_PULT);
        Give(AM_KERNEL_PULT);
        Give(ACOB_CANNON);
        repair.Start(cfg);
        Tick();
        assert(!repair.Replacing() && removed.empty());
        cannon.state=state;
        board.types[AGIGA_GARGANTUAR]=true;
        Tick(1);
        board.types[AGIGA_GARGANTUAR]=false;
        board.sun=cfg.cob_replace_min_sun-1;
        Tick(2);
        assert(!aCobManager.erased && removed.empty());
        board.sun=cfg.cob_replace_min_sun;
        Tick(3);
        assert(aCobManager.erased==1 && removed==std::vector<int>{ACOB_CANNON});
        assert(repair.Replacing() && !aCobManager.resets);
        assert(planted==std::vector<int>({base,AKERNEL_PULT,AM_KERNEL_PULT}));
        Tick(4);
        assert(!aCobManager.resets);
        SafeRemove(3,5,AIMITATOR);
        Add(AKERNEL_PULT,3,5);
        Tick(5);
        assert(planted.back()==ACOB_CANNON && !repair.Replacing());
        assert(aCobManager.resets==1 && !aborted && AGetPlantPtr(3,4,ACOB_CANNON));
        repair.Stop();
    }
    Reset();
    Add(ACOB_CANNON,2,3,1,35);
    Give(AKERNEL_PULT);
    repair.Start(cfg);
    Tick();
    assert(removed.empty());
    Give(ACOB_CANNON);
    Tick(1);
    assert(repair.Replacing());
    Tick(1+cfg.cob_timeout_cs);
    assert(!repair.Replacing() && aborted==1 && aCobManager.resets==1);
    repair.Stop();
}

int main() {
    Scenes();
    Queries();
    CleanupGuards();
    CleanupTiming();
    CleanupAim();
    Reserves();
    Planting();
    Fodder();
    Repair();
    Replace();
    Reset();
    std::puts("PASS: 10 offline groups (i686)");
}

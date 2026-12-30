// SPDX-License-Identifier: GPL-3.0-only
// Compile with cpp/ext/tests before cpp/ext. No game process or wall clock.
#include <avz_auto/all.hpp>
#include <cstdio>
#include <tuple>

using namespace avz_auto;
static_assert(sizeof(void*) == 4);

bool Near(double a, double b) { return std::abs(a-b) < .0001; }

void Reset(int scene=0) {
    if (task.handle) task.handle.destroy();
    task = {};
    assert(ATickRunner::active.empty());
    board = {};
    next_wave_time.fill(INT_MIN);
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
    const double speed=.5*.47*47/46;
    assert(Near(t.Ttc(),200+160/speed) && Near(t.Deadline(373,50),t.Ttc()-423));
    assert(t.Predict(100)==600 && Near(t.Predict(300),600-100*speed));
    t.defense_x=600-50*speed;
    assert(Near(t.Ttc(),200) && Near(t.Predict(200),t.defense_x));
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

void Movement() {
    Reset(2);
    aAliveZombieFilter={{AZOMBIE,2,600,270,0,20,150,.3f,false,0,50},
                        {AGARGANTUAR,2,600,270,0,0,100,.32f},
                        {ACATAPULT_ZOMBIE,2,600,270,0,20,120,.25f},
                        {AZOMBONI,2,600,270,0,500,500,.2f,false,0,500},
                        {ADIGGER_ZOMBIE,2,600,270,32,500,500,.67f,false,0,500}};
    auto list=QueryThreats().threats;
    assert(list[0].PredictAim(50)==600 && list[0].Predict(50)==600);
    assert(Near(list[0].PredictAim(200),600-100*.3*.47*47/46));
    assert(Near(list[0].Predict(200),600-100*.37*.47*47/46));
    assert(Near(list[1].PredictAim(100),600-50*.32*.47*49/48));
    assert(Near(list[2].PredictAim(120),590) && Near(list[2].PredictAim(160),580));
    for (int dt : {70,120,160}) {
        list[2].defense_x=list[2].Predict(dt);
        assert(Near(list[2].Ttc(),dt));
    }
    assert(Near(list[3].PredictAim(100),580) && Near(list[3].Predict(100),575));
    assert(Near(list[4].PredictAim(100),533) && Near(list[4].Predict(100),532));

    // Missing live speed must select the current phase, including state 0.
    for (auto type : {AZOMBIE, ANEWSPAPER_ZOMBIE, ALADDER_ZOMBIE, APOLE_VAULTING_ZOMBIE}) {
        aAliveZombieFilter={{type,2,600}};
        const int n=type==APOLE_VAULTING_ZOMBIE ? 44 : 46;
        const auto t=QueryThreats().threats.front();
        assert(Near(t.speed,.37*.47*(n+1)/n) && t.speed==t.aim_speed);
    }
    for (auto [type,state,v] : std::vector<std::tuple<int,int,double>>{
             {ADOLPHIN_RIDER_ZOMBIE,53,.91}, {ASNORKEL_ZOMBIE,59,.3},
             {APOGO_ZOMBIE,20,.45}, {APOGO_ZOMBIE,28,.45}, {ABALLOON_ZOMBIE,73,.37},
             {ASNORKEL_ZOMBIE,58,.2}, {AZOMBONI,0,.25}}) {
        aAliveZombieFilter={{type,2,600,270,state,0,100}};
        auto t=QueryThreats().threats.front();
        assert(Near(t.PredictAim(100),600-v*(state==58 || type==AZOMBONI ? 100 : 40)));
    }

    for (int state : {20,27,28}) {
        for (int slow : {0,1000}) {
            const float live=state==20 ? .45f : 2.0f;
            aAliveZombieFilter={{APOGO_ZOMBIE,2,600,270,state,0,slow,live}};
            auto t=QueryThreats().threats.front();
            const double v=slow ? .18 : .45;
            assert(Near(t.PredictAim(373),600-373*v));
            assert(Near(t.Predict(373),600-373*v));
            t.defense_x=510;
            assert(Near(t.Ttc(),90/v));
        }
    }
    aAliveZombieFilter={{APOGO_ZOMBIE,2,600,270,0,0,0,.3f}};
    const auto walker=QueryThreats().threats.front();
    assert(Near(walker.PredictAim(373),600-373*.3*.47*47/46));
}

void AimActions() {
    Reset(2);
    aAliveZombieFilter={{AZOMBIE,2,509.2f,270,0,0,0,.3f,true},
                        {AZOMBIE,2,509.2f,270,0,0,0,.3f,false,0,400},
                        {ADIGGER_ZOMBIE,2,500,270,36,0,0,0,false,100},
                        {ADIGGER_ZOMBIE,2,500,270,37,0,0,.12f}};
    auto list=QueryThreats().threats;
    for (int i : {0,1}) {
        assert(list[i].PredictAim(373)==list[i].x && std::isfinite(list[i].Ttc()));
        auto shot=detail::BestShot(CurrentField(),list[i],list,0);
        assert(shot && shot->aim_x==509+36+21+7);
    }
    assert(list[0].Predict(373)<list[0].x);
    const double reverse=.12*.47*37/36;
    assert(list[2].PredictAim(100)==500 && Near(list[2].PredictAim(373),500+273*reverse));
    assert(Near(list[3].PredictAim(373),500+373*reverse) && list[3].Predict(373)<500);
    auto shot=detail::BestShot(CurrentField(),list[3],list,0);
    assert(shot && shot->aim_x==int(500+373*reverse)+36+21+7);
    for (int state : {16,30,52,67,68,69,70,71,72,77}) {
        aAliveZombieFilter={{AZOMBIE,2,600,270,state}};
        auto t=QueryThreats().threats.front();
        assert(t.PredictAim(373)==600 && t.speed>0);
    }
    // Left edge of the hurt box may reach 800, clicks end at 799.
    aAliveZombieFilter={{AZOMBIE,2,764,270,0,0,0,0,true},{AZOMBIE,2,765,270,0,0,0,0,true}};
    list=QueryThreats().threats;
    shot=detail::BestShot(CurrentField(),list[0],list,0);
    assert(shot && shot->aim_x==799 && !shot->Covers(CurrentField(),list[1],0));
    assert(!detail::BestShot(CurrentField(),list[1],list,0));
}

void Dancers() {
    const double walk=.45*.47*21/20, cycle=walk*12/23;
    for (int slow : {0,500}) {
        Reset(2);
        board.wave=9;
        board.clock=11759;
        aAliveZombieFilter={{ADANCING_ZOMBIE,2,729.7f,270,44,0,slow,.45f},
                            {ABACKUP_DANCER,1,759,270,44,0,slow,.45f},
                            {ABACKUP_DANCER,2,650,270,44,0,slow,.45f}};
        auto list=QueryThreats().threats;
        const double dt=slow ? 373*.5 : 373;
        for (auto& t : list) {
            assert(Near(t.Predict(373),t.x-walk*dt));
            assert(Near(t.PredictAim(373),t.x-cycle*dt));
        }
        auto shot=detail::BestShot(CurrentField(),list[0],list,board.clock);
        assert(shot && shot->aim_x==int(729.7-cycle*dt)+36+21+7);
        if (slow) assert(std::abs(list[0].PredictAim(373)-712.5)<5);
        detail::Shot miss{2,640,board.clock+373};
        miss.Deduct(CurrentField(),list,board.clock);
        assert(list[1].hp==270);
        for (auto& t : list) assert(shot->Covers(CurrentField(),t,board.clock));
        if (slow) aAliveZombieFilter[0].x=712.5f;
        assert(shot->Covers(CurrentField(),QueryThreats().threats.front(),shot->impact));
    }
    for (int state : {41,42,43,45,46,47,48,49,50}) {
        aAliveZombieFilter={{state==50 ? ABACKUP_DANCER : ADANCING_ZOMBIE,
                             2,600,270,state,0,0,0,false,100}};
        const int pause=state<=43 || state==50 ? 100 : 0;
        assert(Near(QueryThreats().threats.front().PredictAim(373),600-cycle*(373-pause)));
    }
    for (int countdown : {0,80}) {
        aAliveZombieFilter={{ADANCING_ZOMBIE,2,600,270,40,0,0,0,false,countdown}};
        assert(Near(QueryThreats().threats.front().PredictAim(373),
                    600-.5*.47*27/26*(countdown ? countdown : 373)));
    }
}

void TroupeChill() {
    Reset();
    aAliveZombieFilter={{ADANCING_ZOMBIE,2,600,270,44,0,1000},
                        {ABACKUP_DANCER,1,600,270,44},
                        {ABACKUP_DANCER,3,600,270,44}};
    auto& leader=aAliveZombieFilter[0];
    auto& first=aAliveZombieFilter[1];
    auto& last=aAliveZombieFilter[2];
    leader.id=first.related_id=last.related_id=1;
    leader.follower_ids={2,0,0,3};
    first.id=2;
    last.id=3;
    const double walk=.45*.47*21/20, cycle=walk*12/23;
    auto check=[&] {
        const auto list=QueryThreats().threats;
        assert(list.size()==3);
        for (const auto& t : list) {
            assert(t.aim_slow==1000 && Near(t.PredictAim(373),600-373*cycle*.5));
            assert(t.slow==t.zombie->SlowCountdown());
        }
        assert(list[1].slow==0 && Near(list[1].Predict(373),600-373*walk));
        assert(Near(list[1].Ttc(),600/walk));
    };
    check();
    leader.slow=0;
    last.slow=1000;
    check();
    leader.slow=200;
    check();

    last.exists=false;
    assert(QueryThreats().threats[1].aim_slow==200);
    last.exists=true;
    last.type=AZOMBIE;
    assert(QueryThreats().threats[1].aim_slow==200);
    leader.exists=false;
    assert(QueryThreats().threats[1].aim_slow==0);
    leader.exists=true;
    leader.type=AZOMBIE;
    assert(QueryThreats().threats[1].aim_slow==0);
    leader.type=ADANCING_ZOMBIE;
    leader.id+=0x10000; // Same slot, new generation.
    assert(QueryThreats().threats[1].aim_slow==0);
    first.related_id=0;
    first.slow=100;
    assert(QueryThreats().threats[1].aim_slow==100);
}

void CleanupRightEdge() {
    Reset();
    board.wave=20;
    aCobManager.times={0,0,0,0};
    aAliveZombieFilter={{ABACKUP_DANCER,2,786,270,44,0,1000}};
    auto left=[](int dt) {
        const auto t=QueryThreats().threats.front();
        return int(t.PredictAim(dt))+t.zombie->BulletAbscissa();
    };
    // At the old cutoff a fresh shot qualified while a 60 cs old shot missed.
    assert(left(373)==800 && left(313)>800);
    SmartCleanup::Config cfg;
    cfg.poll_interval_cs=44;
    SmartCleanup::Launch(cfg);
    assert(aCobManager.shots.empty());
    for (int x : {781,769}) {
        aAliveZombieFilter.front().x=float(x);
        Poll();
        assert(aCobManager.shots.empty());
    }
    // Chilled target enters the board before its prediction reaches 770.
    aAliveZombieFilter.front().x=764;
    assert(left(0)==800 && left(373)>770);
    Poll();
    assert(aCobManager.shots.size()==1);

    Reset();
    board.wave=20;
    aCobManager.times={0,0,0,0};
    aAliveZombieFilter={{ADANCING_ZOMBIE,2,779,270,44}};
    assert(left(373)==771);
    SmartCleanup::Launch(cfg);
    assert(aCobManager.shots.empty());
    aAliveZombieFilter.front().x-=1;
    assert(left(373)==770);
    Poll();
    assert(aCobManager.shots.size()==1);
    const int launch=board.clock;
    for (int elapsed=44; elapsed<=220; elapsed+=44) {
        Poll();
        assert(left(373-elapsed)>770 && left(373-elapsed)<=800);
        assert(board.clock==launch+elapsed && aCobManager.shots.size()==1);
    }

    Reset();
    aAliveZombieFilter={{AZOMBIE,2,759,270,0,0,0,0,true},
                        {ADIGGER_ZOMBIE,2,754,270,37,0,1000}};
    auto list=QueryThreats().threats;
    const auto field=CurrentField();
    auto shot=detail::BestShot(field,list[0],list,0);
    assert(shot && shot->Covers(field,list[1],0));
    assert(list[1].aim_speed<0 && !detail::BestShot(field,list[1],list,0));
    shot->Deduct(field,list,0);
    assert(list[0].hp==0 && list[1].hp==0);

    // A marginal secondary target must not pull the shot away from the anchor.
    aAliveZombieFilter={{AZOMBIE,2,564,270,0,0,0,0,true},
                        {ABACKUP_DANCER,2,781,270,44,0,1000}};
    list=QueryThreats().threats;
    shot=detail::BestShot(field,list[0],list,0);
    assert(shot && shot->aim_x==600+21+7);
}

void CleanupGuards() {
    // Give each guard a reachable target and a ready cob, even when cancellation is expected.
    auto launch = [](bool cancel, int target=0) {
        SmartCleanup::Config cfg;
        cfg.target_wave=target;
        aAliveZombieFilter={{AZOMBIE,2,600}};
        aCobManager.times={0};
        SmartCleanup::Launch(cfg);
        assert(task.handle.done()==cancel);
        assert(aCobManager.shots.size()==(cancel ? 0u : 1u));
    };

    Reset();
    board.wave=10;
    launch(true,9);
    for (int wave : {5,9,19,20}) {
        Reset();
        board.wave=wave;
        launch(false,wave==9 ? 9 : 0);
        ++board.wave;
        aAliveZombieFilter={{AZOMBIE,5,500}};
        aCobManager.times={0};
        Poll();
        assert(task.handle.done() && aCobManager.shots.size()==1);
    }

    for (int wave : {9,19,29}) {
        for (int huge : {500,374,373,0}) {
            Reset(2);
            board.total_wave=30;
            board.wave=wave;
            board.refresh=1;
            board.huge=huge;
            launch(huge==373);
        }
        // The same stopped counters can also mean one tick until the flag wave.
        Reset(2);
        board.total_wave=30;
        board.wave=wave;
        board.refresh=1;
        next_wave_time[wave+1]=-1;
        launch(true);
    }

    // A known flag wave can still be far away even at refresh=200.
    Reset();
    board.wave=9;
    board.refresh=200;
    next_wave_time[10]=-945;
    launch(false);
    board.refresh=1;
    next_wave_time[10]=-1;
    Poll();
    assert(task.handle.done());

    for (int refresh : {374,373,200}) {
        Reset();
        board.wave=5;
        board.refresh=refresh;
        launch(refresh!=374);
    }
    for (int next : {-374,-373}) {
        Reset();
        board.wave=5;
        board.refresh=500;
        next_wave_time[6]=next;
        launch(next==-373);
    }
    for (int wave : {5,9}) {
        for (int remaining : {388,387}) {
            Reset(4);
            board.wave=wave;
            board.refresh=wave==5 ? remaining : 1;
            board.huge=wave==9 ? remaining : 0;
            launch(remaining==387);
        }
    }

    // Recheck before each poll, including w20 in a longer level.
    for (int wave : {5,9,19,20}) {
        Reset();
        board.total_wave=30;
        board.wave=wave;
        SmartCleanup::Launch({});
        assert(!task.handle.done());
        aAliveZombieFilter={{AZOMBIE,2,600}};
        aCobManager.times={0};
        if (wave==9 || wave==19) board.huge=373;
        else board.refresh=373;
        Poll();
        assert(task.handle.done() && aCobManager.shots.empty());
    }

    for (int total : {10,20,30}) {
        Reset();
        board.wave=board.total_wave=total;
        board.level_end=1;
        launch(true);

        Reset();
        board.wave=board.total_wave=total;
        board.refresh=1;
        launch(false);
        aAliveZombieFilter.clear();
        Poll();
        assert(!task.handle.done());
        board.clock=373-task.handle.promise().delay;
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
    cfg.defense_x[1]=494;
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
    aAliveZombieFilter.front().x=365;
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

void ReserveRescue() {
    for (auto type : {ABACKUP_DANCER, ADANCING_ZOMBIE, AZOMBIE}) {
        assert(!HighRisk(type));
        for (bool eating : {false,true}) {
            Reset(2);
            board.wave=9;
            Add(ACOB_CANNON,6,6);
            aCobManager.times={0,0,0,0};
            aAliveZombieFilter={{type,6,740,270,type==AZOMBIE ? 0 : 44}};
            SmartCleanup::Config cfg;
            cfg.allow_break_reserve=true;
            cfg.reserve_cobs=4;
            int broken=0;
            cfg.on_reserve_broken=[&] { ++broken; };
            SmartCleanup::Launch(cfg);
            assert(aCobManager.shots.empty() && !broken);
            auto& z=aAliveZombieFilter.front();
            auto t=QueryThreats(cfg).threats.front();
            const int critical=373+cfg.critical_margin_cs;
            z.x=float(t.defense_x+t.speed*(critical+1));
            Poll();
            assert(aCobManager.shots.empty() && !broken);
            z.eating=eating;
            z.x=eating ? 509.2f : float(t.defense_x+t.speed*(critical-1));
            t=QueryThreats(cfg).threats.front();
            assert(eating ? t.Ttc()==0 : t.Ttc()>373 && t.Ttc()<=critical);
            Poll();
            assert(broken==1 && aCobManager.shots.size()==1 && aCobManager.shots[0].row==5);
            Poll();
            Poll();
            assert(broken==1 && aCobManager.shots.size()==1);
        }
    }
    // The critical window is inclusive even when it opens before the normal
    // firing window during the hold period.
    Reset(2);
    board.wave=9;
    aCobManager.times={0};
    aAliveZombieFilter={{AZOMBIE,2,100}};
    SmartCleanup::Config cfg;
    cfg.min_hold_time=600;
    cfg.margin_cs=0;
    cfg.reserve_cobs=1;
    cfg.allow_break_reserve=true;
    const int critical=373+cfg.critical_margin_cs;
    cfg.defense_x[2]=QueryThreats().threats.front().Predict(critical);
    assert(QueryThreats(cfg).threats.front().Ttc()==critical);
    SmartCleanup::Launch(cfg);
    assert(aCobManager.shots.size()==1);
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
    Movement();
    AimActions();
    Dancers();
    TroupeChill();
    CleanupRightEdge();
    CleanupGuards();
    CleanupTiming();
    CleanupAim();
    Reserves();
    ReserveRescue();
    Planting();
    Fodder();
    Repair();
    Replace();
    Reset();
    std::puts("PASS: 16 offline groups (i686)");
}

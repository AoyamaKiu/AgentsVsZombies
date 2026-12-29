// PE 经典十炮（纯策略脚本，基于官方阵型码，无脚手架耦合）
// 对应官方阵型码：[PE] 经典十炮
//   LI43NMQIf+0BJn+XFVJsVKYzdt9sSCAUtBC4dszuTGQYUlTsWEF5Vg==
// 核心思路：以 AvZ2 教程 jing_dian_12_connect.cpp 为范本，
// 将 12 炮 P6（601cs * 6 = 3606cs）改为 10 炮 P5（700cs * 5 = 3500cs >= 3475cs），
// w20 使用冰消珊瑚（不用炮消），并按海豚出怪动态管理 (3, 7) / (4, 7) 临时高坚果。
//
// 坐标约定：全部为 1 起 (row, col)，与 AvZ2 接口一致。

#include <avz.h>

// AvZ2 中每个 APlantFixer 实例仅修补一种植物，因此高坚果单独声明实例
APlantFixer tallNutFixer;

// 海豚防线过渡助手：高坚果冷却期间在 (4, 8) 补睡莲挡 4 路海豚，就绪后补种 (4, 7)
ATickRunner dolphinHelper;

// 巨人贴近保护助手：仅当白/红眼巨人逼近 5-6 列玉米炮（mX ∈ [480, 620]）时在 7 列放零费/低费垫材
ATickRunner giantFodderHelper;

// 残血炮实时补种助手：无巨人轮次中，一旦半血以下玉米炮进入冷却（35/36）立即原地铲重种
ATickRunner cobRepairHelper;
static bool g_cobRepairBusy = false;

// 玉米炮状态枚举（Plant.h:L64-L67，已核验 STATE_COBCANNON_READY == 37）
constexpr int kStateCobArming = 35;
constexpr int kStateCobLoading = 36;

// 查找血量低于一半（Hp < HpMax / 2）的受损玉米加农炮，优先返回血量最低的一门（1 起炮尾坐标）
// onlyCooling=true 时仅筛选已发射完正处于装填冷却（35/36）的炮，避开 READY(37) 与 FIRING(38)
static bool FindMostDamagedCob(int& outRow, int& outCol, bool onlyCooling = false)
{
    int minHp = INT_MAX;
    bool found = false;
    for (auto&& p : aAlivePlantFilter) {
        if (p.Type() != ACOB_CANNON) {
            continue;
        }
        if (onlyCooling && p.State() != kStateCobArming && p.State() != kStateCobLoading) {
            continue;
        }
        const int threshold = p.HpMax() / 2;
        if (p.Hp() < threshold && p.Hp() < minHp) {
            minHp = p.Hp();
            outRow = p.Row() + 1;
            outCol = p.Col() + 1;
            found = true;
        }
    }
    return found;
}

// 趁受损炮刚发射完进入冷却（3475cs）立即原地铲重种：
// 借助模仿玉米投手免除 750cs 冷却等待，变身 320cs + 新炮初始装填 625cs = 945cs << 3475cs，
// 无需等到 w9/w19，甚至比原炮自然冷却更快就绪。
static ACoroutine RepairDamagedCobNow(int row, int col)
{
    g_cobRepairBusy = true;
    const bool isWater = (row == 3 || row == 4);

    aCobManager.EraseFromList(row, col);
    ARemovePlant(row, col, std::vector<int>{ACOB_CANNON});
    co_await 1;

    // 炮尾种植原版玉米投手（水路兜底补睡莲）
    if (isWater && AGetPlantPtr(row, col, ALILY_PAD) == nullptr) {
        co_await [] { return AIsSeedUsable(ALILY_PAD); };
        ACard(ALILY_PAD, row, col);
    }
    ACard(AKERNEL_PULT, row, col);

    // 炮头紧接种植模仿玉米投手（免等 750cs CD）
    if (isWater && AGetPlantPtr(row, col + 1, ALILY_PAD) == nullptr) {
        co_await [] { return AIsSeedUsable(ALILY_PAD); };
        ACard(ALILY_PAD, row, col + 1);
    }
    ACard(AM_KERNEL_PULT, row, col + 1);

    // 等待两格均为已变身的玉米投手（覆盖模仿者约 320cs 变身）且加农炮可用
    co_await [row, col] {
        return AGetPlantPtr(row, col, AKERNEL_PULT) != nullptr &&
               AGetPlantPtr(row, col + 1, AKERNEL_PULT) != nullptr &&
               AIsSeedUsable(ACOB_CANNON);
    };
    ACard(ACOB_CANNON, row, col);
    co_await 1;

    aCobManager.AutoSetList();
    g_cobRepairBusy = false;
}

// 判定场上是否仍有需要补炮的剩余僵尸（排除蹦极与矿工）
// 矿工出土后由后场 (1, 2) / (6, 2) 忧郁菇自清，不需浪费玉米炮
static bool HasNonMinerThreat()
{
    for (auto&& z : aAliveZombieFilter) {
        if (z.IsDead() || z.IsDisappeared()) {
            continue;
        }
        if (z.Type() == ABUNGEE_ZOMBIE || z.Type() == ADIGGER_ZOMBIE) {
            continue;
        }
        return true;
    }
    return false;
}

// 非阻塞查询当前已就绪的玉米炮数量（避免触发默认弹窗）
static int CountReadyCobs()
{
    int count = 0;
    for (const auto& info : aCobManager.GetRecoverList()) {
        if (info.ptr != nullptr && info.recoverTime == 0) {
            ++count;
        }
    }
    return count;
}

// 收尾按需补炮：最多补发 maxPairs 对 PP，场上仅剩矿工/蹦极或无怪时自动跳过
static ACoroutine EndingCleanup(int wave, bool checkRefresh, int maxPairs)
{
    for (int i = 0; i < maxPairs; ++i) {
        co_await [wave, checkRefresh] {
            auto* mainObj = AGetMainObject();
            if (checkRefresh && mainObj &&
                (ANowWave() != wave || mainObj->HugeWaveCountdown() > 0)) {
                return true;
            }
            return !HasNonMinerThreat() || CountReadyCobs() >= 2;
        };

        auto* mainObj = AGetMainObject();
        if (checkRefresh && mainObj &&
            (ANowWave() != wave || mainObj->HugeWaveCountdown() > 0)) {
            co_return;
        }
        if (!HasNonMinerThreat()) {
            co_return;
        }
        aCobManager.Fire({{2, 8.2f}, {5, 8.2f}});
        // 每次补炸后留 750cs（与 P5-750 节拍一致）
        co_await 750;
    }
}

void AScript()
{
    // 仅在第一轮设置包含红眼、白眼、海豚、蹦极、舞王、气球、橄榄的自然出怪；
    // 后续几轮交由游戏内置算法自然分配（static 变量在同进程多轮重载间保持）。
    static bool isFirstRound = true;
    if (isFirstRound) {
        isFirstRound = false;
        auto zombieTypes = ACreateRandomTypeList({
            AGIGA_GARGANTUAR,      // 红眼
            AGARGANTUAR,           // 白眼
            ADOLPHIN_RIDER_ZOMBIE, // 海豚
            ABUNGEE_ZOMBIE,        // 蹦极
            ADANCING_ZOMBIE,       // 舞王
            ABALLOON_ZOMBIE,       // 气球
            AFOOTBALL_ZOMBIE,      // 橄榄
            APOLE_VAULTING_ZOMBIE, // 撑杆
            AZOMBONI,              // 冰车
        });
        ASetZombies(zombieTypes, ASetZombieMode::INTERNAL);
    }

    // 检测本轮是否符合「有残血炮且无巨人」的换炮条件（必须在 ASetZombies 之后读取出怪列表）
    bool* zombieList = AGetZombieTypeList();
    const bool hasGiants = zombieList[AGARGANTUAR] || zombieList[AGIGA_GARGANTUAR];
    int repairRow = 0;
    int repairCol = 0;
    const bool needCobRepair = !hasGiants && FindMostDamagedCob(repairRow, repairCol);

    // 选卡：带上樱桃炸弹应对 w10/延迟刷新；垫材精简为 3 张（无胆小菇）
    if (needCobRepair) {
        ASelectCards({
            ATALL_NUT,      // 高坚果（有海豚时临时挡 (3, 7) / (4, 7)）
            ALILY_PAD,      // 睡莲（高坚果垫底、(4, 8) 临时挡海豚、w20 冰消珊瑚）
            ABLOVER,        // 三叶草（吹气球）
            AICE_SHROOM,    // 寒冰菇（w20 冰消珊瑚）
            ACOFFEE_BEAN,   // 咖啡豆（白昼唤醒 w20 寒冰菇）
            ASQUASH,        // 倭瓜（备用应急）
            ACHERRY_BOMB,   // 樱桃炸弹（w10 消延迟刷新）
            AKERNEL_PULT,   // 玉米投手（补种受损玉米炮）
            AM_KERNEL_PULT, // 模仿玉米投手（免等 750cs 冷却）
            ACOB_CANNON,    // 玉米加农炮（补种受损玉米炮）
        });
    } else {
        ASelectCards({
            ATALL_NUT,      // 高坚果（有海豚时临时挡 (3, 7) / (4, 7)）
            ALILY_PAD,      // 睡莲（高坚果垫底、(4, 8) 临时挡海豚、w20 冰消珊瑚）
            ABLOVER,        // 三叶草（吹气球）
            AICE_SHROOM,    // 寒冰菇（w20 冰消珊瑚）
            ACOFFEE_BEAN,   // 咖啡豆（白昼唤醒 w20 寒冰菇）
            ASQUASH,        // 倭瓜（备用应急）
            ACHERRY_BOMB,   // 樱桃炸弹（w10 消延迟刷新）
            APUFF_SHROOM,   // 小喷菇（巨人逼近 7 列应急垫材，0 阳光）
            AM_PUFF_SHROOM, // 模仿小喷菇（0 阳光）
            ASUN_SHROOM,    // 阳光菇（应急垫材）
        });
    }

    // 中途续档时首波连接已过，炮表须在选卡后直接初始化。
    aCobManager.AutoSetList();

    // 开局首帧初始化自动收集、巨人应急垫材、冷却期补炮与海豚临时防线
    AConnect(ATime(1, -599), [hasGiants, needCobRepair] {
        aItemCollector.Start();

        // 先停止可能残留的辅助线程，确保跨选卡可重入
        dolphinHelper.Stop();
        tallNutFixer.Stop();
        giantFodderHelper.Stop();
        cobRepairHelper.Stop();
        g_cobRepairBusy = false;

        // 无巨人换炮轮次：趁半血以下炮刚发射完进入冷却（35/36）立即原地铲重种
        // （变身 320cs + 装填 625cs = 945cs << 3475cs，不用等 w9/w19，也不浪费装填时间）
        if (needCobRepair) {
            cobRepairHelper.Start([] {
                if (g_cobRepairBusy || AGetMainObject()->GameClock() % 10 != 0) {
                    return;
                }
                if (!AIsSeedUsable(ACOB_CANNON) ||
                    !AIsSeedUsable(AKERNEL_PULT) ||
                    !AIsSeedUsable(AM_KERNEL_PULT)) {
                    return;
                }
                int row = 0;
                int col = 0;
                if (FindMostDamagedCob(row, col, /*onlyCooling=*/true)) {
                    ACoLaunch([row, col] { return RepairDamagedCobNow(row, col); });
                }
            });
        }

        // 仅在有巨人轮次启用「按位置触发」的 7 列救急垫材（平时零阳光消耗，不盲铺）
        if (hasGiants) {
            giantFodderHelper.Start([] {
                if (AGetMainObject()->GameClock() % 10 != 0) {
                    return;
                }
                bool needPad[6] = {};
                for (auto&& z : aAliveZombieFilter) {
                    if (z.IsDead() || z.IsDisappeared() || z.Hp() <= 0) {
                        continue;
                    }
                    if (z.Type() != AGARGANTUAR && z.Type() != AGIGA_GARGANTUAR) {
                        continue;
                    }
                    const int r = z.Row();
                    const float x = z.Abscissa();
                    // 巨人砸 5-6 列炮阈值 mX <= 510；提前在 7 列（砸击线 mX <= 600）拦停拖延 207/413cs
                    if (r >= 0 && r < 6 && x >= 480.0f && x <= 620.0f) {
                        needPad[r] = true;
                    }
                }
                constexpr APlantType kFodderCards[] = {
                    APUFF_SHROOM,
                    AM_PUFF_SHROOM,
                    ASUN_SHROOM,
                };
                for (int r : {1, 2, 5, 6}) {
                    if (!needPad[r - 1]) {
                        continue;
                    }
                    if (AAsm::GetPlantRejectType(APUFF_SHROOM, r - 1, 6) != AAsm::NIL) {
                        continue;
                    }
                    for (APlantType card : kFodderCards) {
                        if (AIsSeedUsable(card)) {
                            ACard(card, r, 7);
                            return; // 每拍最多补一格
                        }
                    }
                    return;
                }
            });
        }

        // 高坚果不主动铲除（节省阳光）；仅当本选卡出现海豚骑士僵尸时补充部署
        if (!AGetZombieTypeList()[ADOLPHIN_RIDER_ZOMBIE]) {
            return;
        }

        // 有海豚 step 1：开局优先保证 (3, 7) 有睡莲与高坚果（已有高坚果时直接跳过）
        if (AGetPlantPtr(3, 7, ATALL_NUT) == nullptr) {
            if (AGetPlantPtr(3, 7, ALILY_PAD) == nullptr) {
                ACard(ALILY_PAD, 3, 7);
            }
            ACard(ATALL_NUT, 3, 7);
        }

        // 若预设阵型码已同时自带 (3, 7) 与 (4, 7) 高坚果，直接开启双格修补器
        if (AGetPlantPtr(3, 7, ATALL_NUT) != nullptr &&
            AGetPlantPtr(4, 7, ATALL_NUT) != nullptr) {
            ARemovePlant(4, 8, std::vector<int>{ALILY_PAD});
            tallNutFixer.Start(ATALL_NUT, {{3, 7}, {4, 7}}, 2000);
            return;
        }

        // 有海豚 step 2：高坚果冷却（3000cs）期间在 (4, 8) 补睡莲阻挡 4 路海豚；
        // 高坚果卡片可用后优先补齐 (4, 7) 睡莲与高坚果，铲除 (4, 8) 临时睡莲，
        // 开启 tallNutFixer 维护双格高坚果并停止本助手。
        dolphinHelper.Start([] {
            if (AGetMainObject()->GameClock() % 10 != 0) {
                return;
            }

            // 兜底补齐 (3, 7)（防止开局短暂资源或睡莲冲突）
            if (AGetPlantPtr(3, 7, ATALL_NUT) == nullptr) {
                if (AIsSeedUsable(ATALL_NUT)) {
                    if (AGetPlantPtr(3, 7, ALILY_PAD) == nullptr && AIsSeedUsable(ALILY_PAD)) {
                        ACard(ALILY_PAD, 3, 7);
                    }
                    if (AGetPlantPtr(3, 7, ALILY_PAD) != nullptr) {
                        ACard(ATALL_NUT, 3, 7);
                    }
                }
                return;
            }

            // (4, 7) 高坚果未就位
            if (AGetPlantPtr(4, 7, ATALL_NUT) == nullptr) {
                if (AIsSeedUsable(ATALL_NUT)) {
                    // 高坚果已冷却好：优先在 (4, 7) 补睡莲并种下高坚果
                    if (AGetPlantPtr(4, 7, ALILY_PAD) == nullptr && AIsSeedUsable(ALILY_PAD)) {
                        ACard(ALILY_PAD, 4, 7);
                    }
                    if (AGetPlantPtr(4, 7, ALILY_PAD) != nullptr) {
                        ACard(ATALL_NUT, 4, 7);
                    }
                } else if (AGetPlantPtr(4, 8, ALILY_PAD) == nullptr && AIsSeedUsable(ALILY_PAD)) {
                    // 高坚果冷却中：持续在 (4, 8) 放睡莲临时阻挡 4 路海豚
                    ACard(ALILY_PAD, 4, 8);
                }
            }

            // (3, 7) 与 (4, 7) 均就位：撤除 (4, 8) 临时睡莲，转交 tallNutFixer 维护
            if (AGetPlantPtr(3, 7, ATALL_NUT) != nullptr &&
                AGetPlantPtr(4, 7, ATALL_NUT) != nullptr) {
                ARemovePlant(4, 8, std::vector<int>{ALILY_PAD});
                tallNutFixer.Start(ATALL_NUT, {{3, 7}, {4, 7}}, 2000);
                dolphinHelper.Stop();
            }
        });
    });

    // 简易防空：气球飞入 3 列以内时自动在 (1, 9) 吹三叶草
    AConnect(ATime(1, 0), [] {
        AConnect([] {
            if (AGetMainObject()->GameClock() % 20 != 0 || !AIsSeedUsable(ABLOVER)) {
                return false;
            }
            for (auto&& z : aAliveZombieFilter) {
                if (z.Type() == ABALLOON_ZOMBIE && z.Abscissa() < 240.0f) {
                    return true;
                }
            }
            return false;
        }, [] {
            ACard(ABLOVER, 1, 9);
        });
    });

    // =========================================================================
    // 主体节奏：P5-750 纯炮循环（等效波长 750cs，5 波一轮 = 3750cs >= 3475cs）
    // 方案 2：命中延后 50cs 至 550cs（177cs 发炮），等破土伴舞完成 150cs 上升恢复满额半径
    // 同时由 giantFodderHelper 仅在白/红眼巨人逼近 7 列时按需放垫材防砸炮
    // =========================================================================
    for (int wave : {1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17, 18, 19}) {
        AConnect(ATime(wave, 550 - 373), [] {
            aCobManager.Fire({{2, 8.2f}, {5, 8.2f}});
        });
    }

    // w10 旗帜波：普通怪出生右移 +40px（820..859），且 w9 已收尾无前波残血巨人砸炮风险
    // 延后至 600cs 命中（227cs 发炮）并将落点右移至 8.8 列；同时补一枚樱桃炸弹消延迟刷新
    AConnect(ATime(10, 600 - 100), [] {
        if (!AIsSeedUsable(ACHERRY_BOMB)) {
            return;
        }
        for (auto [r, c] : {std::pair{2, 9}, std::pair{5, 9}, std::pair{2, 8}, std::pair{5, 8}}) {
            if (AAsm::GetPlantRejectType(ACHERRY_BOMB, r - 1, c - 1) == AAsm::NIL) {
                ACard(ACHERRY_BOMB, r, c);
                return;
            }
        }
    });
    AConnect(ATime(10, 600 - 373), [] {
        aCobManager.Fire({{2, 8.8f}, {5, 8.8f}});
    });

    // w9 / w19 收尾：所有轮次均保留按需收尾补炸（防止慢速普通僵尸啃炮，仍排除矿工与蹦极）
    AConnect(ATime(9, 877), [] {
        ACoLaunch([] { return EndingCleanup(9, true, 3); });
    });
    AConnect(ATime(19, 877), [] {
        ACoLaunch([] { return EndingCleanup(19, true, 3); });
    });

    // w20 旗帜波：冰消珊瑚（不用炮消）+ 常规 PP
    // 珊瑚在 w20 刷新后 200..250cs 冒出；白昼睡莲+寒冰菇+咖啡豆唤醒耗时 298cs（偶有 299cs）。
    // 在 100 - 298 = -198cs 种于空水格 (3, 8)，寒冰菇约在 100cs 生效并冻结水面 300cs（100..400cs）。
    AConnect(ATime(20, 100 - 298), [] {
        ACard({ALILY_PAD, AICE_SHROOM, ACOFFEE_BEAN}, 3, 8);
    });
    // 寒冰菇在 100cs 生效并冻结约 400cs（至 500cs）；目标在 600cs 命中（刚好卡解冻后），
    // 扣除陆路炮飞行 373cs，故在 600 - 373 = 227cs 发炮（早于 927cs 的收尾检查，不抢炮）。
    AConnect(ATime(20, 600 - 373), [] {
        aCobManager.Fire({{2, 8.25f}, {5, 8.25f}});
    });
    // w20 收尾：等 600cs 主炮命中结算后再检残怪（排除矿工与蹦极），最多补发 4 对 PP
    AConnect(ATime(20, 927), [] {
        ACoLaunch([] { return EndingCleanup(20, false, 4); });
    });

    // w20 收尾：仅停止辅助线程，保留已付费的高坚果与睡莲不铲除（节省阳光）
    AConnect(ATime(20, 3000), [] {
        dolphinHelper.Stop();
        tallNutFixer.Stop();
        giantFodderHelper.Stop();
        cobRepairHelper.Stop();
    });
}

# 战术理念转 AvZ2 代码映射手册

本手册面向 LLM 与阵解编译器设计，建立「人类 PvZ 生存无尽战术概念」与「官方 `AvZ2`（`__AVZ_VERSION__ = 261220`）现代 C++ 惯用写法」之间的确定性映射。当前版本汇总经典阵型剖析全部 `23` 套代表阵型（`PE`/`DE`/`NE`/`FE`/`RE`/`ME`）的 `25` 项可复用模式、`PE10` 真机三轮实战验证结论及多周期双冰六炮实战经验。

> [!IMPORTANT]
> 本手册所有 `AvZ2` API 签名、全局对象、宏与枚举均逐项核验自 `external/AsmVsZombies/inc/` 与 `src/`（精确标注 `file:Lxxx`）。全部 C++ 代码片段均为原创极简教学模板，未从 AvZScript 社区参考脚本集（未声明开源许可，仅供机制对照） 复制源码，且严禁在 `AvZ2` 示例中混入 `AvZ1` 旧式接口。全篇坐标统一为 **1 起 `(row, col)`**；涉及 `0` 起内存字段时均显式说明。

## 1 AvZ2 脚本骨架与版本迁移

### 1.1 最小脚本与协程范式

`AvZ2` 提供两类入口形态：事件连接式 `AScript()` 与 C++20 协程入口 `ACoScript()`（`external/AsmVsZombies/inc/avz.h:L6-L11`）。

```cpp
#include "avz.h"

// 方式一：声明式时间连接（推荐用于编译期自动生成与静态分析）
void AScript() {
    ASetReloadMode(AReloadMode::MAIN_UI_OR_FIGHT_UI);
    ASelectCards({
        AICE_SHROOM, AM_ICE_SHROOM, ACOFFEE_BEAN, ADOOM_SHROOM,
        ALILY_PAD, ACHERRY_BOMB, ASQUASH, ABLOVER, APUMPKIN, APUFF_SHROOM,
    });

    // 若固定炮序至关重要，显式调用 SetList；否则框架 BeforeScript 自动执行 AutoSetList
    aCobManager.SetList({{3, 1}, {4, 1}, {3, 3}, {4, 3}});

    AConnect(ATime(1, 341 - 376), [] {
        aCobManager.Fire({{2, 8.8f}, {5, 8.8f}});
    });
}
```

对于需要跨帧等待或按条件循环的收尾逻辑，可使用 `ACoScript()` 协程（`avz.h:L8-L11`、`avz_coroutine.h:L44-L56`）：

```cpp
#include "avz.h"

// 方式二：协程顺序流（内部经由 ACoLaunch 安全启动，避免裸协程悬空）
ACoScript() {
    ASetReloadMode(AReloadMode::MAIN_UI_OR_FIGHT_UI);
    ASelectCards({AICE_SHROOM, ACOFFEE_BEAN, ADOOM_SHROOM, ALILY_PAD, ACHERRY_BOMB});

    co_await ATime(1, 341 - 376);
    aCobManager.Fire({{2, 8.8f}, {5, 8.8f}});

    // 等待条件成立：以谓词挂起直至满足（此处为「条件为真时唤醒」）
    co_await [] { return AGetMainObject()->Wave() >= 2; };
}
```

> [!NOTE]
> `AConnect(ATime(w, t), func)` 当 `func` 返回 `bool` 时语义为**持续轮询器**：返回 `true` 下一帧继续执行，返回 `false` 自动停止（`avz_connector.h:L97-L106`）。切勿与 `co_await` 的谓词语义混淆。

### 1.2 核心全局对象与常用函数索引

| 符号 / 接口 | 所属头文件与行号 | 核心职责与关键约束 |
| :--- | :--- | :--- |
| `aCobManager` | `libavz.h:L29`、`avz_cob_manager.h:L111-L240` | 炮管管理器；提供 `SetList`、`AutoSetList`、`Fire`、`RecoverFire`、`RoofFire`、`RecoverRoofFire`、`GetRoofFlyTime`、`Skip`、`EraseFromList`、`GetRecoverList`、`SetSequentialMode` |
| `aIceFiller` | `libavz.h:L27`、`avz_smart.h:L55-L140` | 白昼自动存冰器；`Start` 拒绝夜间场地（`avz_smart.cpp:L134-L137`），`SetIceSeedList` 指定冰卡优先级，`Coffee()` 自动唤醒低优先级存冰 |
| `aPlantFixer` | `libavz.h:L28`、`avz_smart.h:L143-L217` | 植物自动修补器；单实例仅修一种植物，`Start(plantType, lst, fixHp)` 默认血量阈值 `150` |
| `aItemCollector` | `libavz.h:L26`、`avz_smart.h:L6-L49` | 掉落物收集器；`Start()` 启动，可用 `SetTypeList` 筛选 |
| `ATickRunner` / `ATickHandle` | `avz_tick_runner.h:L139-L242` | 帧级助手线程；提供 `Start`、`Pause`、`IsPaused`、`GoOn`、`Stop`，支持多助手互斥调度 |
| `aAliveZombieFilter` / `aAlivePlantFilter` / `aAlivePlaceItemFilter` | `libavz.h:L30-L34`、`avz_iterator.h:L226-L254` | 存活对象迭代器；支持 `AObjSelector(&T::Prop, ...)` 组合过滤（`avz_iterator.h:L313-L322`） |
| `aFieldInfo` | `avz_memory.h:L288-L300` | 场地元数据：`nRows`、`isNight`、`isRoof`、`hasGrave`、`hasPool` |
| `ASelectCards` / `ACard` | `avz_card.h:L87-L136` | 选卡与种卡；**`ACard(int seedIndex, ...)` 槽位为 1 起**，而 `AGetCardIndex`/`AGetSeedIndex` **返回 0 起** |
| `ARemovePlant` | `avz_memory.h:L267-L269`、`avz_memory.cpp:L376-L402` | 铲除植物；单参数 `type=-1` 默认优先级为 `{-1, 南瓜, 花盆, 荷叶, 咖啡豆}`——**无普通植物时会顺次铲掉护套或基底**；严格限定单类须显式传 `std::vector<int>{类型}`（裸 `{类型}` 会匹配 `int` 重载触发兜底） |
| `AIce3` / `ASetPlantActiveTime` | `avz_memory.h:L76-L87`、`avz_memory.cpp:L120-L129` | 精准微调生效时刻；头文件注释写 `2cs`，**源码实际允许误差 `<= 3cs`** |
| `AGetGraves` / `AIsZombieExist` | `avz_memory.h:L59,L63`、`avz_memory.cpp:L106-L118` | `AGetGraves()` 返回 **1 起** `AGrid{row+1, col+1}`；`AIsZombieExist(type, row)` 传入 1 起行号 |
| `AAsm::GetPlantRejectType` | `avz_asm.h:L55-L73` | 检查格子可种性，**行列参数为 0 起**；返回 `AAsm::NIL` 表示可种 |
| `AMaidCheats` | `avz_memory.h:L198-L241` | 女仆秘籍：`CallPartner` / `Dancing` / `Move` / `Stop` |
| `ANowWave` / `ASetWavelength` / `AAssumeWavelength` | `avz_time_queue.h:L73,L93-L109` | 获取当前 1 起波次，或设定/假定波长以允许早于 `-200cs` 的跨波相对时刻 |
| `AMainObject::MRef<int>(0x5D4)` | `avz_pvz_struct.h:L32-L35,L441-L443` | 读取未命名内存字段（如雾夜 `mFogBlownCountDown` 偏移 `0x5D4`） |

> [!WARNING]
> **下标基准三大易错点**：
> 1. **行列基准**：`ACard`、`ARemovePlant`、`aCobManager`、`AGetGraves()`、`AIsZombieExist()`、`AGetPlantPtr()` 均使用 **1 起**；`AAsm::GetPlantRejectType()` 与内存结构体成员 `AZombie::Row()`、`APlant::Row()`、`APlant::Col()`、`APlaceItem::Row()`/`Col()` 均为 **0 起**（`avz_pvz_struct.h:L580,L594,L729,L1048,L1053`；`avz_memory.cpp:L116`）。
> 2. **波次基准**：`ANowWave()` 与 `AGetMainObject()->Wave()` 为 **1 起**（`w1` 前为 `0`），而 `AZombie::AtWave()` 为 **0 起**（`avz_pvz_struct.h:L388,L784`）。
> 3. **卡槽基准**：`AGetCardIndex(type)` / `AGetSeedIndex(type)` 返回 **0 起**，传入 `ACard(seedIndex, ...)` 须加 `1`（`avz_card.h:L97,L114`；`avz_smart.cpp:L160`）。

### 1.3 AvZ1 至 AvZ2 迁移避坑对照表

阅读旧仓库脚本（如 AvZScript 社区参考脚本集（未声明开源许可，仅供机制对照） 内多数 `AvZ1` 写法）时，严禁将左列旧 API 混入 `AvZ2` 代码：

| `AvZ1` 旧式写法（禁用于 `AvZ2`） | `AvZ2` 规范替代 | 迁移注意事项 |
| :--- | :--- | :--- |
| `void Script()` | `void AScript()` 或 `ACoScript()` | `avz.h:L6-L11` |
| `OpenMultipleEffective(key, mode)` | `ASetReloadMode(AReloadMode::...)` | 绑定退出重入模式（`avz_script.h:L77`） |
| `SelectCards({...})` | `ASelectCards({...})` | 植物/僵尸枚举均带 `A` 前缀（`avz_types.h:L266-L580`） |
| `SetTime(t, w); pao_operator.pao(...)` | `AConnect(ATime(w, t), [] { aCobManager.Fire(...); });` | 参数顺序为 **`ATime(wave, time)`**，与旧 `SetTime(time, wave)` **相反**（`avz_types.h:L99`） |
| `pao_operator.resetPaoList` / `autoGetPaoList` | `aCobManager.SetList` / `AutoSetList` | `AutoGetList` 已弃用（`avz_cob_manager.h:L189`） |
| `pao_operator.recoverPao(...)` / `roofPao(...)` | `aCobManager.RecoverFire(...)` / `RoofFire(...)` | 屋顶自动恢复用 `RecoverRoofFire(...)` |
| `ice_filler.start` / `coffee` | `aIceFiller.Start` / `Coffee` | 首字母大写（`avz_smart.h:L132,L138-L139`） |
| `plant_fixer.start` | `aPlantFixer.Start` | 首字母大写（`avz_smart.h:L202`） |
| `runner.pause()` / `goOn()` | `runner.Pause()` / `GoOn()` | 首字母大写（`avz_tick_runner.h:L160-L163`） |
| `Card(...)` / `Shovel(...)` | `ACard(...)` / `ARemovePlant(...)` | 精准删单类植物须显式传 `std::vector<int>{类型}`；裸 `{类型}` 会匹配 `int` 重载追加兜底列表 |
| `InsertTimeOperation(t, w, fn)` | `AConnect(ATime(w, t), fn)` | 无独立 `InsertTimeOperation` 函数 |
| `GetMainObject()->zombieArray()` | `aAliveZombieFilter` 或 `AGetMainObject()->ZombieArray()` | 优先用存活过滤器避免漏判死亡/消失（`avz_iterator.h:L226`） |
| `z.state()` / `z.abscissa()` | `z.State()` / `z.Abscissa()` | `AZombie` 与 `APlant` 成员函数首字母大写 |
| `GetZombieTypeList()` / `GetRunningWave()` | `AGetZombieTypeList()` / `ANowWave()` | `avz_memory.h:L174`、`avz_time_queue.h:L73` |
| `Ice3(298)`（`AvZ1` 内置多延迟 `1cs`） | `AIce3(298)`（物理 `t_ice = t_pao + 106`） | `AvZ2` 无 `AvZ1` 的 `+1cs` 偏移（`03-orbit-and-rhythm-theory.md` §2.4） |

### 1.4 三层解耦脚本模板

多轮迭代场景下，将常规波节奏、特波处理与战场遍历混写极易诱发「上游缺炮 → 下游塞等炮协程 → 时序漂移引发次生漏炸」的补丁堆叠。生产与自迭代脚本统一采用以下三层解耦骨架：

1. **Layer 1 · 参数表与精简主循环**：集中声明波长、时刻、落点常量；常规波调度仅做固定时序连接，**零僵尸遍历、零等炮协程**，与 `.pvzt` 计划一一对应。
2. **Layer 2 · 特波与分支隔离区**：仅承载 `w1`、`w9`/`w19`、`w10`、`w20` 及出怪分流；显式声明波间炮表边界，不向主循环回灌状态。
3. **Layer 3 · 只读遍历谓词与单一状态机**：以统一结构体（`LaneThreat` + `QueryLaneThreat`）收口全部 `aAliveZombieFilter` 扫描，保证过滤口径（蹦极、矿工、伴舞出土态 `State() == 50`、高速兵种）单点维护；收尾与修补各自归口单一状态机，杜绝叠发。

```cpp
#include <algorithm>
#include <avz.h>
#include <vector>

// =========================================================================
// Layer 1 · 参数表与精简主循环（仅改此处即可微调时机/落点；零遍历、零等炮）
// =========================================================================
namespace {

struct MainLoopParams {
    int cobFly = 373;       // 非屋顶陆路炮飞行（cs）
    int waveLen = 1850;     // 常规波波长（cs）
    int pEffect = 1650;     // 激活炮生效时刻（L - 200）
    int dOffset = 225;      // 跨波空炸相对激活炮偏移（cs）
    int nextIceBean = 1582; // 下波早冰点豆时刻（生效于下波 +30cs）
    float pCol = 8.2f;      // 常规波激活列
    float dCol = 7.3625f;   // 跨波空炸列
};

constexpr MainLoopParams kParams{};
const std::vector<AGrid> kCobs = {{3, 1}, {4, 1}, {3, 3}, {4, 3}, {5, 2}, {5, 4}};
const std::vector<AGrid> kIceSlots = {{4, 6}, {4, 7}, {4, 5}, {6, 4}};

// =========================================================================
// Layer 3 · 只读遍历谓词（统一过滤口径，禁止在业务波次内重复写遍历循环）
// =========================================================================
struct LaneFilter {
    int minRow1 = 1;           // 1 起起始行（含）
    int maxRow1 = 6;           // 1 起结束行（含）
    bool ignoreBungee = true;
    bool ignoreDigger = true;
    bool ignoreRising = true;  // 跳过 State()==50 伴舞出土免疫态
};

struct LaneThreat {
    int count = 0;
    float minX = 9999.0f;
    float maxX = -9999.0f;
    bool hasFast = false;      // 橄榄/撑杆/冰车/跳跳等高速或越障兵种
    bool hasHeavyGiant = false;
};

LaneThreat QueryLaneThreat(const LaneFilter& f) {
    LaneThreat out;
    for (auto&& z : aAliveZombieFilter) {
        if (z.IsDead() || z.IsDisappeared()) continue;
        const int row1 = z.Row() + 1;
        if (row1 < f.minRow1 || row1 > f.maxRow1) continue;
        const int t = z.Type();
        if (f.ignoreBungee && t == ABUNGEE_ZOMBIE) continue;
        if (f.ignoreDigger && t == ADIGGER_ZOMBIE) continue;
        if (f.ignoreRising && z.State() == 50) continue;
        const float x = z.Abscissa();
        ++out.count;
        out.minX = std::min(out.minX, x);
        out.maxX = std::max(out.maxX, x);
        if (t == AFOOTBALL_ZOMBIE || t == APOLE_VAULTING_ZOMBIE ||
            t == AZOMBONI || t == APOGO_ZOMBIE) {
            out.hasFast = true;
        }
        if ((t == AGIGA_GARGANTUAR || t == AGARGANTUAR) && z.Hp() > 1800) {
            out.hasHeavyGiant = true;
        }
    }
    return out;
}

int CountReadyCobs() {
    int ready = 0;
    for (const auto& info : aCobManager.GetRecoverList()) {
        if (info.ptr != nullptr && info.recoverTime == 0) ++ready;
    }
    return ready;
}

// 精简主循环：固定时序连接，不调用 QueryLaneThreat，不引入等炮协程
void ScheduleMainLoop(bool hasGiants) {
    for (int w : {3, 4, 5, 6, 7, 8, 11, 12, 13, 14, 15, 16, 17, 18}) {
        AConnect(ATime(w, kParams.pEffect - kParams.cobFly), [w] {
            if (ANowWave() == w) aCobManager.Fire({{2, kParams.pCol}, {5, kParams.pCol}});
        });
        if (hasGiants) {
            AConnect(ATime(w, kParams.pEffect + kParams.dOffset - kParams.cobFly), [w] {
                if (ANowWave() == w) aCobManager.Fire(5, kParams.dCol);
            });
        }
        AConnect(ATime(w, kParams.nextIceBean), [w] {
            if (ANowWave() == w) aIceFiller.Coffee();
        });
    }
}

// =========================================================================
// Layer 2 · 特波与分支隔离区（w1 / w9-w19 / w10 / w20；显式守卫波间炮表边界）
// =========================================================================
void ScheduleSpecialWaves(bool hasGiants) {
    // w9/w19 边界契约：本波耗炮不得透支 w10/w20 起手就绪炮数；尾炸仅做单点条件补刀
    for (int w : {9, 19}) {
        AConnect(ATime(w, 3600), [w, hasGiants] {
            auto* mainObj = AGetMainObject();
            // w9/w19 等待清场时 RefreshCountdown() 停在 1，须以大波倒计时启动为准。
            if (ANowWave() != w || !mainObj || mainObj->HugeWaveCountdown() > 0) return;
            const auto lower = QueryLaneThreat({.minRow1 = 5, .maxRow1 = 6});
            if (lower.count > 0 && CountReadyCobs() >= 2) {
                const float col = std::clamp((lower.minX + 55.0f) / 80.0f, 5.0f, 8.6f);
                aCobManager.Fire(5, col);
            }
            (void)hasGiants;
        });
    }
}

} // namespace

void AScript() {
    const bool* zTypes = AGetZombieTypeList();
    const bool hasGiants = zTypes[AGARGANTUAR] || zTypes[AGIGA_GARGANTUAR];
    ASelectCards({
        AICE_SHROOM, AM_ICE_SHROOM, ACOFFEE_BEAN, ADOOM_SHROOM,
        ALILY_PAD, ACHERRY_BOMB, ASQUASH, APUFF_SHROOM, ASUN_SHROOM, APUMPKIN,
    });
    aCobManager.SetList(kCobs);
    aIceFiller.Start(kIceSlots);
    ScheduleMainLoop(hasGiants);
    ScheduleSpecialWaves(hasGiants);
}
```

## 2 人类技巧到 AvZ2 代码映射

### 2.1 纯炮双发与波次循环

- **人类意图与机制依据**：以 `N` 门炮按固定间隔轮转发射双发 `PP`（`P4`/`P5`/`P6`），直接用炮火激活刷新取代静态 `IO`（如 `PE经典十炮`、`PE经典十二炮`、`PE经典八炮`）。无经济夜场（`NE舞夜惊魂`）还可将双发拆为错时 `PPc`（见 §2.10）。
- **关键时间公式**：
  - 下达时刻 `t_OT = t_ET - fly_time`。非屋顶陆路炸实取 `373~376cs`（空行防迟常取 `376`），水路取 `378cs`，屋顶调用 `RoofFire` 由 `AvZ2` 自动修正至 **`387cs`**（`avz_cob_manager.cpp:L107,L286`）。
  - 循环守恒：`N × T >= M × 3475cs`（`P6`: `6 × 601 = 3606cs`；`P5-750`: `5 × 750 = 3750cs`；`P4`: `4 × 869 = 3476cs`；`P5u`: `3×601 + 2×836 = 3475cs` 零余量）。
- **原创 `AvZ2` 模板**（`avz_connector.h:L82`、`avz_cob_manager.h:L145-L146`）：

```cpp
// P6 纯炮循环示例（PE 经典十二炮主循环 w1..w8, w11..w18）
for (int w : {1, 2, 3, 4, 5, 6, 7, 8, 11, 12, 13, 14, 15, 16, 17, 18}) {
    AConnect(ATime(w, 341 - 376), [] {
        aCobManager.Fire({{2, 8.8f}, {5, 8.8f}});
    });
}
```

- **常见写错坑**：把 `ATime(w, t)` 写成 `ATime(t, w)`；在 `P5u`/`P4` 等零/极限余量节奏中误用 `AutoSetList()` 打乱炮序；在屋顶仍用 `Fire` 硬减 `373` 而未改用 `RoofFire`。

### 2.2 冰波变奏、存冰唤醒与 AIce3

- **人类意图与机制依据**：白昼借助预存休眠寒冰菇实现双冰变奏（如 `ch4`: `1738|1738`、`ch5`: `601|1437|1437`），或用 `ICE3` 取消小鬼生成；夜间无须唤醒豆，直接放冰 `100cs` 生效（见 §2.11 与 §2.12）。
- **关键时间公式**：
  - 白昼点冰：`t_OT = t_ET - 298`（偶因咖啡豆与冰菇编号先后取 `-299`）。
  - 夜间直冰：蓝冰 `t_OT = t_ET - 100`；模仿白冰另计约 `319~320cs` 变身耗时。
  - `ICE3`：原速炮生效后 **`+106cs`**、减速后 **`+211cs`**（灰烬接 `ICE3` 延迟 `-1cs`）。
- **原创 `AvZ2` 模板**（`avz_smart.h:L132,L138-L139`、`avz_memory.h:L85`）：

```cpp
// 白昼 ch4/D4 冰波变奏模板（PE 场景，需带 ACOFFEE_BEAN 与 AICE_SHROOM）
aIceFiller.Start({{1, 4}, {6, 4}, {1, 5}, {6, 5}});
for (int w : {3, 4, 5, 6, 7, 8}) {
    AConnect(ATime(w, -200), [] { aIceFiller.Coffee(); });
    AConnect(ATime(w, 1738 - 200 - 373), [] {
        aCobManager.Fire({{2, 8.7625f}, {5, 8.7625f}});
    });
}

// 白昼 ICE3 严格 1cs 窗口模板（炮于 318cs 生效，原速冰于 318+106=424cs 生效）
AConnect(ATime(1, 318 - 373), [] { aCobManager.Fire(2, 9.0f); });
AConnect(ATime(1, 318 + 106 - 298), [] {
    aIceFiller.Coffee();
    AIce3(298);
});
```

- **无常驻槽位临时冰法**（`PE神之六炮·改`、`PE全金属四炮`）：当水路全被炮占满时，在空位（如 `1-5` 或悬空菇空隙）按「原版现种现唤 / 模仿者提前 `320cs` 预种」交替点冰，节省宝贵炮格。
- **常见写错坑**：在夜间场地（`NE`/`FE`/`ME`）误调 `aIceFiller.Start()`（框架会直接报错返回，`avz_smart.cpp:L134-L137`）；忘记 `AIce3(298)` 须与点豆同帧下达；沿用 `AvZ1` 的 `+105` 参数导致 `ICE3` 早 `1cs` 失效。

### 2.3 垫材投放与精准铲除

- **人类意图与机制依据**：
  - **按需 4 路垫舞王**（`PE经典八炮`、`PE神之六炮·改`）：非旗帜波 `191cs`（上限 `195cs`）、旗帜波 `230cs`（上限 `243cs`），仅在该行存在舞王时于 `9` 列放置低费垫材，`79cs` 后铲除。
  - **守 `7` 列闪垫**（`PE最后之作`）：前沿达 `7` 列时，在 `8` 列同步拍下四张低费卡，仅保留 `10cs` 即铲除。
  - **避撑杆自动铲**（`PE全金属四炮`、`RE椭盘十四炮`）：监测垫材格前撑杆僵尸，遇持杆状态 **`State() == 11`** 时立刻铲除垫材，防止撑杆借垫起跳越过防线。
- **原创 `AvZ2` 模板**（`avz_card.h:L124`、`avz_memory.h:L267-L269`）：

```cpp
// 按需 4 路垫舞王（仅在该行存在舞王时才耗卡，保留 79cs 后精准铲除）
void ScheduleDancingFodder(int wave, int plantTime, const std::vector<int>& landRows) {
    static constexpr APlantType kCards[] = {
        APUFF_SHROOM, AM_PUFF_SHROOM, ASUN_SHROOM, ASCAREDY_SHROOM,
    };
    AConnect(ATime(wave, plantTime), [landRows] {
        std::size_t idx = 0;
        for (int r : landRows) {
            if (!AIsZombieExist(ADANCING_ZOMBIE, r)) continue;
            while (idx < 4 && !AIsSeedUsable(kCards[idx])) ++idx;
            if (idx >= 4) break;
            if (AAsm::GetPlantRejectType(kCards[idx], r - 1, 8) == AAsm::NIL) {
                ACard(kCards[idx++], r, 9);
            }
        }
    });
    AConnect(ATime(wave, plantTime + 79), [landRows] {
        for (int r : landRows) {
            ARemovePlant(r, 9, {APUFF_SHROOM, ASUN_SHROOM, ASCAREDY_SHROOM});
        }
    });
}
```

- **常见写错坑**：屋顶/水路直接种陆生垫材而漏垫 `AFLOWER_POT` / `ALILY_PAD`；使用单参数 `ARemovePlant(r, c)` 盲铲垫材位——若垫材已被压扁，该函数会按默认优先级顺次铲掉花盆/荷叶/南瓜（`avz_memory.cpp:L393-L398`），精准删单类须显式传 `std::vector<int>{类型}`（裸 `{类型}` 会绑定 `int` 重载），多类 `{T1, T2, ...}` 可直接绑定 `std::vector<int>`；注意模仿小喷菇种下后 `Type()` 与原版相同（`APUFF_SHROOM`，`avz_pvz_struct.h:L586-L588`）。

### 2.4 空炸拦截与精确偏移

- **人类意图与机制依据**：激活炮 `P` 触发巨人投掷小鬼后，用延迟炮 `D` 精准空炸刚生成的小鬼，或以尾炸 `dd` 清理后场露白炮位（`PE24`、`PEC28`、`PE最后之作`、`PE半场12`）。
- **已核验双态参数**（来自 `04-pe-remaining.md` §5, §6, §9）：
  - **原速态 `PPDD`**（无减速 / `w1` / `w10`）：`D` 延迟 **`+107` 至 `+128cs`**（典型 `PEC28`: `(+110, 7.7)`；`PE最后之作`: `(+107, 7.625)`）。
  - **减速态 `I-PPDD`**：投掷耗时拉长，`D` 延迟推至 **`+215` 至 `+225cs`**，落点左收（典型 `PEC28`: `(+225, 7.3625)`；`PE半场12`: `(+220, 8.2)`）。
  - **尾炸 `dd` 清后场**：减速态 `P + 349cs` 轰击 `(1/5, 2.425)`，覆盖 `1–3` 列小鬼与矿工。
- **原创 `AvZ2` 模板**（`avz_cob_manager.h:L145-L146`）：

```cpp
// 双态空炸拦截 PPDD 模板（chilled=false 用原速参数，true 用减速参数）
void ScheduleDualStatePPDD(int wave, int tAct, bool chilled, float pCol) {
    const int dDelay = chilled ? 225 : 110;
    const float dCol = chilled ? 7.3625f : 7.7f;
    AConnect(ATime(wave, tAct - 373), [pCol] {
        aCobManager.Fire({{2, pCol}, {5, pCol}});
    });
    AConnect(ATime(wave, tAct + dDelay - 373), [dCol] {
        // 后院 1/5 路覆盖 1-2 与 5-6 路小鬼，避开本波红眼
        aCobManager.Fire({{1, dCol}, {5, dCol}});
    });
}
```

- **常见写错坑**：后院 `D` 炮误打 `2` 路导致漏接 `1` 路小鬼或触发红眼二投；`dDelay` 早于 `+107cs` 导致小鬼无敌落炮；减速波沿用原速 `+110cs` 导致空炸扑空。

### 2.5 热过渡、ICE2 同步与无冰瓜 `207cs` 分支

- **人类意图与机制依据**：
  - **无冰瓜 `207cs` 分支**（`PE无冰瓜二十炮`）：全场无冰瓜时，非冰波僵尸恒为原速（`100%`），巨人砸击周期由减速 `413cs` 压缩至 **`207cs`**（无法照搬减速阵的 `P6u` 节奏）。典型对策为 `P6-2I: PPDD|PPDD|PPI×2`（`601×6 = 3606cs`），在 `PPI` 波以 **`295` 炮 + `295` 冰同步生效**压制撑杆与起手巨人。
  - **`IPP-PP` 热过渡精准灭车**（`PE双冰十六炮·改`、`DE前置八炮`）：冰波同步炮须精准压制不受减速的冰车。`PE双冰十六炮·改` 实测 **`(2/5, 8.2625)`** 为热过渡全歼冰车的最左准心列；`DE前置八炮` 可将早炮延后 `50cs` 并左收至 `8.5~8.7` 列错开点冰帧。
- **原创 `AvZ2` 模板**：

```cpp
// 无冰瓜 207cs 分支：P6-2I 同步 PPI（w3/w6/w9/w12/w15/w18）与常规 PPDD
AConnect(ATime(3, 295 - 376), [] { aCobManager.Fire({{2, 8.8f}, {5, 8.8f}}); });
AConnect(ATime(3, 295 - 298), [] { aIceFiller.Coffee(); }); // ICE1/ICE2 同步生效

// IPP-PP 热过渡波灭车（PE 双冰十六炮·改，首炮瞄 8.2625 列）
AConnect(ATime(2, -200), [] {
    aIceFiller.Coffee();
    aCobManager.Fire({{2, 8.2625f}, {5, 8.2625f}});
});
AConnect(ATime(2, 1151 - 200 - 373), [] {
    aCobManager.Fire({{2, 8.8f}, {5, 8.8f}});
});
```

- **常见写错坑**：把 `PE无冰瓜二十炮` 的节奏混同于 `PE新二十炮` 导致原速巨人/舞王崩盘；热过渡炸伤过多岸路巨人或冰车引发提前刷新；`ICE2` 晚于激活炮 `+105cs`（原速）或 `+210cs`（减速）导致小鬼已生成。

### 2.6 核代奏与弹坑四格轮换

- **人类意图与机制依据**：当炮 CD 不足或作为节拍替补时，以毁灭菇 `N` 替代一对炮 `PP`。同一格产生弹坑后 **`18000cs`** 不可复种，水路常按 **`(3,9)→(4,9)→(3,8)→(4,8)`**（或 `3-9→3-8→4-9→4-8`）四格轮转；核卡单卡 CD `5000cs`，双核轮换另计模仿变身约 `320cs`。
- **原创 `AvZ2` 模板**（`avz_card.h:L129`、`avz_asm.h:L73`）：

```cpp
// 水路核四格轮转避坑（夜间 NE/FE 免咖啡豆，引信 100cs）
void PlantNightWaterDoom(int wave, int effectTime) {
    static const std::vector<AGrid> kSlots = {{3, 9}, {4, 9}, {3, 8}, {4, 8}};
    AConnect(ATime(wave, effectTime - 100), [] {
        for (const auto& g : kSlots) {
            // AAsm::GetPlantRejectType 使用 0 起行列；空水格无睡莲时须改查 ALILY_PAD（见 §2.15）
            const bool hasPad = (AGetPlantPtr(g.row, g.col, ALILY_PAD) != nullptr);
            const int probeType = hasPad ? ADOOM_SHROOM : ALILY_PAD;
            if (AAsm::GetPlantRejectType(probeType, g.row - 1, g.col - 1) == AAsm::NIL) {
                if (hasPad) {
                    ACard(ADOOM_SHROOM, g.row, g.col);
                } else {
                    ACard({ALILY_PAD, ADOOM_SHROOM}, g.row, g.col);
                }
                return;
            }
        }
    });
}
```

- **常见写错坑**：`GetPlantRejectType` 误传 1 起坐标导致错位判坑；空水格无睡莲时直接查询 `ADOOM_SHROOM` 恒返回拒绝（见 §2.15）；白昼水路核漏放 `ACOFFEE_BEAN`；将原版与模仿毁灭菇提前量对调（`FE弦十四炮` 脚本 `w4/w13` 与 `w8/w17` 曾出现 `-100` 与 `-419` 疑似互换隐患，见 §2.13）。

### 2.7 蹦极冰杀、临时伞与辣椒烧偷

- **人类意图与机制依据**：
  - **常规冰杀**：蹦极下落 `375~394cs`（`376cs` 起可受冰），滞留 `300cs`，抓取 `63cs`（减速 `125cs`）；无伞阵须在 `w10` 晚冰（如 `NE10` `500cs`、`PE18` `300cs`）并防范冰瓜提前减速引发二次冰冻。
  - **临时伞护裸功能格**（`PE神之六炮·改`、`PE全金属四炮`、`PE最后之作`）：无常驻伞位时，利用 `751cs` 选卡 CD 在 `w10`/`w20` 于 **`300 - 751`** 与 **`300`** 分批种伞、`450` 铲除；若存在选位空间，可将保护伞由 `2-3/5-3` 外扩至 `1-2/6-2`，使 `3×3` 伞域覆盖 `1..3` 列并顺带护住存冰格（`PE双冰十六炮·改`）。
  - **辣椒烧水路存冰蹦极**（`PE半场十二炮`）：半场阵无伞护 `4` 路存冰时，在 `w10`/`w20` 于 **`395 - 100 = 295cs`**（或 `400cs`）向 `4-9`（带空位回退表）放辣椒瞬杀整行蹦极。
- **原创 `AvZ2` 模板**（`avz_card.h:L132`、`avz_memory.h:L174`）：

```cpp
// 旗帜波临时双伞（错开 751cs 卡片 CD）与辣椒烧水路蹦极示例
void ScheduleTempUmbrellas(int wave, AGrid first, AGrid second) {
    if (!AGetZombieTypeList()[ABUNGEE_ZOMBIE]) return;
    AConnect(ATime(wave, 300 - 751), [first] { ACard(AUMBRELLA_LEAF, first.row, first.col); });
    AConnect(ATime(wave, 300), [second] { ACard(AUMBRELLA_LEAF, second.row, second.col); });
    AConnect(ATime(wave, 450), [first, second] {
        ARemovePlant(first.row, first.col, std::vector<int>{AUMBRELLA_LEAF});
        ARemovePlant(second.row, second.col, std::vector<int>{AUMBRELLA_LEAF});
    });
}

void SchedulePoolJalapenoAntiBungee(int wave) {
    if (!AGetZombieTypeList()[ABUNGEE_ZOMBIE]) return;
    static const std::vector<AGrid> kFallback = {{4, 9}, {4, 8}, {4, 7}};
    AConnect(ATime(wave, 395 - 100), [] {
        for (const auto& g : kFallback) {
            // 空水格无睡莲时须改查 ALILY_PAD（见 §2.15）
            const bool hasPad = (AGetPlantPtr(g.row, g.col, ALILY_PAD) != nullptr);
            const int probeType = hasPad ? AJALAPENO : ALILY_PAD;
            if (AAsm::GetPlantRejectType(probeType, g.row - 1, g.col - 1) == AAsm::NIL) {
                if (hasPad) {
                    ACard(AJALAPENO, g.row, g.col);
                } else {
                    ACard({ALILY_PAD, AJALAPENO}, g.row, g.col);
                }
                return;
            }
        }
    });
}
```

- **常见写错坑**：未检查 `AGetZombieTypeList()[ABUNGEE_ZOMBIE]` 无条件耗冰/耗伞；忽视两把临时伞之间的 `751cs` 选卡 CD 导致第二把种不下。

### 2.8 动态响应、双层修补与动态追踪

常见运行期守卫在 `AvZ2` 中通过 `AConnect(谓词, 操作)`、`aPlantFixer`、`aItemCollector` 实现：

- **双层 `APlantFixer`**（`PE半场十二炮`）：对无伞保护的水路功能格，同时开启两个独立实例分别修补 `ALILY_PAD` 与 `APUMPKIN`，防止珊瑚/矿工咬掉睡莲导致沉冰失败。
- **动态追踪收尾炮**（`PE半场十二炮`）：空行/无防线行按 `z.Abscissa() / 80.0f` 实时换算列坐标点杀残余伴舞或红眼，替代固定盲炸。
- **`TallNutKeeper` 守 `7` 列协程**（`PE最后之作`）：开场错峰 `3001cs` 种修 `3-8`/`4-8` 高坚果（避免抢存冰 CD），`w10 -200cs` 临时补 `3-9` 伞，`w11 0cs` 铲除。
- **气球防空**：按 `GameClock() % 20 == 0` 节流检测 `x <= 160`（或 `240`）存活气球并吹三叶草。

```cpp
// 双层修补器（单 APlantFixer 仅修一种植物，必须分实例声明）
APlantFixer padFixer;
APlantFixer pumpkinFixer;
padFixer.Start(ALILY_PAD, {{4, 5}, {4, 6}, {4, 7}, {4, 8}}, 150);
pumpkinFixer.Start(APUMPKIN, {{4, 5}, {4, 6}, {4, 7}, {4, 8}}, 1200);

// 气球防空（20cs 节流，避免每帧重复下达 ACard）
AConnect([] {
    if (AGetMainObject()->GameClock() % 20 != 0 || !AIsSeedUsable(ABLOVER))
        return false;
    for (auto& z : aAliveZombieFilter) {
        if (z.Type() == ABALLOON_ZOMBIE && z.Abscissa() < 240.0f)
            return true;
    }
    return false;
}, [] {
    ACard(ABLOVER, 1, 9);
});

// 按横坐标动态追踪收尾炮（适合无防线空行残怪）
void FireTrackingCleanup(int row1Based, AZombieType targetType) {
    for (auto& z : aAliveZombieFilter) {
        if (z.Row() == row1Based - 1 && z.Type() == targetType) {
            float dropCol = std::clamp(z.Abscissa() / 80.0f, 1.0f, 9.0f);
            aCobManager.RecoverFire(row1Based, dropCol);
            return;
        }
    }
}
```

### 2.9 特殊波次与关底收尾模板

以下 4 类模板覆盖 `w1 / w9 / w10 / w19 / w20`。其中 `w9`、`w19` 的收尾判断参见 [AvZ2 的大波倒计时分支](https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/src/avz_time_queue.cpp#L10-L19)。

```cpp
// A. w9 / w19 协程条件收尾（每 601cs 检查一次，最多补 3 轮，避免空炸与连发）
for (int w : {9, 19}) {
    AConnect(ATime(w, 341 - 373 + 601), [w]() -> ACoroutine {
        for (int i = 0; i < 3; ++i) {
            bool hasFront = false;
            for (auto& z : aAliveZombieFilter) {
                if (z.Abscissa() > 480.0f) { hasFront = true; break; }
            }
            // w9/w19 清场前 RefreshCountdown() 会停在 1，按普通倒计时退出会漏掉补炮。
            if (ANowWave() != w || AGetMainObject()->HugeWaveCountdown() > 0 || !hasFront)
                co_return;
            aCobManager.Fire({{2, 8.8f}, {5, 8.8f}});
            co_await 601;
        }
    });
}

// B. w10 智能樱桃消延迟（含 ANowWave() == 10 守卫；兼容 5 行陆地与 6 行泳池）
AConnect(ATime(10, 401), [] {
    if (ANowWave() != 10 || !AIsSeedUsable(ACHERRY_BOMB))
        return;
    int upHp = 0, downHp = 0;
    const int upMaxRow0 = (aFieldInfo.nRows == 5) ? 1 : 2; // 5 行取 1..2 路，6 行取 1..3 路
    for (auto& z : aAliveZombieFilter) {
        if (z.AtWave() > 9) continue; // AtWave() 为 0 起，w10 对应 9
        int effHp = z.Hp() + z.OneHp() + z.TwoHp() / 5;
        if (z.Row() <= upMaxRow0) upHp += effHp;
        else if (aFieldInfo.nRows != 5 || z.Row() >= 3) downHp += effHp;
    }
    const int targetRow = (upHp > downHp) ? 2 : (aFieldInfo.nRows == 5 ? 4 : 5);
    ACard(ACHERRY_BOMB, targetRow, 9);
});

// C. w20 炮消珊瑚 vs 冰消珊瑚二选一
// 方案 C1：炮消珊瑚（PE/FE 通用，-150cs 落 (4, 7.5875)）
AConnect(ATime(20, 223 - 373), [] { aCobManager.Fire(4, 7.5875f); });
// 方案 C2：白昼冰消珊瑚（PE10 实测验证：100-298 = -198cs 种冰，解冻后 600cs 命中）
// AConnect(ATime(20, 100 - 298), [] { ACard({ALILY_PAD, AICE_SHROOM, ACOFFEE_BEAN}, 3, 8); });
// AConnect(ATime(20, 600 - 373), [] { aCobManager.Fire({{2, 8.25f}, {5, 8.25f}}); });
```

> [!WARNING]
> **两大收尾陷阱**：
> 1. **`AConnect` 轮询 vs 协程**：`AConnect` 接普通返回 `bool` 的回调时，返回 `true` 会在下一厘秒立刻重试；补炮收尾必须使用 `ACoroutine` + `co_await 间隔;` 节流（`avz_coroutine.h:L52`）。
> 2. **动态留尾数组越界**：实现按行统计僵尸/巨人数量的 `EndingTheRound()` 时，容器长度必须取 `aFieldInfo.nRows`（`5` 或 `6`）；`FE24.cpp` 曾硬编码长度 `5` 访问 `[5]` 引发越界风险（见 §2.13）。

### 2.10 五行陆地与夜间墓碑模式

本节汇总 `05-de-ne-land.md` 提炼的 `DE`/`NE` 全部 `8` 项核心模式：

1. **零余量 `ch5` / `ch5u` 双冰变奏**（`PAT-DE-01`、`PAT-DE-02`）：`DE双冰六炮`（`PP|I-PP|I-PP`）与 `DE前置八炮`（`PP|I-PP|IPP-PP`）均采用 **`601 | 1437 | 1437 = 3475cs`**，理论炮余量 **`0cs`**；开局须预存 `2` 株休眠冰并启动 `aIceFiller` 规避单卡 `5000cs` 冷却缺口。
2. **跨 `w10`/`w11` 单冰复用**（`PAT-DE-03`）：`DE前置八炮` 在 `w10` 于 `601 + 10 - 298 = 313cs`（`611cs` 生效）唤醒一株冰，同时覆盖 `w10` 蹦极停留期与 `w11` 开场减速；若存冰格无保护伞，须避开过晚冰导致二冰单位不足被偷。
3. **五行智能半场樱桃守卫**（`PAT-LAND-01`）：`DE前置八炮` 上游脚本曾漏写 `GetRunningWave() == 10` 判断导致提前刷新仍误炸樱桃。在 `AvZ2` 中务必显式守卫 **`ANowWave() == 10`**（见 §2.9 模板 B）。
4. **五行 `7..9` 列动态垫巨人**（`PAT-LAND-02`）：检测巨人横坐标进入目标列砸击窗口 `[40 + (col - 1) × 80 - 5, 40 + (col - 1) × 80 + 31]` 且格空时瞬植免费/廉价卡；`w10`/`w20` 切换前须主动清理残留垫材并暂停触发器。
5. **白花盆压碑与定向吞碑**（`PAT-NE-01`）：`NE压碑五炮` 将炮尾置于模仿花盆、炮头压覆 `6..7` 列旧碑；`w20` 使用 `AGetGraves()` **仅筛选 `col >= 8 && col <= 9` 的新增墓碑**，保留 `6..7` 列既有压碑结构。
6. **`12` 碑上限与 `w20 200cs` 消碑炮**（`PAT-NE-02`）：`NE` 墓碑达 `12` 座上限后 `w20` 不再生成新墓碑，**但 `200cs` 仍会从既有墓碑钻出僵尸**。常规 `(2,9)+(4,9)` 爆破左界 `598px` 会漏杀 `7` 列墓碑怪（右端 `573px`），须在 **`350 - 373 = -23cs`** 追加 **`(2,8)+(5,8)`** 覆盖 `7..9` 列。
7. **错时 `PPc` 与零阳光免费垫材**（`PAT-NE-03`）：`NE舞夜惊魂` 将双发拆为错开 `67cs` 的 `-81` `(2,9)` 与 `-14` `(4,9)`，并在 **`195cs`** 于唯一空位 `(4,9)` 交替种原版/模仿小喷菇、**`495cs`** 铲除，实现无经济全轮零阳光净消耗。
8. **互质五炮轮转与收尾蓄核 CD**：`NE压碑五炮`（`5` 炮撑 `7` 发，`5339cs`）最小炮复用余量仅 `+33cs`，且 `w18 N → w20 N` 名义跨度 `1202cs < 5000cs`，必须依靠 `w19` 控时拖延（逼近 `4500cs`）换取 `w20` 核 CD。

```cpp
// NE w20 定向吞碑（仅吞 8..9 列新碑，保留 6..7 列压碑结构）
AConnect(ATime(20, 3000), [] {
    if (!AIsSeedUsable(AGRAVE_BUSTER)) return;
    for (const auto& g : AGetGraves()) {
        if (g.col >= 8 && g.col <= 9 &&
            AAsm::GetPlantRejectType(AGRAVE_BUSTER, g.row - 1, g.col - 1) == AAsm::NIL) {
            ACard(AGRAVE_BUSTER, g.row, g.col);
            return;
        }
    }
});

// NE 满 12 碑防 w20 200cs 旧碑出怪（(2,8)+(5,8) 覆盖 7..9 列）
AConnect(ATime(20, 350 - 373), [] {
    aCobManager.Fire({{2, 8.0f}, {5, 8.0f}});
});
```

### 2.11 浓雾夜池除雾与免豆冰控

本节汇总 `06-fe-re-me-special.md` 提炼的 `FE` 全部 `3` 项核心模式：

1. **自动除雾 `CleanFog` 与槽位互斥**（`PAT-FE-01`）：经 `AGetMainObject()->MRef<int>(0x5D4)` 读取 `mFogBlownCountDown`（倒计时 `4000->2000` 全散、`1999->0` 回卷），在 **`countdown - 100 < 1556`** 且三叶草就绪时种植。若 `(3,9)` 与冰槽复用（如 `FE24`），在种植核冰前调用 `fogCleaner.Pause()`，冰引爆后立即调用 `fogCleaner.GoOn()`。
2. **夜池免咖啡豆临时冰槽**（`PAT-FE-02`）：`FE` 场地严禁使用 `aIceFiller.Start()`；可在空水格（如 `3-7`）开局种睡莲作临时冰槽，蓝冰提前 **`-99cs`** 直放、白冰按 **`-(319 + 100)`**（或 `420cs`）预植，省去咖啡豆卡槽与唤醒等待。
3. **核护与 `w20` 樱桃代 `D`**（`PAT-FE-03`）：`FE弦十四炮` 在 `NDD` 波前先以樱桃/辣椒清理前场小丑与残怪护核；`FE24` 在 `w20` 炮吃紧时用樱桃炸 `(1,9)` 替代上半场空炸炮 `D`。

```cpp
ATickRunner fogCleaner;

void StartCleanFog(int row, int col) {
    fogCleaner.Start([row, col] {
        if (!AIsSeedUsable(ABLOVER)) return;
        const int fogCd = AGetMainObject()->MRef<int>(0x5D4);
        if (fogCd - 100 < 1556 &&
            AAsm::GetPlantRejectType(ABLOVER, row - 1, col - 1) == AAsm::NIL) {
            ACard(ABLOVER, row, col);
        }
    });
}

// 复用 (3,9) 临时冰槽时与除雾互斥：核冰波前 Pause，生效后 GoOn
AConnect(ATime(5, 0), [] { fogCleaner.Pause(); });
AConnect(ATime(5, 295 + 105 - 420), [] {
    ACard(AM_ICE_SHROOM, 3, 9);
});
AConnect(ATime(6, 360), [] { fogCleaner.GoOn(); });
```

### 2.12 屋顶斜坡与月夜抢冰机制

本节汇总 `06-fe-re-me-special.md` 提炼的 `RE`/`ME` 全部 `3` 项核心模式：

1. **`RoofFire` 与尾槽白冰优先**（`PAT-RE-01`）：屋顶 `1..5` 列为斜坡区（全飞行区间 `359~392cs`），一律调用 **`aCobManager.RoofFire` / `RecoverRoofFire`**（框架统一修正至 **`387cs`**）；如需拆分为 `slope`/`flat` 双队列，目的在于均衡炮序而非飞行时间补偿（`GetRoofFlyTime(cobCol, dropCol)` 已内置高度差修正，`avz_cob_manager.h:L266`）。白昼屋顶 `aIceFiller` 建议配置 **`SetIceSeedList({AM_ICE_SHROOM, AICE_SHROOM})`**，让尾槽优先消耗模仿冰避免选卡冲突。
2. **花盆垫材 `Bc` 与避撑杆自动铲**（`PAT-RE-02`）：`RE椭盘十四炮` 常规 `ch4` 定时于 `(2,8)` 放置花盆拖延梯子/巨人并在 `100~250cs` 后铲除；动态 `ATickRunner` 检测到 `APOLE_VAULTING_ZOMBIE` 处于 **`State() == 11`** 时立刻以 `ARemovePlant(r, c, std::vector<int>{AFLOWER_POT})` 铲除花盆防起跳。
3. **月夜抢 `98cs` 冰与灰烬保核**（`PAT-ME-01`）：屋顶巨人最早在 **`98cs`** 入场，`ME` 夜间免咖啡豆可于 **`98 - 1 - 100 = -3cs`** 直接种冰冻住全波原速巨人；`N` 波前 `129 - 100 = 29cs` 用樱/辣仅清残余巨人保护核菇且尽量不伤本波防提前刷新；`w10` 可延至 `672cs` 兼顾冻蹦极与 `w11`。`w20` 空降三人组可在 **`450 + 399 - 387 = 462cs`** 配合 `RoofFire` 或提前冰杀化解。

```cpp
// 屋顶双队/单队统一调用 RoofFire（自动修正至 387cs）与尾槽白冰优先
aIceFiller.Start({{4, 6}, {2, 3}, {1, 1}, {1, 6}});
aIceFiller.SetIceSeedList({AM_ICE_SHROOM, AICE_SHROOM});
AConnect(ATime(2, 410 - 387), [] {
    aCobManager.RoofFire({{2, 9.0f}, {4, 9.0f}});
});

// 避撑杆自动铲花盆（严格限定仅铲花盆，防止误伤同格护套）
ATickRunner potAntiVault;
potAntiVault.Start([] {
    for (auto& z : aAliveZombieFilter) {
        if (z.Type() != APOLE_VAULTING_ZOMBIE || z.State() != 11) continue;
        const int r = z.Row() + 1;
        const int c = int(z.Abscissa() / 80.0f) + 1;
        if (c >= 6 && c <= 8) {
            ARemovePlant(r, c, std::vector<int>{AFLOWER_POT});
        }
    }
});
```

### 2.13 队列跳炮相位对齐与上游脚本核验

- **队列跳炮相位对齐**（`aCobManager.Skip(n)`）：当炮数无法被单波发炮数整除，或 `w9`/`w19` 补发奇数/非整轮炮后，调用 `Skip(n)` 复归基准炮序。典型实测：`PE半场十二炮`（`w9` `Skip(2)`）、`PE最后之作`（`w9` `Skip(4)`、`w19` `Skip(3)`）、`RE椭盘十四炮`（`w9` `Skip(7)`）。注意 `Skip` 仅在 `TIME`/`SPACE` 模式下生效，`PRIORITY` 模式下会报错（`avz_cob_manager.h:L108-L111`）。
- **炮表与阵型码一致性断言**：解析外部脚本前必须校验 **`script_cobs == lineup.cobs`**，同时核查伞位、冰槽位与功能格差异。下表汇总经典阵型剖析已实测捕获的上游脚本陷阱：

| 阵型 / 脚本 | 已捕获缺陷或错配类型 | 自动化复刻规避措施 |
| :--- | :--- | :--- |
| `PE神之六炮·改` | 陆炮 `2-5/5-5` 迁入水路 `3-5/4-5`，与官方码炮位错位 | 强制校对 `SetList` 与目标阵型码炮尾集合相等 |
| `PE双冰十六炮·改` | 保护伞移至 `1-2/6-2`；`L217` `w20` 误写 `SetTime(0, 10)`；偶波 `w11/13` 多延迟 `6cs` | 区分官方码与 `·改` 变体；重核 `w20` 铲垫波次 |
| `PE全金属四炮` | 前置声明缺分号；误将 `BlockGargantuar2` 推入 `block_giga` | 编译门禁拦截；显式管理独立 `ATickRunner` 句柄 |
| `DE前置八炮`（`qrmd`） | `w10` 智能樱桃漏写 `GetRunningWave() == 10` 守卫 | 强制要求 `ANowWave() == 10` 判断（见 §2.9 模板 B） |
| `FE弦十四炮` | `w4/w13`（白核）用 `-100`，`w8/w17`（原核）用 `-419`，疑似互换 | 核验模仿者额外约 `320cs` 变身耗时 |
| `FE二十四炮` | `3-9`/`4-9` 双子被改造为除雾/冰槽；`EndingTheRound` 数组长 `5` 越界访问 `[5]` | 容器长度统一取 `aFieldInfo.nRows` |
| `MEHeJuBian6.cpp` | 错放入 `ME神之六炮/` 目录，实为 `ME核聚变六炮` 重复副本 | 以 SHA-256 与炮位集合双重核验脚本归属 |

### 2.14 PE10 实战验证工程配方

以下配方来自真机连续 3 轮验证通过的 `scripts/pe10_classic_pure.cpp`（纯策略脚本，基于官方 `PE经典十炮` 阵型码，`P5-750`）：

1. **条件海豚高坚果与 `(4,8)` 睡莲 CD 桥接**：仅在 `AGetZombieTypeList()[ADOLPHIN_RIDER_ZOMBIE]` 为真时部署 `(3,7)`/`(4,7)` 高坚果。因高坚果冷却 `3000cs`，期间在 `(4,8)` 持续补种睡莲临时挡 `4` 路海豚；双高坚果就位后铲除 `(4,8)` 临时睡莲并移交 `APlantFixer(..., 2000)`。**`w20` 收尾仅停止助手线程，禁止主动铲除已付费高坚果与睡莲**，节省阳光供跨轮复用。
2. **后场安全时禁用南瓜修补器**：`PE经典十炮` 后场具备完整忧郁菇加梯套，脚本仅声明 `tallNutFixer` 维护临时高坚果，**不挂载南瓜 `APlantFixer`**，避免无谓消耗卡片 CD 与阳光。
3. **收尾过滤矿工与红眼伤害守恒**：`EndingCleanup` 在 `w9`/`w19`（最多 `3` 对）与 `w20`（最多 `4` 对）按需补炮前，必须过滤后场忧郁菇可自清的 **`ADIGGER_ZOMBIE`** 与 `ABUNGEE_ZOMBIE`；查询就绪炮数改用非阻塞的 **`aCobManager.GetRecoverList()`**（避免 `GetUsablePtr()` 触发日志报错）。伤害守恒口径：**`4 × 1800 = 7200 >= 6000 HP`**，单门未伤满血红眼至多消耗 `2` 对炮即可稳收，无需无上限连发。
4. **巨人逼近窗口条件垫材**：仅当有巨人出怪时启动 `giantFodderHelper`（每 `10cs` 节流），且仅在白/红眼横坐标进入 **`mX ∈ [480, 620]`** 窗口时于 `7` 列（砸击线 `mX <= 600`）按序放免费/低费卡（`APUFF_SHROOM` / `AM_PUFF_SHROOM` / `ASUN_SHROOM`），提前阻滞砸向 `5–6` 列炮尾（阈值 `mX <= 510`）的巨人 `207/413cs`，无巨人或远距零消耗。
5. **冷却期原地活体换残血炮**：当本轮无巨人且检测到 `p.Hp() < p.HpMax() / 2` 的受损玉米炮时，趁其刚发射完进入 **`ARMING(35)` / `LOADING(36)`** 冷却状态（`avz_pvz_struct.h:L600-L601`）立即原地铲重种。借助模仿玉米投手免等 `750cs` 冷却，总耗时 **`320 + 625 = 945cs << 3475cs`**，无需苦等 `w9`/`w19` 且比原炮自然装填更快就绪。
6. **`P5-750` 破土延迟与 `w10` 右移参数**：主循环延后 `50cs` 至 **`550 - 373 = 177cs`** 发 `(2/5, 8.2f)`，等待破土伴舞完成 `150cs` 上升恢复满额爆破半径；`w10` 旗帜波因无前波残怪且出生右移 `+40px`，改用 `600 - 373 = 227cs` 轰 `(2/5, 8.8f)` 并于 `600 - 100` 补樱桃。多轮重载脚本用 `static bool isFirstRound` 控制首轮注怪，后续轮次交还内置自然出怪。

> [!CAUTION]
> **真机倍速稳定性警告**：实测 `ASetGameSpeed(8)` 在长时间多轮压测中易出现帧调度与状态同步不稳定；自动化压测与脚本验证统一建议限制在 **`3×`–`5×`** 稳定区间。

```cpp
// 冷却期原地活体换残血炮核心协程（要求本轮无巨人且三张补种卡均就绪）
constexpr int kStateCobArming = 35;
constexpr int kStateCobLoading = 36;

ACoroutine RepairDamagedCobNow(int row, int col) {
    const bool isWater = (row == 3 || row == 4);
    aCobManager.EraseFromList(row, col);
    ARemovePlant(row, col, std::vector<int>{ACOB_CANNON});
    co_await 1;

    if (isWater && AGetPlantPtr(row, col, ALILY_PAD) == nullptr) {
        co_await [] { return AIsSeedUsable(ALILY_PAD); };
        ACard(ALILY_PAD, row, col);
    }
    ACard(AKERNEL_PULT, row, col);

    if (isWater && AGetPlantPtr(row, col + 1, ALILY_PAD) == nullptr) {
        co_await [] { return AIsSeedUsable(ALILY_PAD); };
        ACard(ALILY_PAD, row, col + 1);
    }
    ACard(AM_KERNEL_PULT, row, col + 1);

    co_await [row, col] {
        return AGetPlantPtr(row, col, AKERNEL_PULT) != nullptr &&
               AGetPlantPtr(row, col + 1, AKERNEL_PULT) != nullptr &&
               AIsSeedUsable(ACOB_CANNON);
    };
    ACard(ACOB_CANNON, row, col);
    co_await 1;
    aCobManager.AutoSetList();
}
```

### 2.15 多周期双冰六炮实战经验

以下 `7` 条结论提炼自双冰多分支实战模式验证，聚焦选卡红线、空水格探坑、双分支省阳与边界稳定性：

1. **选卡静态红线（`ASelectCards`）**：单次选卡上限 `10` 张（严格受 `AGetMainObject()->SeedArray()->Count()` 约束，`avz_card.cpp:L190-L193`），禁重复选同卡（`L205-L210`），且**至多 `1` 张模仿者（`AM_*`，即 `cardType > AIMITATOR`，`avz_types.h:L315`、`avz_card.cpp:L212-L217`）**。误带两张模仿者会触发框架报错并返回，导致无法完成选卡与启动战斗。
2. **空水格 `GetPlantRejectType` 陷阱**：空水格无睡莲时，直接查询 `ADOOM_SHROOM` 等陆生植物恒返回拒绝。须先用 `AGetPlantPtr(r, c, ALILY_PAD)`（1 起，`avz_memory.h:L35`）检查睡莲是否存在；无睡莲时改查 `AAsm::GetPlantRejectType(ALILY_PAD, r - 1, c - 1)`（0 起，`avz_asm.h:L73`）。
3. **有红/无红自适应双分支（`hasGiants`）**：开场通过 `AGetZombieTypeList()`（`avz_memory.h:L180`）检查 `AGIGA_GARGANTUAR`（`avz_types.h:L586`）与 `AGARGANTUAR`（`avz_types.h:L577`）。有巨人走 `D4`（空炸配合核樱收尾）；无巨人切回纯对称 `CH4`，省去空炸、垫材与 `w9`/`w19` 核樱，单轮阳光净增 `+1025`。
4. **随机微延迟抗边界波动（`RunWithRandomDelay`）**：调用全局 `aRandom.Integer(left, right)`（左闭右开 `[left, right)`，`avz_global.h:L120,L232`），给空炸附加 `+1..5cs`（`Integer(1, 6)`）、给点冰附加 `+10..50cs`（`Integer(10, 51)`）微随机延迟，吸收早炸或早冰的边界波动，降低临界帧漏小鬼概率。
5. **`w9`/`w19` 定时收尾防挂起吞 `w10` 炮**：避免在 `w9`/`w19` 使用挂起等待炮就绪的 `EndingCleanup`，以免跨波阻塞并吞噬 `w10` 起手炮。改用固定时刻（如 `3600cs`）条件尾炸配合 `ASQUASH`（`avz_types.h:L284`）补刀，保持下波炮序完整。
6. **`w10` 速刷接蹦极卡点冰**：原速速刷 `P(9.5)@450` 触发 `650cs` 刷新；配合 `I@375`（`375 + 298 = 673cs` 生效）卡在 `650cs` 刷新线与 `675cs` 蹦极抓人线之间，并预留 `1125cs` 兜底补冰。
7. **开局溢出冰位防双冰卡空转**：4 存冰槽全满时，须增设额外溢出存冰位（如 `(6, 5)`、`(1, 5)`）。否则双冰卡在 `w1..w3` 空转浪费冷却，会导致下半场持续透支断冰。

```cpp
// 1) 空水格安全可种性探测（row/col 为 1 起，内部转 0 起调用 GetPlantRejectType）
bool CanPlantWaterDoom(int row, int col) {
    const bool hasPad = (AGetPlantPtr(row, col, ALILY_PAD) != nullptr);
    const int probeType = hasPad ? ADOOM_SHROOM : ALILY_PAD;
    return AAsm::GetPlantRejectType(probeType, row - 1, col - 1) == AAsm::NIL;
}

// 2) 随机微延迟执行器（[minDelay, maxDelay] 闭区间，换算为 aRandom.Integer 左闭右开）
void RunWithRandomDelay(int minDelay, int maxDelay, std::function<void()> fn) {
    const int delay = aRandom.Integer(minDelay, maxDelay + 1);
    ACoLaunch([delay, fn = std::move(fn)]() mutable -> ACoroutine {
        if (delay > 0) co_await delay;
        fn();
    });
}

// 3) 溢出存冰位初始化（4 处常驻冰位全满时追加，防 w1..w3 双冰卡空转）
void InitPe6IceOverflow(const std::vector<AGrid>& baseSlots) {
    aIceFiller.Start(baseSlots);
    aIceFiller.AddTempPosition(6, 5);
    aIceFiller.AddTempPosition(1, 5);
}

// 4) 有红/无红分支、w9/w19 固定时刻收尾与 w10 速刷卡点冰
void SchedulePe6EmpiricalHooks(int wave, int tAct) {
    const bool* zTypes = AGetZombieTypeList();
    const bool hasGiants = zTypes[AGIGA_GARGANTUAR] || zTypes[AGARGANTUAR];

    if (hasGiants) {
        // D4 空炸附加 +1..5cs 微延迟，点冰附加 +10..50cs 微延迟
        AConnect(ATime(wave, tAct + 110 - 373), [] {
            RunWithRandomDelay(1, 5, [] { aCobManager.Fire({{1, 7.7f}, {5, 7.7f}}); });
        });
        AConnect(ATime(wave, -200), [] {
            RunWithRandomDelay(10, 50, [] { aIceFiller.Coffee(); });
        });
    } // 无巨人分支走纯对称 CH4：省去空炸、垫材与 w9/w19 核樱（阳光净增 +1025）

    if (wave == 9 || wave == 19) {
        // 固定时刻条件尾炸 + 倭瓜补刀，避免挂起等待吞掉下波起手炮
        AConnect(ATime(wave, 3600), [wave] {
            if (ANowWave() != wave) return;
            int readyCobs = 0;
            for (const auto& info : aCobManager.GetRecoverList()) {
                if (info.ptr != nullptr && info.recoverTime == 0) ++readyCobs;
            }
            if (readyCobs >= 2) {
                aCobManager.Fire({{2, 8.8f}, {5, 8.8f}});
            }
            if (AIsSeedUsable(ASQUASH)) {
                ACard(ASQUASH, 2, 9);
            }
        });
    }

    if (wave == 10 && zTypes[ABUNGEE_ZOMBIE]) {
        // P(9.5)@450 触发 650cs 刷新；I@375（673cs 生效）卡在 650cs 与 675cs 之间
        AConnect(ATime(10, 450 - 373), [] { aCobManager.Fire({{2, 9.5f}, {5, 9.5f}}); });
        AConnect(ATime(10, 375), [] { aIceFiller.Coffee(); });
        AConnect(ATime(10, 1125), [] {
            if (ANowWave() == 10) aIceFiller.Coffee(); // 兜底补冰
        });
    }
}
```

## 3 解耦运行边界与工程约定

### 3.1 纯净阵解脚本职责边界

按照本仓库架构设计（`README.md`、`cpp/README.md`），离线编译与运行时诊断的真机压测严格分离「阵解策略」与「测试底座」：

| 职责 | 归属层 | 允许写入纯净阵解脚本？ |
| :--- | :--- | :--- |
| 选卡（`ASelectCards`）、炮序声明（`SetList`） | 阵解脚本 | 允许且必需 |
| 波次节奏、动态响应（垫材/气球/修套/换炮/消延迟/消珊瑚/收尾） | 阵解脚本 | 允许且必需 |
| 直接修改内存强制布阵或修改出怪列表（`ASetZombies`） | 外部运行底座 / 独立压测脚本 | **禁止**（由 `runtime/` 统一注入定向出怪） |
| 帧内遥测采集与首偏离点 JSONL 落盘 | `cpp/` 轻量只读遥测扩展 | **禁止**（由外部静态链接/附加模块统一挂载） |
| 修改游戏倍速 / 跳帧（`ASetGameSpeed`） | 外部运行底座 | **禁止**（由底座按 `3×`–`5×` 统一口径控制） |

### 3.2 外部运行挂载与编译期自检

纯净 `AvZ2` 阵解脚本交付给 `runtime/` 前，建议执行六项静态门禁：

1. **禁止 `AvZ1` 符号泄漏**：扫描源码不得出现 `SetTime(`、`OpenMultipleEffective(`、`pao_operator`、`ice_filler`、`InsertTimeOperation(`、`GetRunningWave(`、`pause(`、`goOn(` 等旧接口。
2. **坐标与炮位一致性**：核对所有 `SetList` 坐标集合与目标阵型码（区分官方码与 `·改` 变体）严格相等，并确认 `AAsm::GetPlantRejectType` 与结构体 `Row()`/`Col()` 均为 `0` 起。
3. **场地约束匹配**：夜间场地（`NE`/`FE`/`ME`）严禁调用 `aIceFiller.Start()`；屋顶场地（`RE`/`ME`）统一使用 `RoofFire` / `RecoverRoofFire`。
4. **守卫与越界检查**：核对 `w10` 智能樱桃含 `ANowWave() == 10` 守卫；按行统计容器长度取 `aFieldInfo.nRows`（`5` 或 `6`）；`ARemovePlant` 精准删单类必传 `std::vector<int>{类型}`（多类可直接传 `{T1, T2, ...}`）。
5. **生命周期可重入**：入口只使用 `AScript()` 或 `ACoScript()`，跨选卡重入前先调用所有 `ATickRunner` / `APlantFixer` 的 `Stop()`（或挂入 `AOnEnterFight` 钩子，`avz.h:L23`）。
6. **选卡红线与空水格探坑**：`ASelectCards` 卡片数不超过 `10`（且不超卡槽数）、无重复卡、模仿者（`AM_*`）至多 `1` 张；无睡莲空水格调用 `AAsm::GetPlantRejectType` 时须改查 `ALILY_PAD`（见 §2.15）。

## 4 跨阵型模式覆盖索引

以下索引汇总 `04-pe-remaining.md`（`10` 项）、`05-de-ne-land.md`（`8` 项）、`06-fe-re-me-special.md`（`7` 项）、`pe10_classic_pure.cpp`（`6` 项）与双冰多分支实战模式（`7` 项）在本文的落位：

| 来源文档 | 模式编号 / 名称 | 本文落位 |
| :--- | :--- | :--- |
| `04-pe-remaining.md` | 舞王按需 4 路垫材、临时伞护裸功能格、`TallNutKeeper` 守 7 列 | §2.3、§2.7、§2.8 |
| `04-pe-remaining.md` | 智能高血量半场樱桃、冰火双态 `PPDD`、`IPP-PP` 灭车 `8.2625` | §2.4、§2.5、§2.9 |
| `04-pe-remaining.md` | 辣椒烧水路存冰蹦极、无减速 `ICE1` `P6-2I`、尾炸 `dd` + `Skip`、炮表一致性断言 | §2.4、§2.5、§2.7、§2.13 |
| `05-de-ne-land.md` | `PAT-DE-01`–`03`（`ch5`/`ch5u` 零余量、热过渡、跨 `w10/11` 单冰） | §2.10 |
| `05-de-ne-land.md` | `PAT-LAND-01`–`02`（五行樱桃守卫、动态垫巨人） | §2.9、§2.10 |
| `05-de-ne-land.md` | `PAT-NE-01`–`03`（压碑定向吞碑、满碑双炮消怪、错时 `PPc` 零光垫材） | §2.10 |
| `06-fe-re-me-special.md` | `PAT-FE-01`–`03`（`CleanFog` 互斥、夜池免豆临时冰、珊瑚炮与樱桃代 `D`） | §2.9、§2.11 |
| `06-fe-re-me-special.md` | `PAT-RE-01`–`02`（`RoofFire` + 尾槽白冰、花盆垫材 + `State()==11` 避撑杆） | §2.12 |
| `06-fe-re-me-special.md` | `PAT-ME-01`、`PAT-GEN-01`（抢 `98cs` 冰与灰烬保核、核坑四格轮转与留尾） | §2.6、§2.9、§2.12 |
| `pe10_classic_pure.cpp` | 海豚高坚果 `(4,8)` 睡莲桥接、禁冗余南瓜修补、过滤矿工+红眼守恒、`[480,620]` 巨人垫材、冷却期活体换残炮、`3×`–`5×` 倍速约束 | §2.14 |
| 双冰多分支实战模式 | `ASelectCards` 选卡红线、空水格探坑、有红/无红双分支、随机微延迟、`w9`/`w19` 定时收尾、`w10` 卡点冰、溢出存冰位 | §2.15 |

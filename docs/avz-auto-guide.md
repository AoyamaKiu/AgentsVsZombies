# `avz_auto` 零宏策略原语手册

`avz_auto` 是面向 `AvZ2` 的零宏、仅头文件 C++20 策略原语库，位于 `cpp/ext/avz_auto/`。原语库不修改官方 `AvZ2` 源码，不维护全局共享状态，聚焦波尾收尾、安全种植、动态垫材与门控修补等易错环节。

## 设计理念与适用边界

### 零宏与无全局状态约束

原语库全部实现位于 `namespace avz_auto` 内，遵循以下工程约束：

- **零宏封装**：仅暴露标准 C++20 类型、函数与类，不向调用方注入预处理宏。
- **无全局共享状态**：`SmartFodder`、`AutoRepair` 等常驻控制器按实例持有 `ATickRunner` 与冷却表；`SmartCleanup` 在单次波次协程栈内维护会话状态。
- **显式坐标与时间口径**：公开接口的行号、列号与波次统一从 `1` 起算；横向坐标单位为像素（px），时间与冷却单位为厘秒（cs）。
- **只读单帧边界**：`Threat::zombie` 等原生指针仅在当前帧有效，禁止跨帧缓存。

### 主循环与原语层职责分工

`avz_auto` 不接管完整阵型节奏，仅作为主循环的辅助执行层：

| 层次 | 承载职责 | 典型手段 |
| :--- | :--- | :--- |
| 主循环层 | 常规波固定节奏、特怪定点处理、满血巨人主输出与开局布阵 | `AConnect`、`aCobManager.Fire`、`aIceFiller` |
| 原语辅助层 | 出怪分流、态势查询、波尾智能收尾、载体补种、动态垫材与门控修补 | `DetectZombieProfile`、`SmartCleanup`、`SafePlant`、`SmartFodder`、`AutoRepair` |

### 自动挂载与引入方式

仓库的构建与静态检查工具已默认注入头文件搜索路径 `-I cpp/ext`：

- `src/agents_vs_zombies/runtime/builder.py`：编译策略脚本时传入 `-I <avz>/inc -I <repo>/cpp/ext`，并将 `cpp/ext` 内头文件纳入内容哈希缓存键。
- `src/agents_vs_zombies/runtime/script_check.py`：执行 32 位 Clang 语法预检时自动传入 `-I <repo>/cpp/ext`。

策略脚本无需手动拷贝头文件或调整编译选项，直接按需包含即可：

```cpp
#include <avz.h>
#include <avz_auto/all.hpp>            // 一次性引入全部原语
// 或按需单头引入，例如：
#include <avz_auto/smart_cleanup.hpp>  // 自动传递包含 threat_query.hpp
```

> [!NOTE]
> `avz_auto` 全系头文件声明 `SPDX-License-Identifier: GPL-3.0-only`，与仓库根许可保持一致。各头文件顶部注释均标注了所核验的 `AsmVsZombies` 与 `PlantsVsZombies-decompilation` 上游提交及源码位置。

## 头文件总览与依赖架构

![avz_auto 六头文件依赖与生命周期架构](assets/avz-auto-architecture.svg)

| 头文件 | 生命周期 | 直接依赖 | 核心能力 |
| :--- | :--- | :--- | :--- |
| `threat_query.hpp` | 无状态 / 单帧 | `<avz.h>` | 场地模型、出怪画像、防线推导、威胁查询与炮冰统计 |
| `safe_plant.hpp` | 无状态 / 单帧 | `threat_query.hpp` | 自动补载体、模仿者回退、状态枚举返回与安全铲除 |
| `smart_cleanup.hpp` | 波次级 `ACoroutine` | `threat_query.hpp` | 在途炮弹预扣、一维加权滑窗、双炮拆分与波次退出守卫 |
| `smart_fodder.hpp` | 整轮 `ATickRunner` | `safe_plant.hpp` | 原卡稳定 ID 追踪、高危越线动态垫材与定时精准铲除 |
| `auto_repair.hpp` | 整轮 `ATickRunner` | `safe_plant.hpp` | 阳光与威胁门控修补、冷却态残血玉米炮受控原地重建 |
| `all.hpp` | 聚合入口 | 全部 5 个头文件 | 提供单行全量引入入口，无额外逻辑 |

## 六大场景适配口径

### 场地模型与半场拆分

`Field` 由 `CurrentField()` 通过 `AGetMainObject()->Scene()` 构造，统一处理 6 大场景的行数、水域判定、半场拆分与瞄准行：

| 场景代码与名称 | `Pool()` | `Roof()` | 总行数 | 水路行 | 上半场与瞄准行 | 下半场与瞄准行 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `0` 白天（`DE`）/ `1` 黑夜（`NE`） | `false` | `false` | `5` | 无 | `1..2` → 瞄 `2` 路 | `3..5` → 瞄 `4` 路 |
| `2` 泳池（`PE`）/ `3` 浓雾（`FE`） | `true` | `false` | `6` | `3`、`4` | `1..3` → 瞄 `2` 路 | `4..6` → 瞄 `5` 路 |
| `4` 屋顶（`RE`）/ `5` 月夜（`ME`） | `false` | `true` | `5` | 无 | `1..2` → 瞄 `2` 路 | `3..5` → 瞄 `4` 路 |

`Half(row)` 定义为 `row <= Rows() / 2 ? 0 : 1`，`AimRow(half)` 定义为 `half == 0 ? 2 : Rows() - 1`。由于玉米加农炮覆盖相邻上下各 1 行，5 行场地的 `2` 路与 `4` 路、6 行场地的 `2` 路与 `5` 路均可完整覆盖对应半场。

### 飞行时间与预约延迟

`Flight(row, col, tail)` 与 `CommandDelay(row)` 的计算口径核验自 `AvZ2` `avz_cob_manager.h` 与 `avz_cob_manager.cpp`：

- **陆路非屋顶**：返回 `373` cs。
- **泳池水路行（`3`/`4` 路）**：返回 `378` cs。
- **屋顶场景（`RE`/`ME`）**：按炮尾列 `tail`（`1..8`，越界返回 `-1`）查表获取基准时间与阈值像素 `{threshold, base}`：

| 炮尾列 `tail` | `1` | `2` | `3` | `4` | `5` | `6` | `7` | `8` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `threshold`（px） | `515` | `499` | `515` | `499` | `515` | `499` | `511` | `511` |
| `base`（cs） | `359` | `362` | `364` | `367` | `369` | `372` | `373` | `373` |

  落点像素按 `x = clamp(int(col * 80.0 + 0.5), 0, 799)` 取整，飞行时间为 `base + (max(0, threshold - x) + 31) / 32`。
- **统一预约延迟 `CommandDelay(row)`**：屋顶固定返回 `387` cs（与 `aCobManager.RoofFire` 的内部排队补偿对齐）；非屋顶直接复用 `Flight(row, 0, 1)`（陆路 `373` cs，水路 `378` cs）。

### 载体自动推导规则

`SafePlant` 根据场地与植物类型自动推导前置载体并拦截非法地形：

- **免载体类型**：`AFLOWER_POT`、`ALILY_PAD`、`ASEA_SHROOM`、`ATANGLE_KELP`、`AGRAVE_BUSTER`、`ACOFFEE_BEAN`。
- **默认载体**：屋顶补 `AFLOWER_POT`，水路补 `ALILY_PAD`，其余返回无载体。
- **禁种地形拦截**：水路拒绝 `APOTATO_MINE`；屋顶与水路拒绝 `ASPIKEWEED`、`ASPIKEROCK`；`col == 9` 拒绝 `ACOB_CANNON`（返回 `kInvalidCell`）。
- **香蒲特判**：
  - 空水格种植 `ACATTAIL` 时，原生 `AIsSeedUsable` 因无空莲叶返回不可用；`SafePlant` 改为直接检查 `seed->IsUsable()` 并校验「睡莲 + 香蒲」总阳光，先种睡莲再升级。
  - 水路格已存在 `ACATTAIL` 时，香蒲会消耗脚下睡莲；对其套种 `APUMPKIN` 时跳过睡莲检查，允许原地套壳。
- **模仿者载体等待**：若所需载体槽位存在未变身的 `AIMITATOR`，或刚种下的载体为 `AIMITATOR`，立即返回 `PlantStatus::kCarrierPending`，不强行下种主植物。

## 核心头文件接口说明

### 态势查询与画像（threat_query.hpp）

提供场地信息、出怪画像、防线像素推导、僵尸预测时间及炮冰计数：

| 接口 | 签名与返回 | 说明 |
| :--- | :--- | :--- |
| `CurrentField` | `Field CurrentField()` | 读取当前场景并返回 `Field` 实例 |
| `DetectZombieProfile` | `ZombieProfile DetectZombieProfile()` | 读取 `AGetZombieTypeList()`，返回档位 `tier`（`k00`/`k0G`/`kG0`/`kGG`）及 10 项特怪布尔标志 |
| `GetCobRecoverTimes` | `std::vector<int> GetCobRecoverTimes()` | 经 `aCobManager.GetRecoverList()` 过滤无效项，返回所有非负恢复时间（cs） |
| `CountReadyCobs` | `int CountReadyCobs()` | 统计恢复时间为 `0` 的就绪玉米炮数量 |
| `NextCobRecoverTime` | `std::optional<int> NextCobRecoverTime()` | 返回最早可用炮的恢复时间；无有效炮时返回 `std::nullopt` |
| `CountStoredIce` | `int CountStoredIce()` | 统计场上存活 `AICE_SHROOM` 数量 |
| `HighRisk` | `bool HighRisk(int type)` | 判定高危类型：红白眼、冰车、橄榄、小丑、投石、海豚、撑杆、跳跳、扶梯 |
| `QueryThreats` | `ThreatSnapshot QueryThreats(const ThreatConfig& cfg = {})` | 推导各行 `defense_x` 并扫描存活僵尸，输出 `threats`、`count[7]` 与 `total_hp[7]` |

> [!IMPORTANT]
> `Profile` 枚举采用「首字符红眼、次字符白眼」顺序：`kG0` 表示仅红眼，`k0G` 表示仅白眼，`kGG` 表示双巨人，`k00` 表示无巨人。该命名与计划检查工具保持一致。

`ThreatConfig` 配置字段如下：

| 参数名 | 类型 | 必填 | 说明 |
| :--- | :--- | :--- | :--- |
| `ignore_types` | `std::vector<int>` | 否 | 需忽略的僵尸类型集合，默认空 |
| `ignore_miners_behind_gloom` | `bool` | 否 | 默认 `false`；设为 `true` 时忽略 `State()` 处于 `36..38` 且受 `Col() < 3`、相邻行未休眠 `AGLOOM_SHROOM` 覆盖（`x <= GridX(Col+1) + 160`）的矿工 |
| `min_threat_hp` | `int` | 否 | 最低纳入威胁的本体血量，默认 `1` |
| `custom_filter` | `std::function<bool(AZombie&)>` | 否 | 自定义保留谓词，返回 `false` 时剔除；默认空 |
| `defense_col` | `int` | 否 | 全局 1 起防线列号（取右边缘 `GridX(col) + 80`），默认 `0`（自动按最前植物推导） |
| `row_defense_col` | `std::array<int, 7>` | 否 | 按 1 起行号覆写防线列，下标 `1..6`，默认全 `0` |
| `defense_x` | `std::array<std::optional<double>, 7>` | 否 | 按 1 起行号精确覆写防线像素坐标，优先级高于列覆写 |

未显式覆写防线时，取每行存活植物最靠右的接触边缘。在 `GridX(col) = 40 + (col - 1) * 80` 上叠加接触偏移。玉米炮为 `120` px，南瓜为 `80` px，高坚果为 `70` px，其余为 `50` px。

#### 预警与瞄准

| `Threat` 方法 | 用途 | 返回值 |
| :--- | :--- | :--- |
| `Predict(int dt)` | 预警 | 以当前阶段的速度上界向左移动 `dt` cs 后的横坐标（px） |
| `Ttc()` | 预警 | 抵达 `defense_x` 的剩余时间（cs），到线或越线时返回 `0` |
| `Deadline(int flight, int margin)` | 发炮排序 | `Ttc() - flight - margin`（cs） |
| `PredictAim(int dt)` | 炮弹选点与在途伤害预扣 | 按当前动作估算 `dt` cs 后的横坐标（px） |

速度参数 `v` 默认取自 `z.Speed()`。跳跳僵尸处于 `20..28` 态时，预警与瞄准均采用常规弹跳速度 `0.45` px/cs，不沿用飞跃植物时的瞬时速度 `mVelX`。匀速态直接使用 `v`。非匀速态按动画片段数 `N` 换算为平均移速 `v * 0.47 * (N + 1) / N`。受减速时，非匀速态乘 `0.5`，匀速态乘 `0.4`，免疫态保持原速。冻结与定身取剩余时间的较大值。减速倒计时同步消耗。冰车与掘地矿工免疫这三种效果。片段数、速度范围与免疫规则见[实体与数值第 3.2 节](knowledge/01-entities-and-numbers.md#32-速度模型与减速免疫)。

预警取实时参数与当前阶段参数上界的较大值。换算后的 `speed` 始终为正。啃食、停顿和反行期间仍可计算到线时间。舞王与伴舞按连续行走预警。

瞄准优先采用正的实时参数，缺失时取对应阶段的参数上界。啃食、举锤、投掷、开盒、搭梯和投篮装填等动作按原地估算。矿工反行时横坐标增加。舞王滑步仅在 `StateCountdown() > 0` 时按剩余时间截断位移。打响指、伴舞破土和矿工出土或晕眩时，先扣除非负的阶段倒计时，再按后续步态预测。

舞王与伴舞在 `44..49` 态每周期共 `23` 格，仅前 `12` 格前进。瞄准采用行走均速的 `12/23`。周期均值无法还原当前舞步相位。部分动作由动画结束触发切换，阶段倒计时也只能近似表示停顿时长。参见 [Zombie.cpp 的舞步判定](https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Zombie.cpp#L6071-L6109)。

舞王与伴舞瞄准时同步减速。取存活舞王及其最多 4 名存活伴舞的减速剩余时间最大值作为 `aim_slow`，减速期间按半速预测。伴舞失去舞王后仅计自身减速。`Predict` 与 `Ttc` 始终按自身的 `slow` 预警。参见 [Zombie.cpp 的舞群减速判定](https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Zombie.cpp#L6507-L6545)。

### 智能收尾协程（smart_cleanup.hpp）

`SmartCleanup` 提供两个静态入口：

- `static ACoroutine Run(Config cfg)`：返回可由 `ACoFunctor` 或 `ACoLaunch` 托管的波次级协程。
- `static void Launch(Config cfg)`：内部经 `ACoFunctor` 直接启动 `Run(cfg)`。

`SmartCleanup::Config` 继承自 `ThreatConfig`，并在构造函数中预设 `ignore_types = {ADIGGER_ZOMBIE, AIMP, ABUNGEE_ZOMBIE, ABALLOON_ZOMBIE}`。新增字段如下：

| 参数名 | 类型 | 必填 | 说明 |
| :--- | :--- | :--- | :--- |
| `target_wave` | `int` | 否 | 默认 `0`，绑定启动帧的 `ANowWave()`。正值指定目标波，启动时波次不符即取消 |
| `poll_interval_cs` | `int` | 否 | 轮询间隔（cs），默认 `30`；运行期钳制在 `[25, 50]` |
| `debounce_cs` | `int` | 否 | 同一半场跨帧发炮最小间隔（cs），默认 `50` |
| `margin_cs` | `int` | 否 | 正常发炮安全提前量（cs），默认 `50` |
| `min_hold_time` | `int` | 否 | 蓄炮最低拖延时间（cs），自 `Launch` 调用时刻起算，默认 `0` |
| `target_ready_cobs` | `int` | 否 | 转入清场期所需的就绪炮数，默认 `0` |
| `target_stored_ice` | `int` | 否 | 转入清场期所需的存冰数，默认 `0` |
| `reserve_cobs` | `int` | 否 | 留炮底线，默认 `0`。就绪炮数不超过底线时仅允许临界救急 |
| `critical_margin_cs` | `int` | 否 | 临界破底线判定提前量（cs），默认 `30` |
| `allow_break_reserve` | `bool` | 否 | 默认 `false`。开启后，任何通过过滤且预扣后仍存活的目标均可在临界窗口突破留炮底线 |
| `on_cob_shortage` | `std::function<void()>` | 否 | 因缺炮、触及底线或发炮失败未能出手时的回调，默认空 |
| `on_reserve_broken` | `std::function<void()>` | 否 | 突破留炮底线并成功发炮后的回调，默认空 |

### 安全种植与精准铲除（safe_plant.hpp）

提供受检种植与规避重载误铲的辅助函数：

| 接口 | 签名与返回 | 说明 |
| :--- | :--- | :--- |
| `SafePlant` | `PlantStatus SafePlant(APlantType card, int row, int col, bool allow_copy = true, APlant** planted = nullptr)` | 自动选原卡或模仿者卡、补载体、检查可种性与阳光；`planted` 非空时回传新植物指针 |
| `SafeRemove`（多类） | `void SafeRemove(int row, int col, const std::vector<int>& types)` | 校验坐标合法性后调用 `ARemovePlant(row, col, types)` |
| `SafeRemove`（单类） | `void SafeRemove(int row, int col, int type)` | 转发至 `std::vector<int>{type}` 重载，杜绝误命中 `int` 默认兜底重载 |

`SafePlant` 返回的 `PlantStatus` 枚举包含 8 种状态：`kOk`、`kCardUnavailable`、`kNeedCarrier`、`kCarrierFailed`、`kRejected`、`kInvalidCell`、`kInsufficientSun`、`kCarrierPending`。

### 常驻动态垫材（smart_fodder.hpp）

`SmartFodder` 封装 `ATickRunner`，提供 `Start(Config cfg)` 与 `Stop()`。`Start` 内部先调用 `Stop()` 并清空各行状态表。

| 参数名 | 类型 | 必填 | 说明 |
| :--- | :--- | :--- | :--- |
| `rows` | `std::vector<int>` | 否 | 监听的 1 起行号列表；默认空（监听全部行） |
| `col` | `int` | 否 | 垫材投放列，默认 `9` |
| `trigger_x` | `double` | 否 | 触发横坐标（px），高危怪 `x <= trigger_x` 时触发，默认 `720` |
| `shovel_delay_cs` | `int` | 否 | 种植后自动铲除延迟（cs），默认 `100` |
| `cell_cooldown_cs` | `int` | 否 | 同一格下次可垫冷却时间（cs），默认 `150` |
| `cards` | `std::vector<APlantType>` | 否 | 候选原卡列表，默认 `{APUFF_SHROOM, ASUN_SHROOM, AFLOWER_POT, ASCAREDY_SHROOM}` |
| `filter` | `ThreatConfig` | 否 | 传入 `QueryThreats` 的过滤配置，默认空 |

运行期安全保证：

- **跳过非法候选**：自动跳过 `ALILY_PAD`、`APUMPKIN`、`type >= AIMITATOR`（模仿者），以及位于屋顶、水路或南瓜格内的 `AFLOWER_POT`。
- **原卡稳定 ID**：调用 `SafePlant(..., allow_copy = false, &p)` 记录 `APlant::Id()`；到期铲除前校验对象存在且 ID 一致，若为 `AFLOWER_POT` 还须确认上方无主植物与南瓜。

### 门控修补与受控换炮（auto_repair.hpp）

`AutoRepair` 封装 `ATickRunner` 与单作业换炮状态机，提供 `Start(Config cfg)`、`Stop()` 与 `Replacing() const`。修补目标结构体 `AutoRepair::Target` 含 `row`、`col`、`type`、`hp_ratio`（默认 `0.5`）与 `hp_threshold`（默认 `0`，正值优先于比例）。

| 参数名 | 类型 | 必填 | 说明 |
| :--- | :--- | :--- | :--- |
| `targets` | `std::vector<Target>` | 否 | 修补清单；仅接纳 `ALILY_PAD`、`AFLOWER_POT`、`APUMPKIN`、`ATALL_NUT`、`AWALL_NUT`，默认空 |
| `min_sun` | `int` | 否 | 常规修补最低阳光门限，默认 `1000` |
| `danger_radius_px` | `int` | 否 | 目标相邻行（`|Δrow| <= 1`）内存在高危怪的禁修半径（px），默认 `160` |
| `cell_cooldown_cs` | `int` | 否 | 单格修补冷却（cs），默认 `100` |
| `filter` | `ThreatConfig` | 否 | 威胁查询过滤配置，默认空 |
| `replace_cobs` | `bool` | 否 | 是否启用残血玉米炮原地重建，默认 `true` |
| `allow_giants` | `bool` | 否 | 默认 `false`；仅 `Profile::k00` 无巨人轮次允许换炮，设为 `true` 解除限制 |
| `cob_replace_min_sun` | `int` | 否 | 启动换炮的最低阳光门限，默认 `2000` |
| `cob_timeout_cs` | `int` | 否 | 单次换炮状态机超时上限（cs），默认 `3000` |
| `cob_hp_ratio` | `double` | 否 | 玉米炮受损判定比例阈值，默认 `0.5` |
| `cob_hp_threshold` | `int` | 否 | 玉米炮受损绝对血量阈值；正值优先于比例，默认 `0` |
| `on_cob_abort` | `std::function<void()>` | 否 | 换炮超时、失败或被 `Stop()` 中断时的回调，默认空 |

换炮状态机流程：

1. **发起准入**：仅在 `State()` 为 `35` 或 `36`（装填中）且受损时触发；先通过 `Funded(row, col)` 确认玉米炮卡可用、玉米投手卡就绪且缺失载体可种、阳光覆盖「炮 + 双投手 + 缺失载体」总成本，随后调用 `aCobManager.EraseFromList` 并铲除旧炮。
2. **帧间推进**：以棋盘实时状态为唯一真相源，依次补齐缺失载体、双格 `AKERNEL_PULT`（遇 `AIMITATOR` 自动等待变身）并升级为 `ACOB_CANNON`。
3. **收尾恢复**：无论成功、超时还是 `Stop()` 中止，`Finish` 均重置 `job_` 并调用 `aCobManager.AutoSetList()` 恢复炮表；失败时触发 `on_cob_abort`。

> [!TIP]
> 常规修补每帧至多执行 1 个目标，且优先跳过已有上层植物、南瓜或炮尾（`col - 1` 玉米炮）的支撑载体。若 `AutoRepair` 正在换炮（`Replacing() == true`），该帧暂停常规修补。

### 统一聚合入口（all.hpp）

`all.hpp` 仅按序 `#include` 上述 5 个头文件，无新增符号。对编译速度敏感的脚本可仅引入所需子头。

## 智能收尾模型预测机制

![SmartCleanup 模型预测智能收尾原理](assets/avz-auto-mpc-cleanup.svg)

### 在途炮弹账本与预扣血

`SmartCleanup` 在会话成员 `pending_` 中记录已发射且未落地的 `Shot{row, aim_x, impact}`：

- 每次轮询先清除 `impact <= now` 的已落地炮弹。
- 对尚未落地的炮弹调用 `Deduct`。按 `PredictAim(impact - now)` 重算目标位置。受击框与半径 `115` px 的爆炸圆相交时预扣 `1800` 点伤害。
- `Covers` 按场地行距（`scene < 2` 取 `100` px，其余取 `85` px）及屋顶坡度修正落点与受击框纵坐标。发炮后即时预扣与在途预扣均以落地时受击框左缘 `pred_left <= 800` 为准。

通过预扣血，单只血量不超过 `1800` 的目标不会被连续砸炮；血量高于 `1800` 的残血巨人则会在同帧或后续帧自动追加第二发补炮。

### 一维加权窗口与双炮拆分

单次 `Poll` 对剩余存活威胁计算 `deadline(t) = t.Deadline(CommandDelay(AimRow(Half(t.row))), margin_cs)` 并按升序稳定排序，随后循环选点：

- 取首个未达单半场上限且符合冷却、留炮条件的可达 `anchor`。
- `BestShot` 对主目标与参与评分的目标均采用 `30` px 右缘滞回。受击框左缘已入场（`now_left <= 800`）且未反行（`aim_speed >= 0`）时，允许 `pred_left <= 800`。其余情况须满足 `pred_left <= 770`，避免舞步停顿引发重复发炮。
- `BestShot` 以 `PredictAim(flight)` 推算目标受击框。左右边界各加 `7` px 得到点击坐标系的 `left` 和 `right`。在 `[max(0, left - 115), min(799, right + 115)]` 内逐像素搜索，落点须覆盖 `anchor`。
- 评分函数为覆盖目标的 `min(t.hp, 1800) * (HighRisk(t.type) ? 2 : 1)` 之和；平分时取最接近 `anchor` 中心像素的坐标。
- 单半场单帧允许拆发最多 `2` 炮（`used[h] < 2`）；一旦该半场本帧发炮，更新 `next_[side] = now + debounce_cs`，防止后续轮询过密连发。

### 蓄炮拖延、留炮底线与波次退出守卫

- **蓄炮拖延**。初始 `clearing_ = false`，常规发炮要求 `deadline(t) <= 0`。同时满足 `now - start >= min_hold_time`、`ready >= target_ready_cobs`、`CountStoredIce() >= target_stored_ice` 后切换为 `clearing_ = true` 主动清尾。
- **临界救急**。当 `0 < ready <= reserve_cobs` 且 `allow_break_reserve = true` 时，任一通过过滤且预扣后仍存活的目标满足 `t.Ttc() <= flight + critical_margin_cs` 即可破底线。成功发炮后调用 `on_reserve_broken`。提前清场时仍为窗口外目标保留底线。`HighRisk` 在收尾中仅影响评分权重。

**波次绑定与退出**

按波次调度的回调应设置 `cfg.target_wave = w`。例如，原定在 `w9` 执行的回调延至 `w10` 启动时，指定 `target_wave = 9` 可在首次发炮前取消。默认值 `0` 会绑定启动帧的波次。运行期间，每次轮询前先检查 `ANowWave() == wave`。一旦跨波，立即退出。

非终波的炮弹须在下一波刷新前落地。两半场的瞄准行共用指令延迟 `delay = field.CommandDelay(field.AimRow(0))`。非屋顶瞄准陆路，延迟为 `373 cs`。屋顶延迟为 `387 cs`。距下波不足 `374 cs`（屋顶不足 `388 cs`）时取消收尾，临界救急也不发炮。

| 轮询前的检查范围 | 退出条件 |
| :--- | :--- |
| 所有非终波 | `next = ANowTime(wave + 1)`。若 `next != INT_MIN` 且 `next >= -delay`，立即退出。此项也覆盖 `ASetWavelength` 或 `AAssumeWavelength` 指定的波长 |
| 旗帜前波（`wave % 10 == 9`） | 若 `0 < HugeWaveCountdown() <= delay`，立即退出。预警倒计时仍大于 `delay` 时可继续清理残怪 |
| 其余非终波 | 若 `RefreshCountdown() <= delay`，立即退出。此项同时覆盖自然强制刷新和提前刷新 |
| 终波（`wave == TotalWave()`） | 不查询下一波。若 `LevelEndCountdown() > 0`，立即退出。否则待存活威胁与在途炮弹均清空后退出 |

旗帜前波的 `RefreshCountdown()` 在 `6..200` 时，距下波还有该值加 `745 cs`，最早可提前 `945 cs` 预判。大波预警从 `750 cs` 开始倒数。若 `RefreshCountdown() <= 5`、`HugeWaveCountdown() == 0` 且 `next == INT_MIN`，仅凭停表状态无法判定刷新，继续轮询。若 `next == -1`，即使大波倒计时已归零，也立即退出。

刷新时序见 [AvZ2 的倒计时判定](https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/src/avz_time_queue.cpp#L3-L26)、[波次相对时间](https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/src/avz_time_queue.cpp#L242-L255)与 [Board::UpdateZombieSpawning](https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Board.cpp#L5403-L5489)。

## 最小实战示例

### 开局分流与波尾智能收尾

以下示例节选自 `src/agents_vs_zombies/data/avz_reference.json` 中的 `avz-auto-cleanup` 模板：

```cpp
#include <avz.h>
#include <avz_auto/smart_cleanup.hpp>

void ScheduleAutoCleanup() {
    for (int w : {9, 19, 20}) {
        AConnect(ATime(w, 1200), [w] {
            avz_auto::SmartCleanup::Config cfg;
            cfg.target_wave = w;
            cfg.reserve_cobs = (w == 20) ? 0 : 2;
            cfg.min_hold_time = (w == 20) ? 0 : 600;
            cfg.target_ready_cobs = (w == 20) ? 2 : 4;
            avz_auto::SmartCleanup::Launch(cfg);
        });
    }
}

void AScript() {
    const auto profile = avz_auto::DetectZombieProfile();
    ASelectCards({AICE_SHROOM, ACOFFEE_BEAN, ACHERRY_BOMB, APUFF_SHROOM});
    aCobManager.AutoSetList();
    (void)profile;
    ScheduleAutoCleanup();
}
```

### 常驻垫材、门控修补与换炮组合

以下示例节选自 `src/agents_vs_zombies/data/avz_reference.json` 中的 `avz-auto-defense` 模板：

```cpp
#include <avz.h>
#include <avz_auto/all.hpp>

namespace {
avz_auto::SmartFodder gFodder;
avz_auto::AutoRepair gRepair;
} // namespace

void AScript() {
    ASelectCards({ATALL_NUT, ALILY_PAD, APUMPKIN, APUFF_SHROOM,
                  ASUN_SHROOM, ASCAREDY_SHROOM, AKERNEL_PULT, ACOB_CANNON});
    aCobManager.AutoSetList();

    avz_auto::SmartFodder::Config fcfg;
    fcfg.rows = {1, 2, 5, 6};
    fcfg.col = 7;
    fcfg.trigger_x = 620;
    fcfg.shovel_delay_cs = 80;
    gFodder.Start(fcfg);

    avz_auto::AutoRepair::Config rcfg;
    rcfg.targets = {{3, 8, ATALL_NUT, 0.5, 0}, {4, 8, ATALL_NUT, 0.5, 0}};
    rcfg.min_sun = 1000;
    rcfg.replace_cobs = true;
    rcfg.allow_giants = false;
    gRepair.Start(rcfg);

    avz_auto::SafePlant(ATALL_NUT, 3, 8);
    avz_auto::SafeRemove(1, 9, APUFF_SHROOM);
}
```

## 使用约束与离线验证

### 高频使用注意事项

- **常驻控制器寿命**：`SmartFodder` 与 `AutoRepair` 须置于全局或匿名命名空间，禁止声明为 `AScript()` 局部变量，否则析构时会随 `ATickRunner` 停止运行。
- **收尾默认过滤范围**：`SmartCleanup::Config` 默认排除矿工、小鬼、蹦极与气球；上述特怪须由主循环或防守阵型独立处理。
- **`min_hold_time` 基准**：该字段从 `SmartCleanup::Launch` 调用时刻起算，并非波内绝对时刻。
- **单帧指针失效**：`Threat::zombie` 仅在当帧安全；跨帧追踪植物须记录 `APlant::Id()`。
- **续档顶层初始化**：配合 `--resume-save` 续档时，`aCobManager.AutoSetList()` / `SetList()` 等初始化仍须置于 `AScript()` 顶层，避免挂在 `ATime(1, -599)` 被跳过。
- **禁止硬编码出怪**：策略脚本应仅依赖 `DetectZombieProfile()` 分支响应，不直接调用 `ASetZombies()`。

### 无游戏离线测试方式

`cpp/ext/tests/` 提供 2 套无需游戏本体的 32 位（`i686`）验证入口：

1. **行为级离线单元测试**使用 `cpp/ext/tests/offline.cpp` 与 `cpp/ext/tests/avz.h`，断言 `sizeof(void*) == 4`。共 16 组用例，覆盖速度换算、动作停顿与反行、舞群减速同步、右缘滞回和临界救急等行为。通过时打印 `PASS: 16 offline groups (i686)`。

   ```powershell
   i686-w64-mingw32-clang++.exe -m32 -std=c++20 -O2 -Wall -Wextra -static `
     -Icpp/ext/tests -Icpp/ext cpp/ext/tests/offline.cpp -o <临时目录>/avz_auto_offline.exe
   <临时目录>/avz_auto_offline.exe
   ```

   注意 `-Icpp/ext/tests` 必须位于 `-Icpp/ext` 之前，确保命中离线测试桩。

2. **真实头文件语法预检**：`cpp/ext/tests/real_headers.cpp` 使用真实 `AvZ2` 头文件执行零产物编译检查，核对签名与协程约束一致性。

   ```powershell
   i686-w64-mingw32-clang++.exe -m32 -std=c++20 -fexperimental-library -fsyntax-only -Wall -Wextra `
     -I<avz>/inc -Icpp/ext cpp/ext/tests/real_headers.cpp
   ```

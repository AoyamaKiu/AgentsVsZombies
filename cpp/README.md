# C++ 静态测试脚手架与注入器目录

本目录存放遵循 GPL-3.0 协议的 32 位 C++ 静态测试脚手架（`libagent_harness.a`）与轻量 DLL（动态链接库）注入器（`injector.exe`）。三段式静态链接架构的设计动机与诊断模型详见 [算法设计与核心模型说明](../docs/design-and-algorithms.md)。

## 目录结构

| 路径 | 职责说明 |
| :--- | :--- |
| `LICENSE` | GPL-3.0 许可文本副本，与仓库根目录 `LICENSE`（`GPL-3.0-only`）内容一致 |
| `harness/json_mini.h` | 零依赖 JSON（JavaScript 对象表示法）解析器与字符串转义工具 |
| `harness/harness_config.h` | 读取 `run_config.json`（优先环境变量 `AGENT_PVZ_RUN_CONFIG`，回退 `%TEMP%\agent_pvz\run_config.json`；由 `agents_vs_zombies.runtime.runner` 兼容注入） |
| `harness/checkpoints.h` | 跨轮滚动波次存档队列、纯 ASCII 路径写入校验与窗口淘汰逻辑 |
| `harness/pvz_lineup_ops.{h,cpp}` | 进程内原生布阵、清场、蘑菇唤醒、土豆雷与阳光菇催熟、返回主界面 |
| `harness/cob_init.h` | 布阵与炮冷却决策、每轮一次的原生装填初始化及统计 |
| `harness/harness.cpp` | 高优先级 AvZ2 有序钩子（`-10000` / `10000`）、多轮状态追踪、自动进关与 JSONL（换行分隔 JSON）遥测输出 |
| `harness/telemetry.{h,cpp}` | 双点观测、操作关联、固定阵型损伤、刷新与快照合并 |
| `harness/incident.cpp` | 可选客户区抓拍与异步 BMP 写入 |
| `injector/injector.cpp` | 32 位 `popcapgame1.exe`（PvZ `1.0.0.1051 EN`）DLL 注入与卸载工具 |
| `ext/avz_auto/threat_query.hpp` | 零宏原语：六场景模型、出怪画像、威胁查询与炮冰统计 |
| `ext/avz_auto/safe_plant.hpp` | 零宏原语：自动补载体种植、模仿者回退与类型受限铲除 |
| `ext/avz_auto/smart_cleanup.hpp` | 零宏原语：波次级模型预测智能收尾协程 |
| `ext/avz_auto/smart_fodder.hpp` | 零宏原语：常驻动态垫材控制器（`ATickRunner`） |
| `ext/avz_auto/auto_repair.hpp` | 零宏原语：门控修补与冷却态残血玉米炮重建控制器 |
| `ext/avz_auto/all.hpp` | 零宏原语统一聚合入口，顺序包含上述 5 个头文件 |
| `ext/tests/` | 零宏原语无游戏离线测试桩（`avz.h`）、10 组用例（`offline.cpp`）与真实头预检（`real_headers.cpp`） |

## 编译与链接方式

必须使用 32 位 `llvm-mingw` 工具链（`i686-w64-mingw32-clang++.exe`），禁止使用 64 位 `g++`。若源码位于含中文字符的路径，须先拷贝至纯 ASCII 临时目录后再编译。

```text
# 1. 编译静态库 libavz.a 与 libagent_harness.a
i686-w64-mingw32-clang++.exe -m32 -std=c++20 -fexperimental-library -O2 -Wall -I<avz>/inc -c ...
i686-w64-mingw32-ar.exe rcs libagent_harness.a harness.o pvz_lineup_ops.o telemetry.o incident.o

# 2. 编译 32 位注入器 injector.exe
i686-w64-mingw32-clang++.exe -m32 -std=c++20 -O2 -Wall -Wextra -municode -static injector.cpp -lkernel32 -luser32 -o injector.exe

# 3. 编译业务脚本（补齐 -I cpp/ext 以自动挂载 avz_auto 零宏原语头文件）
i686-w64-mingw32-clang++.exe -m32 -std=c++20 -fexperimental-library -O2 -Wall -I<avz>/inc -Icpp/ext -c script.cpp -o script.o

# 4. 链接业务脚本（必须使用 --whole-archive 保留静态钩子构造函数与 DllMain）
i686-w64-mingw32-clang++.exe -shared -m32 -fexperimental-library -static-libgcc -static-libstdc++ \
  script.o -Wl,--whole-archive libagent_harness.a libavz.a -Wl,--no-whole-archive \
  -lgdi32 -luser32 -lkernel32 -ldbghelp -o run_session.dll
```

`runtime/builder.py` 与 `runtime/script_check.py` 已默认传入 `-I cpp/ext`，策略脚本可直接 `#include <avz_auto/all.hpp>` 或按需包含单个子头。

## 零宏策略原语库

`ext/avz_auto/` 提供遵循 `GPL-3.0-only` 的零宏、仅头文件 `AvZ2` 策略原语，不维护全局共享状态，也不改动上游框架源码。

![avz_auto 架构图](../docs/assets/avz-auto-architecture.svg)

- **`threat_query.hpp`**：封装六大场景 `Field`、屋顶飞行查表、出怪档位画像（`k00`/`k0G`/`kG0`/`kGG`）及单帧 `QueryThreats`。
- **`safe_plant.hpp`**：封装水路睡莲与屋顶花盆自动补种、香蒲空莲叶特判、模仿者回退及强制 `vector<int>` 铲除。
- **`smart_cleanup.hpp`**：提供波次级 `SmartCleanup` 协程，内建在途炮弹预扣血、一维加权滑窗拆双炮与波次自动退场守卫。
- **`smart_fodder.hpp`**：基于 `ATickRunner` 与 `APlant::Id()` 提供高危越线动态垫材与定时精准铲除。
- **`auto_repair.hpp`**：提供阳光与威胁门控修补及装填态（`State 35/36`）残血玉米炮受控原地重建。
- **`all.hpp`**：汇总引入全部 5 个头文件。

完整参数表、六大场景口径、模型预测机制与最小示例详见 [avz_auto 零宏策略原语手册](../docs/avz-auto-guide.md)。

## 帧内遥测配置

`runtime.runner.SessionOptions` 可传入 `capture_avz_logger` 与 `sampling_rules`。下面是 `run_config.json` 的增量示例。未提供时默认启用采样、日志转发与核心损坏早停，合并窗为 5 cs，探针列表与截图目录为空，截图关闭，最多尝试 5 次。

```json
{
  "initial_sun": 8000,
  "reset_card_cds_on_start": true,
  "reset_lineup_each_round": false,
  "reset_cobs_each_round": false,
  "capture_avz_logger": true,
  "fail_on_core_loss": true,
  "fail_fast_cells": [[3, 1], [3, 6]],
  "checkpoints_dir": "C:/Temp/agent_pvz/checkpoints",
  "checkpoint_window": 5,
  "resume_save_mode": false,
  "sampling_rules": {
    "enabled": true,
    "merge_window_cs": 5,
    "damage_merge_window_cs": 50,
    "extra_probes": [{"wave": 10, "rel_t": 450, "label": "检查落点"}],
    "capture_incidents": false,
    "incidents_dir": "C:/Temp/agent_pvz/incidents",
    "max_incidents": 5
  }
}
```

`merge_window_cs` 默认 5 cs，仅合并操作生效快照。`damage_merge_window_cs` 默认 50 cs，为非负整数。同株相邻扣血间隔不超过该值时累计伤害，回血、移除或轮末立即结算。

- **首轮初始状态注入**：`initial_sun`（默认 `8000`；`null` 或负值保留存档原值）仅在首轮 `BeforeScript<-10000>` 与 `EnterFight<-10000>` 写入一次，战斗期不锁阳光以保证 `sun_delta` 真实；`reset_card_cds_on_start`（默认 `true`）仅在首轮 `EnterFight<-10000>` 清空卡槽 `SeedArray` 残留冷却（`IsUsable = true`、`Cd = 0`），第二轮起保留跨轮真实冷却结转。
- **主菜单进关重试**：位于主界面（`GameUi == 1`）时，若首次 `AEnterGame` 后未能离开主界面，脚手架从第 30 帧起每隔 50 帧重试一次（最多 10 次）：存在顶层对话框时单击 `(280, 370)`，否则重新调用 `AEnterGame`，超限后写出 `harness_error` 事件。

- `BeforeScript<-10000>` 将 AvZ 内部 WARNING、ERROR 转给 `HarnessLogger`。关闭采样仍保留日志和旧事件。显式关闭日志接管会恢复上游默认行为。用户直接调用的弹窗、上游异常处理直接调用的 `AMsgBox::Show` 不经过内部日志器。
- `BeforeTick<-10000>` 读取上次原生更新结果，`AfterTick<10000>` 比较同一时钟内脚本造成的变化。首帧由 `EnterFight` 建立基线。每轮按 `GameClock` 去重，普通帧只更新内存。探针在脚本执行后按 `ANowTime(wave)` 精确匹配，每轮每条至多触发一次。负时刻要求 AvZ 已知该波刷新时间。
- 启用截图并设置 ASCII 目录后，每轮首次 `core` 损失和战败各触发一次，同一轮同一时钟共用一次尝试。上限按会话计算，含失败。游戏线程只复制客户区像素，后台写入 24 位无压缩 BMP，回合结束前收齐结果。最小化、无效窗口或 GDI 错误会记录失败。遮挡或渲染模式也可能影响像素内容。

## 滚动存档与复现保护

脚手架支持按波次维护固定容量的滚动存档窗口，配合复现保护模式用于单波故障定位与跨轮续跑验证。

| 参数名 | 类型 | 必填 | 说明 |
| :--- | :--- | :--- | :--- |
| `checkpoints_dir` | `string` | 否 | 纯 ASCII 临时快照目录；为空串时关闭波次存档 |
| `checkpoint_window` | `int` | 否 | 跨轮连续保留的最近波数；默认 `5`，设为 `0` 时关闭 |
| `resume_save_mode` | `bool` | 否 | 默认 `false`；设为 `true` 时全会话禁止布阵和重置炮冷却 |

写入与保护规则如下：

- **波次写入与跨轮淘汰**：`AfterTick` 在激活轮次首次观测到新波次（`1 <= wave <= total_wave`）时，调用 `AAsm::SaveGame` 写入 `r<round>_w<wave>.dat` 并输出 `checkpoint` 事件。队列跨轮连续滚动，仅在写入成功且文件非空后淘汰队首旧快照；写入失败时输出 `harness_error` 并保留现有窗口。
- **续档现场保护**。全会话跳过布阵和炮冷却重置。首轮另跳过初始阳光覆写、清卡槽冷却和出怪注入，第二轮起恢复按配置注怪。倍速、显式开启的无限阳光、自动收集、遥测采样与核心损坏早停照常生效。

## 玉米炮装填与跨轮继承

`BeforeScript<-10000>` 按需布阵，供优先级为 `-1` 的 `ACobManager` 在 `AScript()` 前建立炮表。`EnterFight<-10000>` 补做尚未完成的布阵，调用 `InitializeCobsForRound()`，写入 `round_start`，最后由 `telemetry::Start()` 建立首帧基线。每轮只处理一次，跳过的决策同样生效。

| 条件（按优先级） | 布阵 | 清零炮预备倒计时 | `cobs_reset_reason` |
| --- | --- | --- | --- |
| 配置读取失败或关键字段无效 | 否 | 否 | `config_error` |
| 续档任意轮 | 否 | 否 | `resume_save` |
| 普通首轮 | 是 | 是 | `initial_round` |
| 后续轮开启 `reset_cobs_each_round` | 按重铺开关 | 是 | `explicit_each_round` |
| 后续轮只开启 `reset_lineup_each_round` | 是 | 否 | `lineup_replaced_no_reset` |
| 后续轮两项均关闭（默认） | 否 | 否 | `carry_over` |

布阵需要非空阵型。仅重铺时，新炮保留 [PlantInitialize](https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Plant.cpp#L420-L428) 设置的 500 cs 预备倒计时。执行初始化时只清零存活且未压扁的 `35` 态炮的正倒计时。引擎下一帧通过 [UpdateCobCannon](https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Plant.cpp#L1678-L1700) 转入 `36` 并播放 `anim_charge`，装填完成后进入 `37` 并恢复待机动画。已有的装填和就绪状态保持不变，发射中（`38`）及未知状态计入跳过。

按 [AvZ 的装填时间估算](https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/src/avz_memory.cpp#L440-L458)，从 `w1 -599` 进场约 125 cs 后就绪（约 `w1 -474`），早于屋顶 `w1 -387` 和陆路 `w1 -374` 的发炮时刻。进场首帧仍需等待装填。

## 核心损坏早停

脚手架默认在核心植物本体损失时立即结束当前轮次并退回主界面，避免无效耗时并保留事故现场。该机制依赖 `sampling_rules.enabled = true`。

| 参数名 | 类型 | 必填 | 说明 |
| :--- | :--- | :--- | :--- |
| `fail_on_core_loss` | `bool` | 否 | 默认 `true`；设为 `false` 时仅记录异常而不提前结束轮次 |
| `fail_fast_cells` | `array` | 否 | 1 起坐标数组 `[[row, col], ...]`；显式提供（含空数组 `[]`）时严格按该集合监控，省略或为 `null` 时自动取 `lineup_cells` 中紫卡本体（`40..47`，对应 `SEED_GATLINGPEA` 至 `SEED_COBCANNON`） |

判定与执行规则如下：

- 仅当受监控格上的主植物本体（`layer == "core"`）在原生帧移除时触发早停。南瓜壳（`APUMPKIN`）、空莲叶（`ALILY_PAD`）、空花盆（`AFLOWER_POT`）与一次性操作卡及咖啡豆均不触发早停。香蒲（`ACATTAIL = 43`）作为单对象紫卡直接按本体判定。
- 脚本执行阶段（`Pass::Script`）主动铲除或替换植物记录为 `script_removed`，不触发早停。
- 蹦极抓取依据 `Lawn/Plant.h` 的 `PlantOnBungeeState` 区分：`1`（`GETTING_GRABBED_BY_BUNGEE`）仍可被冰或伞救回，不判定损失与早停；仅 `2`（`RISING_WITH_BUNGEE`）或对象失效、被压扁、血量 `<= 0` 时判定损失。
- `BeforeTick` 检出受监控本体损失时，先记录 `anomaly` 与 `CoreLossInfo` 并调用 `Capture()` 抓取现场像素。随后 `AfterTick` 在 `telemetry::After` 之后检测到 `fail_on_core_loss && CoreLossTriggered()` 时，记录 `loss_reason = "core_lost"` 并等待 1 帧（让下一帧 `BeforeTick` 写满终止异常的 `post_zombies` 快照），随后调用 `FinishRound()` 刷盘、等待后台截图收尾（不再重复拍第二张图），再经 `ForceBackToMain()` 退回主菜单并输出 `session_end`。

## JSONL 读取约定

每行独立 UTF-8 JSON，逐行刷新。`round_start` 保留 `cob_count`（存活炮数）与 `cobs_reset`（实际清零数）。`cobs_reset_executed` 表示是否执行扫描，即使清零数为零也可能为 `true`。`cobs_reset_reason` 记录上表中的决策原因，`cobs_reset_skipped` 记录扫描时保守跳过的炮数。未执行时两项操作计数均为零。

`round_end` 与 `session_end` 在战败（`result == "loss"`）时新增 `loss_reason` 与 `loss_detail` 字段，非战败省略：

- `loss_reason`：`"core_lost"`（核心损坏早停）或 `"brains_eaten"`（僵尸进房）。
- `loss_detail`：`core_lost` 时为对象 `{wave, clock, row, col, plant_type, cause, attacker_type, attacker_wave, attacker_x}`，无攻击者时攻击者三项为 `null`；`brains_eaten` 时为 `null`。

新事件共有 `event, round_index, wave, clock`。时钟单位为 cs，行列从 1 起，波前 `wave=0`。快照合并与后台截图可能延迟落盘，离线按 `(round_index, clock)` 稳定排序。对象 ID 为含代次的无符号 32 位整数，操作按 `(round_index, op_id)` 关联。

| 事件 | 字段与语义 |
| :--- | :--- |
| `op_placed`、`op_impact` 的 `kind=cob` | `op_id, cob_id, row, col, target_x, target_y, target_row, target_col`。生效另含 `projectile_id`。坐标是点击像素，列为像素反算值，行采用棋盘换算。按炮口、目标和弹体 ID 关联，下降后消失视作落地。 |
| `op_placed` 的 `kind=plant / script_removed` | `op_id, plant_id, type, row, col, imitater`。基线已有的操作植物带 `baseline=true`。模仿者使用目标类型，变身沿用操作号。铲除或替换产生独立操作，原植物已有操作号时附 `parent_op_id`。 |
| `op_impact` 的 `kind=special / squished_special / squash / wakeup` | `op_id, plant_id, type, row, col`。咖啡豆唤醒另含 `woken_plant_id`，蘑菇后续生效的 `parent_op_id` 指向咖啡豆。清醒灰烬受压会直接消失，提前生效由倒计时、消失与攻击范围推断。 |
| `wave_refresh` | `wave` 为新波，`previous_wave, actual_len_cs` 描述刚结束的波，首波记录波前时长。`trigger_mode=hp_threshold / timeout / script_forced`，`trigger_clock` 记录原生跳到 200、自然降到 200 或脚本修改时刻，未观察到时取刷新时钟。资源为 `sun, cob_cds:[[cob_id,row,col,cd_cs]], card_cds:{AvZ卡号字符串:cd_cs}, stored_ice_cells:[[row,col]], zombies`。 |
| `anomaly` 的 `kind=plant_lost / plant_damaged` | `plant_id, type, row, col, layer, hp, cause, confidence, attacker_type, attacker_wave, attacker_x, zombies`。层为 `core / armor / support`，损失时 HP 取最后存活值。伤害另含 `damage, first_clock, last_clock`，超过合并窗未继续受伤、回血、移除或轮末时结算。原因有 `bungee / crushed / eating / hammer / drive_over / unknown`。蹦极仅在 `BungeeState() == 2` 时判定损失且置信度为 `high`，同行攻击区推断为 `low`，未知为 `unknown` 且攻击者三字段为 `null`。 |
| `anomaly` 的 `kind=avz_warn / avz_error` | `message` 立即写出。当前战斗帧已有采样时附 `zombies`。 |
| `extra_probe` | `wave, rel_t, label, zombies`，波次按探针配置。 |
| `incident_capture` | `incident_id, incident_clock, capture_clock, bmp_path, width, height, ok, error`。文件名为 `r<round>_w<wave>_c<clock>.bmp`。成功时 `error` 为空字符串。 |
| `checkpoint` | `round_index, wave, file, game_clock, sun, cob_count`。文件名为 `r<round>_w<wave>.dat`，由上层运行器按 `checkpoint_mode` 决定是否归档并生成 `manifest.json`。 |

`zombies`、`pre_zombies`、`post_zombies` 均为紧凑数组，每只按 `[id,row,type,hp,max_hp,x,from_wave,phase,flags,one_hp,one_max_hp,two_hp,two_max_hp]` 排列。三对血量分别表示本体、一类防具（头盔）、二类防具（盾）的当前值和最大值。离线聚类与伤害统计使用本体加一类防具，二类盾单列。历史 10 元组末项 `armor_hp` 无法拆分，按一类防具处理，新增三项补零。

非负出生波加一，负值原样保留。标志位依次为减速 1、冻结 2、啃食 4、升起 8、巨人投掷 16、碾压 32、魅惑 64。上游无独立的存活僵尸受压标志，小推车死亡状态已被存活过滤，32 保留为零。

按 `(round_index, snapshot_id)` 查找前后快照。每组首行携带 `pre_clock, post_clock, pre_zombies, post_zombies`，其余行只引用同一编号。缺帧用时钟 -1 和数组 null，空场用 []。生效事件以组内首个时钟为起点，在 `merge_window_cs` 内共用首次生效前 1 cs 与末次生效后 1 cs 的快照，设为 0 仅合并同帧。刷新、植物异常和探针另按同帧共用前后快照。日志与布置、截图事件不等待未来帧。

## 离线测试

### 脚手架离线帧测试

`harness/tests/frames.cpp` 使用 AvZ 的真实结构访问器和合成内存，不启动游戏，覆盖跨轮决策、炮状态与计数守恒、同轮幂等、双点观测、操作关联、快照合并、紫卡默认早停、南瓜壳与莲叶花盆过滤、脚本主动铲炮过滤、蹦极状态 `1/2` 判定、自定义 `fail_fast_cells`、跨轮滚动存档淘汰、空文件写盘保护与 `LoadRunConfig` 解析。用 Python `subprocess.run` 调用上述 i686 编译器，传入 `-std=c++20 -m32 -fexperimental-library -static -Wall -O2 -Icpp/harness/tests -I<avz>/inc cpp/harness/tests/frames.cpp cpp/harness/telemetry.cpp cpp/harness/incident.cpp -lgdi32 -luser32 -o <临时目录>/frames.exe` 后运行产物。测试专用头目录只用于此目标。生产构建由 `builder.py` 自动收集 `cpp/harness/` 顶层所有 `.cpp`。

### 零宏原语离线测试与真实头预检

- **行为级离线测试**：`ext/tests/offline.cpp` 配合 `ext/tests/avz.h` 桩头文件覆盖 `Scenes`、`Queries`、`CleanupGuards`、`CleanupTiming`、`CleanupAim`、`Reserves`、`Planting`、`Fodder`、`Repair`、`Replace` 共 10 组用例，断言 `sizeof(void*) == 4`，通过时输出 `PASS: 10 offline groups (i686)`。调用 i686 编译器时须保持 `-Icpp/ext/tests` 位于 `-Icpp/ext` 之前：`-m32 -std=c++20 -O2 -Wall -Wextra -static -Icpp/ext/tests -Icpp/ext cpp/ext/tests/offline.cpp -o <临时目录>/avz_auto_offline.exe`。
- **真实头文件语法预检**：`ext/tests/real_headers.cpp` 基于真实 `AvZ2` 头文件执行零产物编译检查：`-m32 -std=c++20 -fexperimental-library -fsyntax-only -Wall -Wextra -I<avz>/inc -Icpp/ext cpp/ext/tests/real_headers.cpp`。

## 上游代码与偏移溯源

`cpp/harness/`、`cpp/injector/` 与 `cpp/ext/avz_auto/` 使用的内存偏移、原生函数调用约定与机制均核对自以下上游开源仓库，不引入未经核验的偏移常量：

| 上游仓库 | 许可证 | 借鉴或核验内容 | 对应文件 |
| :--- | :--- | :--- | :--- |
| `external/AsmVsZombies` | GPL-3.0 | 静态链接框架、`AOrdered*Hook` 有序钩子、`AEnterGame`/`AReloadMode`/`ASetGameSpeed`/`ASetZombies`/`AAsm::RemovePlant`/`AAsm::CollectItem`、`APvzBase`/`AMainObject`/`APlant`/`AZombie` 结构偏移、`0x4140c5 == 0x0019b337` 版本签名、`0x452cb0` 与 `0x44feb0` 调用约定 | `CMakeLists.txt`、`inc/avz_{state_hook,script,memory,asm,pvz_struct,smart}.h`、`src/avz_{script,asm,cob_manager}.cpp`、`tools/injector/src/injector.cpp` |
| `external/pvztoolkit` | GPL-3.0 | `SetLineup` 分层布阵顺序（清场→睡莲/花盆→主植物/唤醒/催熟→南瓜→咖啡豆→墓碑→梯子）、`1.0.0.1051 EN` 原生函数地址（`0x40d120`、`0x466b80`、`0x426620`、`0x408f40`、`0x44d000`、`0x45e860`）、`may_sleep[48]` 掩码、后台运行补丁（`0x0054eba8`: `0x2e74` ↔ `0x00eb`） | `src/data.cpp`（`L417-605`）、`src/pvz.cpp`（`L101, 984-1035, 1199-1253, 1602, 1769, 2108-2180, 2542-2548`）、`inc/lineup.h`（`L27-32`） |
| `external/PlantsVsZombies-decompilation` | 许可效力存疑（上游 `LICENSE.txt` 为未填写权利人的 MIT 模板；仅核对事实性符号与偏移） | `LawnApp::mTitleScreen`（`+0x76c`）、`mLoadingZombiesThreadCompleted`（`+0x800`）、`mBoardResult`（`+0x888`）、`TitleScreen::mLoadingThreadComplete`（`+0xa1`）、`STATE_COBCANNON_READY`（`37`）、`DoBackToMain`/`LoadingCompleted`/`ImitaterMorph`/`UpdateFrames` 行为核验 | `LawnApp.h`（`L59, 75, 104`）、`LawnApp.cpp`（`L643, 1585, 1765-1775`）、`Lawn/Widget/TitleScreen.{h,cpp}`、`Lawn/Plant.cpp`（`L1697, 4448`）、`ConstEnums.h`（`L103-109`） |
| `external/AsmVsZombies` | GPL-3.0 | 钩子顺序、日志器、对象 ID 与存活、棋盘计时、窗口句柄、卡片及炮 CD、格点坐标 | `inc/avz_{pvz_struct,iterator,types,logger,state_hook}.h`、`src/avz_script.cpp:38-51,149-169,195-215`、`src/avz_logger.cpp:4-35,197-203`、`src/avz_time_queue.cpp:99-132,242-255`、`src/avz_memory.cpp:440-458`、`src/avz_card.cpp:250-261`、`src/avz_click.cpp:46-53` |
| `external/PlantsVsZombies-decompilation` | 仅核对事实 | 代次与槽位、刷新、坐标、炮弹初始位置与落地、特殊植物倒计时和变身 | `Sexy.TodLib/DataArray.h:11-12,83-84,117,142`、`GameConstants.h:17-18`、`ConstEnums.h:788`、`Lawn/Board.cpp:48-50,5403-5513,9013-9078`、`Lawn/GameObject.h:14-22`、`Lawn/Plant.h:20-71,155-188`（目标 +0x80/84、模仿 +0x138）、`Lawn/Plant.cpp:1542-1550,2337-2351,2547-2607,4337-4456,4505-4514,4693-4705,4803-4812`、`Lawn/Projectile.h:30-35,50-51`（X +0x30、Z 速度 +0x44）、`Lawn/Projectile.cpp:497-615` |
| `external/PlantsVsZombies-decompilation` | 仅核对事实 | `mBodyHealth/mBodyMaxHealth` +0xC8/+0xCC、`mHelmHealth/mHelmMaxHealth` +0xD0/+0xD4、`mShieldHealth/mShieldMaxHealth` +0xDC/+0xE0 | `Lawn/Zombie.h:131-140`，当前值对应 `external/AsmVsZombies/inc/avz_pvz_struct.h` 的 `Hp()/OneHp()/TwoHp()` |
| `external/PlantsVsZombies-decompilation` | 仅核对事实 | 僵尸状态、魅惑 +0xb8、攻击区宽 +0xa4、蹦极目标 +0x128、植物受击范围 | `ConstEnums.h:1216-1289`、`Lawn/Zombie.h:118-153`、`Lawn/Zombie.cpp:1168-1176,2048-2063,4136-4139,6336-6352,6472-6487,8278-8299`、`Lawn/Plant.cpp:5179-5201` |
| `external/AsmVsZombies`（`aa6be526`） | GPL-3.0 | `ext/avz_auto` 屋顶飞行时间查表与 `387` cs 预约、`GetRecoverList`、`AGetCobRecoverTime`（装填 `35/36`、就绪 `37`、发射 `38`）、协程与 `ATickRunner`、`APlant::Id`、`AGetSeedIndex`/`ARemovePlant`/`_CardWithoutCheck`/`EraseFromList`/`AutoSetList` | `inc/avz_{cob_manager,coroutine,tick_runner,pvz_struct,iterator}.h`、`src/avz_{cob_manager,memory,card,smart}.cpp` |
| `external/PlantsVsZombies-decompilation`（`325b2229`） | 仅核对事实 | `ext/avz_auto` 爆炸几何与判定、载体与水路/屋顶禁种规则、矿工受击/行走状态（`36..38`）、玉米炮/香蒲 `PlantingRequirementsMet` | `ConstEnums.h`、`Lawn/Projectile.cpp:499-508,611-613`、`Lawn/Board.cpp:9099-9152,9713-9735`、`Lawn/Plant.cpp` |

## 开源许可说明

本仓库整体（含本子目录与 Python 核心代码）遵循 `GPL-3.0-only` 协议，许可全文见仓库根目录 `LICENSE`，本目录的 `LICENSE` 为其副本；PVZ 中文 Wiki 原始语料（本地准备，不随仓库分发）保持 CC BY-SA 4.0 协议。

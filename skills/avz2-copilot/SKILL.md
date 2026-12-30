---
name: avz2-copilot
description: >-
  Assists humans designing `.pvzt` effect-time wave plans, inspecting
  coarse-to-fine analytical HP chunks, generating and reviewing pure AvZ2 C++20
  scripts, and live-testing Plants vs. Zombies Survival Endless strategies using
  AgentsVsZombies (`avz-agent` / `python -m agents_vs_zombies`). Use when the
  user asks to write or convert `.pvzt` plans, validate rhythms with
  `check-plan`, generate script skeletons with `gen-script`, audit or debug
  AvZ2 C++ scripts with `check-script`, or prepare live-test `pwsh` commands.
---

# AvZ2 辅助编程技能

本技能用于辅助开发者在 IDE 内完成 **AgentsVsZombies** 的「`.pvzt` 轨道计划 → 先大后小推演校验 → 纯净 `AvZ2` C++20 骨架生成 → 静态与编译核验 → 真机跑局」闭环。全篇坐标统一采用 **1 起 `(row, col)`**；涉及 0 起底层接口参数时单独注明。

安装本项目后，以下命令均可直接用 `avz-agent`（或 `python -m agents_vs_zombies`）调用。

## 开工速查与低上下文检索路由

新会话接手阵型设计、调波或写脚本时，按「总纲 → 点查 → 定点精读」三级路由按需拉取信息，**严禁一上来通读整篇 `docs/knowledge/`**：

```powershell
# 1. 开工首条必跑：80 行掌握核心机制硬红线、工具路由与分主题查表索引
avz-agent brief

# 2. 点查实体/常量/专题（支持中文、别名、数字常量、字段筛选与 --json）
avz-agent ref 红眼 3475
avz-agent ref giga:hp+speed sunflower -f sun
avz-agent ref --topic giants_and_imp

# 3. 理论机制定点精读：先查精确行号区间，再按 L{start}-L{end} 局部读文档
avz-agent ref --doc 轨道
avz-agent ref --doc

# 4. 原子计算：禁止心算位移、落点覆盖与屋顶/泳池炮飞时刻
avz-agent calc hp-chunk giga 550 --snow --ice 200 600 --aim 8.2 --ash 1
avz-agent calc cob --scene RE --tail 5 --aim 6.25 --hit 550

# 5. AvZ2 与 avz_auto 零宏原语速查
avz-agent avz help
avz-agent avz template avz-auto-cleanup
avz-agent avz api avz_auto
```

## 职责边界

协作遵循「人类主导设计、智能体协同落实」原则。

### 人类主导范围

- 阵型选择与阵型码定稿
- 节奏结构与轨道设计（例如 `P5-750`、`ch4`、`PPDD`、`I-PPDD`）
- 炮落点、存冰格、垫材格与临时功能格坐标
- 特殊波次与有红无红等战术分支取舍

### 智能体禁用行为

- 未经用户确认，不得擅自推翻或重写既有节奏与轨道结构
- 严禁「拆东墙补西墙」式盲修脚本，例如凭猜测改动炮时、删减核冰分支或塞入未约定的动态垫材
- 严禁跳过 L0/L1（节奏炮表核验与时序/落点微调）直接向脚本堆叠等炮协程、临时解冻分支或重复遍历函数
- 遇到时序冲突、漏炸或真机异常时，先说明根因、所属层级（L0–L3）与可选修改方案，待用户拍板后再改代码
- 不得直接向用户倾倒 `check-plan --json` 或 `check-script --json` 的原始 JSON 文本
- 新建计划优先编写 `.pvzt` 而非冗长 JSON；排查推演细节必须先看默认中文摘要，再按锁定波次调用 `--waves` 局部钻取，避免无意义拉取全量 `--detail`

### 智能体负责范围

- 将用户的节奏意图整理为紧凑 `.pvzt` 效果轴计划，执行离线推演并按「先大后小」原则解读风险
- 优先通过 `avz-agent gen-script` 将通过校验的计划转为纯净 `AvZ2` C++20 骨架，再按用户确认补全动态协程与分支
- 编写或改动代码前，核对 `docs/knowledge/05-tactics-to-avz2-cookbook.md` 与 `external/AsmVsZombies/inc/` 中的真实 API 签名
- 执行确定性离线校验命令（`analyze`、`check-plan`、`check-script`），以简明中文汇总发现
- 交付可直接复制执行的 `pwsh` 真机运行命令，配合战报与血量块反馈迭代脚本

## 中英术语与符号防歧义约定

LLM 使用英文 CoT 推理、编写 `.pvzt` 计划或生成 `AvZ2` 代码时，须遵守以下硬锚定（完整四向对照见 [docs/knowledge/00-glossary.md](../../docs/knowledge/00-glossary.md)）：

- **单字母算子覆盖（禁用旧英文休闲缩写）**：`P` = 玉米炮（`ACOB_CANNON`），`A` = 樱桃（`ACHERRY_BOMB`），`A'`/`J` = 辣椒（`AJALAPENO`），`N` = 毁灭菇（`ADOOM_SHROOM`），`I` = 寒冰菇（`AICE_SHROOM`），`D` = 延迟/拦截炮（绝非 Doom），`C`/`c` = 垫材（绝非 Cherry）。
- **轨道记法与 `.pvzt` 词法隔离**：轨道理论中的窝瓜 `a` 在 `.pvzt` 写 `W` 或 `C:squash`；复制核/冰 `N'`/`I'` 在 `.pvzt` 头部通过 `slots: doom=2` / `slots: ice=2` 声明；白昼存冰唤醒用 `I*`（现种冰用 `I`）；收尾补炮用 `E`/`EE`；铲除用 `X`。
- **实体四向锚点**：`红眼巨人` = `AGIGA_GARGANTUAR`（`giga`，6000 HP），`白眼巨人` = `AGARGANTUAR`（`garg`，3000 HP），`小鬼` = `AIMP`（`imp`），`冰车` = `AZOMBONI`（`zomboni`），`舞王` = `ADANCING_ZOMBIE`（`dancing`），`伴舞` = `ABACKUP_DANCER`（`backup`），`海豚` = `ADOLPHIN_RIDER_ZOMBIE`（`dolphin`），`橄榄球` = `AFOOTBALL_ZOMBIE`（`football`），`矿工` = `ADIGGER_ZOMBIE`（`digger`），`撑杆` = `APOLE_VAULTING_ZOMBIE`（`pole`）。离线推演态血量块用英文 slug，真机战报用中文名。
- **高危工程锚点**：**垫材统一译 `Fodder`（禁译 `Pad`，防与 `Lily Pad` 混淆）**；**炮尾坐标统一取 1 起左侧格（`Cob tail`）**；**推演态 / 实测态血量块对应 `Analytical / Runtime HP Chunk`**。
- **节奏与核心 `cs` 常量锁死**：优先展开每波序列与波长（`D4`–`D6` 对应旧称 `ch4`–`ch6`，`N` 系对应 `Cxu`）；炮装填 `3475 cs`，陆飞 `373–376 cs`，水飞 `378 cs`，屋顶 `359–392 cs`，最短波长 `601 cs`，刷新判定 `>= 401 cs` + `200 cs` 倒计时（`L-200`），`ICE3` 精确 `+106 cs`（减速 `+211 cs`），单帧结算顺序「植物 → 僵尸 → 子弹」。

## 三层脚本架构与四阶迭代纪律

编写与迭代纯净 `AvZ2` 策略脚本时，必须保持「精简主循环 + 独立特波 + 只读遍历」三层解耦（完整可复用 C++20 模板见 [docs/knowledge/05-tactics-to-avz2-cookbook.md](../../docs/knowledge/05-tactics-to-avz2-cookbook.md) §1.4），避免多轮自迭代导致代码膨胀与次生故障。

### 脚本三层分区约定

| 分层 | 职责边界 | 强制约束 |
| :--- | :--- | :--- |
| **Layer 1 · 参数表与精简主循环** | 集中声明波长、激活时刻、空炸偏移与落点常量（`constexpr` / 参数结构体），并以固定时序注册常规波（如 `w3–w8`、`w11–w18`） | **零僵尸遍历、零等炮协程**，与 `.pvzt` 常规波严格一一对应；调参仅改参数表 |
| **Layer 2 · 特波与分支隔离区** | 承载非周期波（`w1`、`w9`/`w19`、`w10`、`w20`）及出怪分支（如「有巨人 / 无巨人」分流） | 显式注明波间炮表边界（例如 `w9` 结束时须保留的 `w10` 就绪炮数），禁止向主循环回灌状态或覆写常规波调度 |
| **Layer 3 · 只读遍历谓词与单一状态机** | 优先复用 `#include <avz_auto/...>` 零宏原语（`threat_query.hpp`、`smart_cleanup.hpp`、`safe_plant.hpp`、`smart_fodder.hpp`、`auto_repair.hpp`），或维护单一无状态查询与单入口状态机 | 禁止在多处复制 `aAliveZombieFilter` 导致过滤口径漂移；同一职责（如关底收尾）禁止并存多个竞争计时器或叠发协程 |

### 四阶修复升级梯（L0 → L3）

真机战报或推演暴露异常时，必须按以下顺序由低到高排查并呈报方案；**跨级提出更高阶改动前，须明确说明低阶为何物理无解**：

1. **L0 · 节奏与炮表守恒**：先回 `.pvzt` 执行 `check-plan`，核对炮复用余量、存冰收支与卡槽 CD 守恒。**上游波次物理欠炮或存冰赤字，必须在源头波次修正，严禁在下游波插入等炮协程兜底。**
2. **L1 · 时序与落点微调**：仅修改 Layer 1 参数表的生效时刻（如 `±10..30 cs`）、落点列（`±0.1..0.5` 列）或主循环波长，**零新增分支、零新增协程**。
3. **L2 · 特波结构调整**：仅当异常属于 `w1`、`w9`/`w19`、`w10`、`w20` 或特定出怪组合的固有边界时，调整 Layer 2 特波函数。
4. **L3 · 遍历谓词与兜底逻辑**：仅当场景存在无法由固定时序覆盖的随机分布（如残怪收尾、按需垫材、冷却期换炮）时，更新 Layer 3 统一查询谓词或单状态机参数。

> [!IMPORTANT]
> **回滚与重构门禁**：针对同一波次或同一症状连续追加 **2 次** 补丁仍未收敛，或 `check-script` 触发 P2 膨胀预警（重复遍历 / 过多协程 / 等炮协程 / 有效代码超长）时，必须暂停追加补丁，先执行回滚并退回 L0/L1 重新审视根因，或按三层分区完成重构后再继续验证。

## 标准五步协作流

### 1. 确认阵型码与节奏意图

首先确认阵型码并执行静态体检：

```powershell
avz-agent analyze <CODE>
```

需要直观核对 `6x9` 或 `5x9` 棋盘分布时，执行 `avz-agent lineup decode <CODE>`。与用户逐项对齐以下信息后再进入下一步：

- 场地类型（`PE`、`DE`、`NE`、`FE`、`RE`、`ME`）与炮尾坐标集合
- 全篇 1 起 `(row, col)` 目标落点、存冰格与功能格
- 常规波节奏、旗帜波（`w10`、`w20`）处理与 `w9`/`w19` 收尾策略
- 是否存在按出怪动态切换的分支（例如有巨人与无巨人双分支）

### 2. 编写 `.pvzt` 计划并执行「先大后小」离线推演

优先使用紧凑 `.pvzt` 格式起草效果轴计划（完整指南见 `docs/pvzt-guide.md`，样例见 `examples/pe10.pvzt` 与 `examples/pe24.pvzt`）；若已有旧版 JSON 计划，可用 `avz-agent plan convert <plan.json>` 无损转换。

按「先大后小」顺序执行离线验算：

```powershell
# 第一步（大面）：默认中文摘要（约 1 KB），先定 P0 硬伤与 P1 异常波次范围
avz-agent check-plan <plan.pvzt>

# 第二步（中距）：仅对摘要锁定的异常波次查看推演态血量块（HP Chunk）
avz-agent check-plan <plan.pvzt> --waves 9,19,20

# 第三步（微观，按需）：核对单波原始坐标或取消静态后场覆盖过滤
avz-agent check-plan <plan.pvzt> --waves 9 --no-filter
avz-agent check-plan <plan.pvzt> --detail --waves 9
```

- 重点核查炮复用冷却余量、卡槽 CD 碰撞、跨波巨人残血与旗帜波刷新偏移
- 退出码 `0` 仅表示无 P0 硬伤，不代表零漏炸风险；P1 项须结合推演态血量块与用户逐一确认

**`.pvzt` 编写速查**

完整语法、模板与易错项见 [docs/pvzt-guide.md](../../docs/pvzt-guide.md)，编写时紧盯五条核心提醒：

- **效果轴与 1 起坐标**：时刻一律写刷新后的生效时刻（`0 <= t <= len`），不手减飞行或唤醒提前量；行号串逐位展开，`@` 可省。
- **存冰与夜场区分**：白昼唤醒存冰写 `I*`/`CORAL*`，现种冰写 `I`/`CORAL`；夜场禁用 `I*`/`CORAL*`。
- **垫材与收尾词法**：默认垫材 `C`/`c`（`puff`），窝瓜写 `W` 或 `C:squash`，`!` 标示条件主动垫材，`T1~T2` 自动生成定时铲除；收尾补炮写 `E`/`EE`（支持 `[目标]`）。
- **多槽与铲除**：头部 `slots: puff=2 ice=2` 声明模仿者或双槽；铲除写 `X` 或 `X:<卡名>`。
- **串联语法**：`;` 等同换行，`&` 同刻沿用前项时刻，`+N` 相对同波上一操作偏移 `N cs`。

### 3. 生成纯净 AvZ2 骨架并补全动态逻辑

计划通过 `check-plan`（无 P0 硬伤）后，优先用 `gen-script` 单向生成原生 `AvZ2` C++20 骨架（自动产出 `kCobs`、选卡清单、效果轴提前量换算、非阻塞 `SafeFire`、水路/屋顶载体检查与收尾保护）：

```powershell
avz-agent gen-script <plan.pvzt> --output scripts/<name>.cpp
```

随后按用户确认的策略，遵循上方「三层脚本架构」在脚本对应分区补全动态逻辑（Layer 1 仅微调参数表、Layer 2 扩展特波与分支、Layer 3 集中维护统一只读查询与单状态机）。手工修改或扩展时严格遵守以下边界与防坑清单。

#### 运行底座解耦与 `avz_auto` 原语约束

- 仅包含 `#include <avz.h>`、仓库公共零宏原语 `#include <avz_auto/...>`（`builder.py` 与 `check-script` 已自动挂载 `-I cpp/ext`）及必要的标准库头文件（严禁引入 `<dsl/shorthand.h>` 或旧版 AvZ1 头文件）
- 无人值守脚本的出怪分流（`DetectZombieProfile`）、态势快照（`QueryThreats`）、残怪智能收尾（`SmartCleanup`，假定主循环已清特怪与满血巨人）、载体安全种植与铲除（`SafePlant` / `SafeRemove`）、常驻垫材（`SmartFodder`）与门控修补/冷却态换炮（`AutoRepair`）优先复用 `avz_auto`，避免反复手写易错长协程（用法见 `avz-agent avz api avz_auto`）
- 严禁调用 `AEnterGame(`、`ASetReloadMode(`、`ABackToMain(`、`ASetZombies(`、`ASetGameSpeed(`
- 严禁直接修改内存强制布阵；生命周期、出怪注入、倍速控制与遥测采集统一由运行底座负责

#### 高频 API 陷阱与红线

| 检查项 | 正确写法与约束 | 常见错误 |
| :--- | :--- | :--- |
| 选卡总数 | 单次 `ASelectCards({...})` 不超过 `10` 张 | 误传超过 `10` 张卡导致选卡异常 |
| 模仿者数量 | 单次 `ASelectCards({...})` 至多 `1` 张 `AM_*` 模仿者 | 同时携带 `2` 张模仿者导致启动失败 |
| 单类植物铲除 | 显式传 `ARemovePlant(r, c, std::vector<int>{TYPE})` | 裸传 `{TYPE}` 绑定 `int` 重载并触发兜底误铲护套或基底 |
| 空水格可种性 | 先判 `AGetPlantPtr(r, c, ALILY_PAD)`；无睡莲时先查 `AAsm::GetPlantRejectType(ALILY_PAD, r - 1, c - 1)` | 对空水格直接查询 `ADOOM_SHROOM` 等植物（恒返回拒绝） |
| 坐标与波次基准 | `ACard`/`ARemovePlant`/`aCobManager`/`ANowWave()` 用 1 起；`GetPlantRejectType`/`Row()`/`Col()`/`AtWave()`/`AGetCardIndex()` 用 0 起 | 混用 0 起与 1 起下标导致错格或错波 |
| 续档初始化位置 | 在 `AScript()` 顶层的 `ASelectCards(...)` 之后调用 `aCobManager.SetList(...)` 或 `aCobManager.AutoSetList()`，并按需启动 `aIceFiller.Start(...)`。若存冰器需等待入场，续档时应在 `ANowWave() > 1` 分支立即启动 | 仅连接到「第 1 波负时刻」`ATime(1, -599)`，导致 `--resume-save` 从 `w2` 起续档时跳过初始化 |
| 旗帜前波次收尾守卫 | `w9`、`w19` 收尾时，若 `ANowWave() != w` 或 `HugeWaveCountdown() > 0` 则退出 | 禁止用 `RefreshCountdown() <= 200` 判断切波。「等待清场」期间普通倒计时停在 `1`，会导致收尾提前退出 |
| 旗帜波樱桃守卫 | `w10` 智能樱桃须先判定 `ANowWave() == 10` | 提前刷新后误炸樱桃浪费卡片与阳光 |
| 关底矿工过滤 | 后场忧郁菇已覆盖时，收尾补炮判断须过滤 `ADIGGER_ZOMBIE` | 将后场可自清的矿工误判为需补炮目标 |
| 场地专属约束 | 夜间场地（`NE`、`FE`、`ME`）禁用 `aIceFiller.Start()`；屋顶（`RE`、`ME`）统一调用 `RoofFire`（提前 `387 cs` 预约） | 夜场调白昼存冰器报错，或屋顶用陆路 `Fire` 错算飞行时间 |
| AvZ1 旧接口隔离 | 仅使用 `AvZ2` 符号（`ATime(wave, time)`、`aCobManager`、`aIceFiller`、`aPlantFixer`、`ACard`、`ARemovePlant`） | 混入 `AvZ::`、`SetTime(`、`pao_operator`、`ice_filler`、`Card(`、`Shovel(` |

涉及具体战术写法（双态 `PPDD`、`AIce3`、临时伞、除雾互斥、冷却期活体换残血炮等）时，先检索 `docs/knowledge/05-tactics-to-avz2-cookbook.md`，并以 `external/AsmVsZombies/inc/` 头文件为准。

### 4. 执行脚本静态与语法校验

每次生成或修改脚本后，立即运行 `check-script`：

```powershell
avz-agent check-script scripts/<name>.cpp
```

- 默认依次执行纯 Python 静态红线检查与 32 位 `clang++` `-fsyntax-only` 语法检查
- 在未配置本机编译器的离线环境中，可临时追加 `--no-compile` 先完成静态检查
- 根据中文摘要逐项修复所有 P0 问题，直至退出码为 `0`（`P0 == 0`）后再交付真机运行
- 对 P1 告警（如空水格缺少睡莲检查）逐条核实并与用户确认是否需要修正
- 对 P2 膨胀预警（`repeated_zombie_scan`、`excessive_coroutines`、`cob_wait_coroutine`、`script_bloat`）优先评估是否应回退 L0/L1 调参或按三层分区收敛代码，不继续叠加补丁

### 5. 交付真机实测命令

通过 `check-script` 后，向用户提供可直接复制执行的 `pwsh` 命令：

```powershell
avz-agent run --script scripts/<name>.cpp --lineup <CODE> --rounds 3 --speed 3
```

- 倍速推荐 **`3` 至 `5`**（对应 `3×`–`5×` 稳定区间）；明确提醒**不要使用 `8`**（长时间多轮压测易出现帧调度与状态同步不稳定）
- 若用户尚未配置本机外部路径，提示先参照 `config/local.example.toml` 创建 `config/local.toml`，再执行 `avz-agent doctor` 核验环境
- 实测出现战败、漏炸或刷新异常时，须先按 `battle_report.md` 标注的行号区间（`L{start}-L{end}`）读取 `hp_chunks.md` 中对应的血量块明细，再结合事故截图（`incidents/*.png`）归因。不得跳过血量块明细，凭猜测修改脚本。
- 实测结果偏离预期时，回到步骤 2 或步骤 3 给出可选方案，经用户确认后再继续修改
- 默认开启 `checkpoint_mode = "on_loss"` 与 `checkpoint_window = 5`，战败时自动在 `runs/<ts>/checkpoints/` 归档最近 5 波快照并在战报末尾生成复现命令；修改脚本后可直接用 `--resume-save <path.dat>` 跳过前序波次并继续向后验证多轮稳定性：
  - 需复现第 `W` 波的**负时刻预判操作**或跨波节奏时，选用第 `W-1` 或 `W-2` 波快照；
  - 需锁定第 `W` 波已刷出的僵尸分布并调试正时刻应急操作时，直接选用第 `W` 波快照。

## 相关技能协同

本技能聚焦「`.pvzt` 计划编排 → 离线推演 → `AvZ2` C++20 策略脚本写作与静态门禁」。其余环节可按需协同仓库内的互补技能：

- **理论速通、机制查表与阵型分析**：`skills/pvz-endless-theory/SKILL.md`
- **环境配置、四组合真机压测、`--resume-save` 续档与战报复盘**：`skills/avz-live-runner/SKILL.md`

## 仓库参考资料

| 资料路径 | 用途说明 |
| :--- | :--- |
| `docs/knowledge/00-glossary.md` | 中英术语、`.pvzt`/IR 词法与 `AvZ2` 符号四向对照词典 |
| `docs/pvzt-guide.md` | `.pvzt` 紧凑轨道速查语法、模板、防坑对照与 CLI 闭环 |
| `docs/check-plan.md` | `check-plan` 物理推演口径、推演态血量块与 `gen-script` 详细规范 |
| `docs/knowledge/05-tactics-to-avz2-cookbook.md` | 人类战术理念到 `AvZ2` 代码的确定性映射手册 |
| `docs/knowledge/01-entities-and-numbers.md` | 植物、僵尸与时序数值单一事实源 |
| `cpp/ext/avz_auto/` | 零宏纯 C++20 无人值守原语库（`threat_query`、`smart_cleanup`、`safe_plant`、`smart_fodder`、`auto_repair`、`all`） |
| `external/AsmVsZombies/inc/` | 官方 `AvZ2` 头文件与准确 API 签名 |
| `examples/pe10.pvzt`、`examples/pe24.pvzt` | `.pvzt` 离线波次计划标准样例（同目录附等价 `.json`） |
| `scripts/pe10_classic_pure.cpp`、`scripts/pe24_pure.cpp` | 通过真机验证的纯净 `AvZ2` 策略脚本范本 |
| `config/local.example.toml` | 本机编译器与游戏路径配置模板 |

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
- 遇到时序冲突、漏炸或真机异常时，先说明根因与可选修改方案，待用户拍板后再改代码
- 不得直接向用户倾倒 `check-plan --json` 或 `check-script --json` 的原始 JSON 文本
- 新建计划优先编写 `.pvzt` 而非冗长 JSON；排查推演细节必须先看默认中文摘要，再按锁定波次调用 `--waves` 局部钻取，避免无意义拉取全量 `--detail`

### 智能体负责范围

- 将用户的节奏意图整理为紧凑 `.pvzt` 效果轴计划，执行离线推演并按「先大后小」原则解读风险
- 优先通过 `avz-agent gen-script` 将通过校验的计划转为纯净 `AvZ2` C++20 骨架，再按用户确认补全动态协程与分支
- 编写或改动代码前，核对 `docs/knowledge/05-tactics-to-avz2-cookbook.md` 与 `external/AsmVsZombies/inc/` 中的真实 API 签名
- 执行确定性离线校验命令（`analyze`、`check-plan`、`check-script`），以简明中文汇总发现
- 交付可直接复制执行的 `pwsh` 真机运行命令，配合战报与血量块反馈迭代脚本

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

# 第三步（微观，按需）：核对单波原始坐标或取消 M1 后场过滤
avz-agent check-plan <plan.pvzt> --waves 9 --no-filter
avz-agent check-plan <plan.pvzt> --detail --waves 9
```

- 重点核查炮复用冷却余量、卡槽 CD 碰撞、跨波巨人残血与旗帜波刷新偏移
- 退出码 `0` 仅表示无 P0 硬伤，不代表零漏炸风险；P1 项须结合推演态血量块与用户逐一确认

#### `.pvzt` 编写速查

- **效果轴与 1 起坐标**：时刻一律写本波刷新后的**生效时刻**（`0 <= t <= len`），不手减飞行或咖啡豆提前量；行号串按原序展开（`25` → 第 2、5 行，`2525` → 四炮），`@` 可省略。
- **头部字段**：`scene`、`lineup`、`len`（支持 `750` 或 `7.5s`）、`speed`、`sun`、`zombies`（空表写 `none`）、`slots`（如 `puff=2 ice=2`）、`repeat`。`#` 至行尾为注释。
- **波选择器**：`w1~8,11~18`、`w9,19 len 3000`、`w1~7%3,11~17%3`、`w1%4`、`w4~8 cycle`（块内用 `---` 或 `step` 分隔步骤）。
- **核心符号**：`P`/`PP`/`S`/`B`/`D`（炮击，双字母至少 2 行）、`E`/`EE`/`E[ADIGGER_ZOMBIE]`（收尾补炮）、`I`/`I*`（现种冰 / 白昼存冰唤醒，坐标可省）、`CORAL`/`CORAL*`/`CORAL:cob`（消珊瑚）、`A`/`N`/`J`（樱/核/辣）、`C`/`C:<卡名>`/`W`/`C!`（垫材，`!` 为条件垫材，`T1~T2` 自动生成定时铲除）、`X`/`X:<卡名>`（铲除）。
- **串联写法**：`;` 等同换行，`&` 表示同刻（右侧省略时刻时沿用前项起始时刻），`+N` 表示相对同波上一操作偏移 `N cs`。

### 3. 生成纯净 AvZ2 骨架并补全动态逻辑

计划通过 `check-plan`（无 P0 硬伤）后，优先用 `gen-script` 单向生成原生 `AvZ2` C++20 骨架（自动产出 `kCobs`、选卡清单、效果轴提前量换算、非阻塞 `SafeFire`、水路/屋顶载体检查与收尾保护）：

```powershell
avz-agent gen-script <plan.pvzt> --output scripts/<name>.cpp
```

随后按用户确认的策略，在脚本末尾 `// TODO:` 锚点处补全动态分支（如按出怪切换有红/无红、动态补冰、半血换炮等）。手工修改或扩展时严格遵守以下边界与防坑清单。

#### 运行底座解耦约束

- 仅包含 `#include <avz.h>` 及必要的标准库头文件（严禁引入 `<dsl/shorthand.h>` 或旧版 AvZ1 头文件）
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

### 5. 交付真机实测命令

通过 `check-script` 后，向用户提供可直接复制执行的 `pwsh` 命令：

```powershell
avz-agent run --script scripts/<name>.cpp --lineup <CODE> --rounds 3 --speed 3
```

- 倍速推荐 **`3` 至 `5`**（对应 `3×`–`5×` 稳定区间）；明确提醒**不要使用 `8`**（长时间多轮压测易出现帧调度与状态同步不稳定）
- 若用户尚未配置本机外部路径，提示先参照 `config/local.example.toml` 创建 `config/local.toml`，再执行 `avz-agent doctor` 核验环境
- 实测出现偏离或崩盘时，结合 `battle_report.md`、`hp_chunks.md` 与 `incidents/*.png` 定位根因，回到步骤 2 或步骤 3 给出可选方案，经用户确认后再继续修改

## 仓库参考资料

| 资料路径 | 用途说明 |
| :--- | :--- |
| `docs/pvzt-guide.md` | `.pvzt` 紧凑轨道速查语法、模板、防坑对照与 CLI 闭环 |
| `docs/check-plan.md` | `check-plan` 物理推演口径、推演态血量块与 `gen-script` 详细规范 |
| `docs/knowledge/05-tactics-to-avz2-cookbook.md` | 人类战术理念到 `AvZ2` 代码的确定性映射手册 |
| `docs/knowledge/01-entities-and-numbers.md` | 植物、僵尸与时序数值单一事实源 |
| `external/AsmVsZombies/inc/` | 官方 `AvZ2` 头文件与准确 API 签名 |
| `examples/pe10.pvzt`、`examples/pe24.pvzt` | `.pvzt` 离线波次计划标准样例（同目录附等价 `.json`） |
| `scripts/pe10_classic_pure.cpp`、`scripts/pe24_pure.cpp` | 通过真机验证的纯净 `AvZ2` 策略脚本范本 |
| `config/local.example.toml` | 本机编译器与游戏路径配置模板 |

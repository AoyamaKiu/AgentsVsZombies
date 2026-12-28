---
name: avz2-copilot
description: >-
  Assists humans writing, reviewing, checking, and live-testing pure AvZ2 C++20
  scripts for Plants vs. Zombies Survival Endless in an IDE using
  AgentsVsZombies (`python -m agents_vs_zombies`). Use when the user asks to
  translate a lineup rhythm into AvZ2 C++, audit or debug an AvZ2 script,
  validate a wave plan with `check-plan`, run `check-script`, or prepare a
  live-test `pwsh` command.
---

# AvZ2 辅助编程技能

本技能用于辅助开发者在 IDE（集成开发环境）内编写、审查、离线校验与真机测试 **AgentsVsZombies** 的纯净 `AvZ2` C++20 阵解脚本。全篇坐标统一采用 **1 起 `(row, col)`**；涉及 0 起底层接口参数时单独注明。

## 职责边界

协作遵循「人类主导设计、智能体协同落实」原则。

### 人类主导范围

- 阵型选择与阵型码定稿
- 节奏结构与轨道设计（例如 `P5-750`、`ch4`、`PPDD`、`I-PPDD`）
- 炮落点、垫材格与临时功能格坐标
- 特殊波次与有红无红等战术分支取舍

### 智能体禁用行为

- 未经用户确认，不得擅自推翻或重写既有节奏与轨道结构
- 严禁「拆东墙补西墙」式盲修脚本，例如凭猜测改动炮时、删减核冰分支或塞入未约定的动态垫材
- 遇到时序冲突、漏炸或真机异常时，先说明根因与可选修改方案，待用户拍板后再改代码
- 不得直接向用户倾倒 `check-plan --json` 或 `check-script --json` 的原始 JSON（JavaScript 对象表示法）

### 智能体负责范围

- 将用户的自然语言节奏意图翻译为纯净 `AvZ2` C++20 代码（仅引入 `#include <avz.h>`）
- 编写或改动前，核对 `docs/knowledge/05-tactics-to-avz2-cookbook.md` 与 `external/AsmVsZombies/inc/` 中的真实 API（应用程序编程接口）签名
- 执行确定性离线校验命令（`analyze`、`check-plan`、`check-script`），以简明中文汇总发现
- 交付可直接复制执行的 `pwsh` 真机运行命令，配合日志与反馈迭代脚本

## 标准五步协作流

### 1. 确认阵型码与节奏意图

首先确认阵型码并执行静态体检：

```powershell
python -m agents_vs_zombies analyze <CODE>
```

需要直观核对 `6x9` 或 `5x9` 棋盘分布时，可执行 `python -m agents_vs_zombies lineup decode <CODE>`。与用户逐项对齐以下信息后再进入下一步：

- 场地类型（`PE`、`DE`、`NE`、`FE`、`RE`、`ME`）与炮尾坐标集合
- 全篇 1 起 `(row, col)` 目标落点、存冰格与功能格
- 常规波节奏、旗帜波（`w10`、`w20`）处理与 `w9`/`w19` 收尾策略
- 是否存在按出怪动态切换的分支（例如有巨人与无巨人双分支）

### 2. 校验离线波次计划

编写复杂节奏或重构波次时，可先起草精炼的 `plan.json`（字段规范见 `docs/check-plan.md`，参考样例见 `examples/pe10.json` 与 `examples/pe24.json`），在写 C++ 前先执行离线验算：

```powershell
python -m agents_vs_zombies check-plan <plan.json>
```

- 默认输出按 `P0`、`P1`、`P2` 聚合的精炼中文摘要；仅在排查具体波次落点与时间轴时追加 `--detail`
- 重点核查炮复用冷却余量、卡槽 CD（冷却时间）碰撞、跨波巨人残血与旗帜波刷新偏移
- 向用户转述结论时使用简洁中文短句，指出冲突波次与调整选项，禁止直接粘贴原始 JSON 文本
- 退出码 `0` 仅表示无 `P0`，不代表零漏炸风险；`P1` 项须结合站位与移动区间与用户逐一确认

### 3. 编写纯净 AvZ2 脚本

在 `scripts/*.cpp` 中编写或修改纯净策略脚本，入口使用 `AScript()` 或 `ACoScript()`。脚本仅负责选卡、炮序、波次操作与动态响应，严格遵守以下边界与防坑清单。

#### 运行底座解耦约束

- 仅包含 `#include <avz.h>` 及必要的标准库头文件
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
| 场地专属约束 | 夜间场地（`NE`、`FE`、`ME`）禁用 `aIceFiller.Start()`；屋顶（`RE`、`ME`）统一调用 `RoofFire` / `RecoverRoofFire` | 夜场调白昼存冰器报错，或屋顶用陆路 `Fire` 错算飞行时间 |
| AvZ1 旧接口隔离 | 仅使用 `AvZ2` 符号（`ATime(wave, time)`、`aCobManager`、`aIceFiller`、`aPlantFixer`、`ACard`、`ARemovePlant`） | 混入 `AvZ::`、`SetTime(`、`pao_operator`、`ice_filler`、`Card(`、`Shovel(` |

涉及具体战术写法（双态 `PPDD`、`AIce3`、临时伞、除雾互斥、冷却期活体换残血炮等）时，先检索 `docs/knowledge/05-tactics-to-avz2-cookbook.md`，并以 `external/AsmVsZombies/inc/` 头文件为准。

### 4. 执行脚本静态与语法校验

每次编写或修改脚本后，立即运行 `check-script`：

```powershell
python -m agents_vs_zombies check-script scripts/<name>.cpp
```

- 默认依次执行纯 Python 静态红线检查与 32 位 `clang++` `-fsyntax-only` 语法检查
- 在未配置本机编译器的离线环境中，可临时追加 `--no-compile` 先完成静态检查
- 根据中文摘要逐项修复所有 `P0` 问题，直至退出码为 `0`（`P0 == 0`）后再交付真机运行
- 对 `P1` 告警（如空水格缺少睡莲检查）逐条核实并与用户确认是否需要修正

### 5. 交付真机实测命令

通过 `check-script` 后，向用户提供可直接复制执行的 `pwsh` 命令：

```powershell
python -m agents_vs_zombies run --script scripts/<name>.cpp --lineup <CODE> --rounds 3 --speed 3
```

- 倍速推荐 **`3` 至 `5`**（对应 `3×`–`5×` 稳定区间）；明确提醒**不要使用 `8`**（长时间多轮压测易出现帧调度与状态同步不稳定）
- 若用户尚未配置本机外部路径，提示先参照 `config/local.example.toml` 创建 `config/local.toml`，再执行 `python -m agents_vs_zombies doctor` 核验环境
- 实测出现偏离或崩盘时，根据用户提供的现象与日志定位问题，回到步骤 2 或步骤 3 给出可选方案，经用户确认后再继续修改

## 仓库参考资料

| 资料路径 | 用途说明 |
| :--- | :--- |
| `docs/knowledge/05-tactics-to-avz2-cookbook.md` | 人类战术理念到 `AvZ2` 代码的确定性映射手册 |
| `docs/knowledge/01-entities-and-numbers.md` | 植物、僵尸与时序数值单一事实源 |
| `docs/check-plan.md` | `check-plan` 计划 JSON 格式与告警口径说明 |
| `external/AsmVsZombies/inc/` | 官方 `AvZ2` 头文件与准确 API 签名 |
| `examples/pe10.json`、`examples/pe24.json` | 离线波次计划回归样例 |
| `scripts/pe10_classic_pure.cpp`、`scripts/pe24_pure.cpp` | 通过真机验证的纯净 `AvZ2` 策略脚本范本 |
| `config/local.example.toml` | 本机编译器与游戏路径配置模板 |

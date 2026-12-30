---
name: pvz-endless-theory
description: >-
  Rapid onboarding and low-context reference for Plants vs. Zombies Survival
  Endless mechanics, entity numbers, spawning/refresh rules, orbit and rhythm
  theory, lineup static analysis, and deterministic trajectory/flight
  calculations using AgentsVsZombies (`avz-agent`). Use when the user asks to
  learn PvZ endless theory, look up plant/zombie stats or mechanics, audit a
  lineup code with `analyze`, or compute cob flight and zombie positions with
  `calc` — without necessarily writing C++ scripts yet.
---

# 生存无尽理论速通与机制检索技能

本技能用于帮助编程智能体在低上下文占用下，快速掌握植物大战僵尸生存无尽（PvZ Survival Endless）的底层机制、轨道理论与阵型分析方法，并严格基于仓库单一事实源进行数值问答与计算。全篇坐标统一采用 **1 起 `(row, col)`**，时间单位为厘秒（`cs`），横向坐标单位为像素（`px`）。

## 核心纪律

- **严禁凭记忆编造数值**：任何植物阳光/冷却/伤害、僵尸血量/移速/判定盒、刷新倒计时、飞行时间或偏移常量，必须通过 `avz-agent` 查询或核对 `docs/knowledge/` 后再作答。
- **严禁整篇通读知识库**：单次任务不得直接全量读取整卷 `docs/knowledge/`；严格按「总纲 → 点查 → 行号定点精读 → 原子计算」四级路由按需拉取。
- **禁止心算复杂位移与炮飞**：涉及冰减速/冻结下的僵尸位移包络、玉米炮爆炸覆盖或屋顶阶梯飞行时间时，直接调用 `avz-agent calc`。

## 四级低上下文学习与检索路由

新会话首次接触 PvZ 无尽理论或阵型问答时，按以下顺序逐级下钻：

```powershell
# 第 1 级（必跑）：80 行总纲，掌握机制硬红线、工具路由与 9 组专题索引
avz-agent brief

# 第 2 级（点查）：查实体、数字常量、机制或专题，支持中文别名与字段裁剪
avz-agent ref 红眼 3475
avz-agent ref giga:hp+speed sunflower -f sun
avz-agent ref --topics
avz-agent ref --topic giants_and_imp

# 第 3 级（定点精读）：先检索章节精确行号区间，再只读对应的 L{start}-L{end}
avz-agent ref --doc 轨道
avz-agent ref --doc 刷新
avz-agent ref --doc

# 第 4 级（原子计算与阵型体检）：用确定性工具替代手算
avz-agent calc hp-chunk giga 550 --snow --ice 200 600 --aim 8.2 --ash 1
avz-agent calc cob --scene RE --tail 5 --aim 6.25 --hit 550
avz-agent analyze <LINEUP_CODE>
```

## 理论知识分阶速通路径

若用户希望从零梳理 PvZ 生存无尽理论，或智能体需要按主题补齐认知，按以下顺序通过 `avz-agent ref --doc <关键词>` 定位具体章节并局部阅读：

| 阶段 | 学习目标 | 推荐命令与资料入口 |
| :--- | :--- | :--- |
| 1. 术语与符号对齐 | 统一中英简称、单字母算子与 1 起坐标口径 | `avz-agent ref --doc 词典` / `docs/knowledge/00-glossary.md` |
| 2. 实体数值与判定盒 | 掌握植物冷却/生效延迟、僵尸血量/非匀速移速模型与攻防矩形 | `avz-agent ref --topic core_redlines`、`avz-agent ref --topic ash_and_cob`、`docs/knowledge/01-entities-and-numbers.md` |
| 3. 出怪、刷新与场地 | 理解刷新血量比例、最短波长 `601 cs`、旗帜预警 `750 cs` 与六大场地差异 | `avz-agent ref --topic rhythm_and_refresh`、`avz-agent ref --topic roof_and_pool`、`docs/knowledge/02-spawning-refresh-and-board.md` |
| 4. 轨道理论与节奏 | 掌握 `P` / `I` / `N` / `D` 算子、经典多炮节奏周期域（如 `ch4`/`ch5`/`ch6`）与存冰收支 | `avz-agent ref --doc 轨道`、`avz-agent help rhythm`、`docs/knowledge/03-orbit-and-rhythm-theory.md` |
| 5. 特怪反制与空间防御 | 掌握红白眼投鬼、舞王/伴舞、冰车、矿工、海豚、小丑与梯子南瓜防御 | `avz-agent ref --topic special_zombies`、`avz-agent ref --topic fodder_and_defense`、`docs/knowledge/04-endless-tactics-and-defense.md` |
| 6. 经典阵型剖析 | 对照具体无尽阵型理解节奏拆分、炮位与特波解法 | `avz-agent ref --doc 阵型`、`docs/knowledge/lineups/README.md` |

## 术语与符号防歧义约定

进行英文推理或中英混排解释时，必须严格锁死以下锚点（完整对照见 `docs/knowledge/00-glossary.md`）：

- **单字母算子**：`P` = 玉米炮，`A` = 樱桃，`A'`/`J` = 辣椒，`N` = 毁灭菇，`I` = 寒冰菇，`D` = 延迟/拦截炮（绝非 Doom），`C`/`c` = 垫材（绝非 Cherry）。
- **高频易错翻译**：垫材统一用 `Fodder`（禁用 `Pad`，防与睡莲 `Lily Pad` 混淆）；炮尾坐标统一取 1 起左侧格（`Cob tail`）。
- **核心硬常量**：最短波长 `601 cs`；普通刷新判定 `>= 401 cs` + `200 cs` 倒计时；玉米炮复用 `3475 cs`；非屋顶陆/水飞行 `373/378 cs`；屋顶实飞 `359–392 cs`（`AvZ2` `RoofFire` 统一 `387 cs`）；灰烬单次 `1800 HP`（无视一、二类饰品）；白眼/红眼本体 `3000/6000 HP`，严格半血以下且 `x > 400 px` 投掷小鬼。

## 阵型码剖析与离线计算工作流

当用户给出阵型码（RFC 1437 或旧版布阵串）或询问某一波的落点/拦截可行性时，按以下步骤输出结论：

1. **解码与静态体检**：
   ```powershell
   avz-agent lineup decode <CODE>
   avz-agent analyze <CODE>
   ```
   重点向用户提炼：场地类型、玉米炮数量与炮尾格、后场忧郁菇对矿工/小鬼/蹦极的覆盖盲区、冰车/橄榄球抗性以及自然输出（IO）等级。
2. **单波位移与覆盖验算**：
   ```powershell
   # 查红眼在冰减速与指定炮落点下的位置区间与残血状态
   avz-agent calc hp-chunk 红眼 550 --snow --ice 200 --aim 8.2 --ash 1

   # 查屋顶指定炮尾列与目标列下的精准飞行时间及建议发炮时刻
   avz-agent calc cob --scene RE --tail 5 --aim 6.25 --hit 550
   ```
3. **结论表达**：以精炼中文给出关键数值、安全余量与物理约束来源，不直接倾倒原始 JSON。

## 技能协同边界

- 当需求从「理论问答 / 阵型分析」推进到「编写 `.pvzt` 节奏计划或 `AvZ2` C++20 策略脚本」时，转交 **`avz2-copilot`**（`skills/avz2-copilot/SKILL.md`）。
- 当需求涉及「搭建本地运行环境、同步 `AsmVsZombies` 依赖、真机运行游戏或分析 `battle_report.md` / `hp_chunks.md`」时，转交 **`avz-live-runner`**（`skills/avz-live-runner/SKILL.md`）。

# 离线查询与计算指南

`avz-agent` 提供一组离线查询与计算子命令，覆盖机制速览、实体与专题查表、理论文档行号索引、血量块与炮飞试算、以及 `AvZ2` `C++20` 模板与接口检索。全部命令仅依赖 Python 3.11+ 标准库，不启动游戏本体，均支持默认纯文本与 `--json`（`help` 与 `avz help` 为纯文本）结构化输出。

## 定位与低上下文检索策略

面对长篇知识手册与多套策略脚本，整本载入会快速占满上下文窗口并混入无关条目。离线查询层采用「先定位、再切片」的渐进检索模式：

1. 使用 `brief` 或 `ref --topics` 获取全局机制红线与专题目录。
2. 使用 `ref`、`calc` 或 `avz` 直接获取精确字段、包络数值或符号签名。
3. 需要追溯原文推导时，调用 `ref --doc <关键词>` 获取 `docs/` 精确行号区间，再按行号切片读取目标段落。

CLI（命令行界面）入口为 `avz-agent`，等同于 `python -m agents_vs_zombies`。参数非法、实体无法唯一匹配或文档无命中时，命令向标准错误输出原因并返回退出码 `2`。

## 单一数据源架构

查询命令不维护独立常量副本，而是与静态分析器、离线推演器共用同一套包内结构化真相表；理论文档行号则直接实时扫描 Markdown 源文件生成。

![单一数据源与低上下文 CLI 查询路由](assets/cli-single-source-of-truth.svg)

### 五张包内真相表

真相表位于 `src/agents_vs_zombies/data/`，由 `agents_vs_zombies.data` 模块以只读缓存方式加载：

| 文件名 | 条目规模 | 核心职责 |
| :--- | :--- | :--- |
| `plants.json` | 33 项 | 植物阳光、冷却、血量、伤害、攻速、生效提前量、`AvZ2` 与 `.pvzt` 符号 |
| `zombies.json` | 24 项 | 僵尸本体与饰品血量、速度区间、判定盒、出生点、免疫与特殊机制 |
| `mechanics.json` | 60 项 | 最短波长、刷新判定、炮装填周期、灰烬伤害、冻结与减速、投鬼及屋顶炮飞表等机制常量 |
| `topics.json` | 9 组 | 专题查表聚合索引，每组引用三表规范 `slug`（零悬空引用）并附推荐命令 |
| `avz_reference.json` | 32 API + 7 模板 | `AvZ2` 接口签名、头文件位置、常见陷阱与可直接复用的 `C++20` 模板 |

### 跨模块同源复用与实时行号扫描

`agents_vs_zombies.data` 在离线模块间的调用关系如下：

- `analyzer/combat.py` 读取 `get_entity`、`initial_speed_range`、`mechanic` 与 `zombie_hp`，构造静态战力计算所需的血量、判定盒与最速参数。
- `compiler/physics.py` 读取 `blast`、`get_entity`、`initial_speed_range`、`mechanic` 与 `walking_speed`，推导位移包络、炮飞时间、抛物线轨迹、投鬼啃穿窗口与存冰调度。
- `agent/calc.py` 直接调用 `compiler/physics.py` 与 `compiler/checker.py` 的 `_point` 函数，确保原子试算口径与 `check-plan` 完全一致。
- `agent/guide.py` 与 `agent/reference.py` 直接查询五张真相表与 `compiler/physics.py` 的 `THROW_X` 常量。
- `agent/reference.py` 中的 `_scan_markdown_sections` 实时遍历目标文档，跳过三反引号与三波浪线围栏代码块后提取 `##` 与 `###` 标题及其 `Lstart-Lend` 行号区间。

## 机制速览与查表命令

本节覆盖 `brief`、`help` 与 `ref` 三个命令，负责机制概览、实体字段抽取与文档行号检索。

### 机制总览与专题帮助（brief / help）

`brief` 输出 11 条核心机制速查、工具检索示例与全部 9 组专题索引；支持 `--json` 输出。

```text
avz-agent brief
avz-agent brief --json
avz-agent help
avz-agent help pvzt
avz-agent help rhythm
```

`help` 仅输出纯文本，不接受 `--json`：

- 无参数时输出全部 12 条工作流命令、专题导航与按需检索示例。
- `help pvzt` 输出 `.pvzt` 紧凑轨道语法要点与 `PE10` 节奏范例。
- `help rhythm` 输出 `P5-750`、`D4/D5/D6` 等节奏命名、名义波长、最短波长与炮冰冷却基准。

### 实体与专题批量查表（ref）

`ref` 同时支持按名称批量查表、按专题查表与文档行号扫描。三组互斥开关 `--topic`、`--topics`、`--doc` 不能混用。

```text
avz-agent ref 红眼 玉米炮 -f hp avz
avz-agent ref giga:hp+speed sunflower -f sun
avz-agent ref 3475 refresh -f value formula
avz-agent ref --topics
avz-agent ref --topic ash_and_cob -f sun cd interval lead
```

名称解析遵循固定优先级（`data/__init__.py`）：

1. 精确标识匹配：三表规范 `slug`、中英文名称、别名、`AvZ2` 符号以及 `mechanics.json` 中的精确数值常量。
2. 操作符符号匹配：`.pvzt` 与轨道算子（含 `pp`、`dd`、`ss`、`bb`、`e`、`ee`、`coral:cob` 等炮类复合符号）。
3. 标签匹配：支持 `tags` 字段，内置中文别称 `垫材 → fodder`、`巨人 → giant`、`灰烬 → ash`。
4. 数值属性匹配：精确匹配 `hp`、`sun`、`cd`、`dmg`、`interval`、`lead`。
5. 名称片段模糊匹配：仅在查询串长度至少为 2 且非纯十进制整数时启用。

字段选择支持两种写法并存：

- 共享字段：通过 `-f / --fields` 放在实体列表之后，同时作用于未单独指定字段的条目。
- 逐实体字段：使用 `实体:字段1+字段2` 语法覆盖该条目的共享字段。`C:puff`、`X:pot` 等本身属于操作符的词条不会被误拆。

可用字段由三表并集动态生成，共 27 项：`aliases`、`armor`、`avz`、`cd`、`dmg`、`dps`、`formula`、`hitbox`、`hp`、`immune`、`interval`、`lead`、`name`、`notes`、`orbit`、`pvzt`、`range`、`sleep`、`slug`、`source`、`spawn`、`special`、`speed`、`sun`、`tags`、`unit`、`value`。省略字段时按条目类型返回默认精简列。

全部 9 个内置 `--topic` 专题如下：

| 专题 `slug` | 标题 | 核心覆盖范围 |
| :--- | :--- | :--- |
| `core_redlines` | 核心红线与常量锁死 | 最短波长、刷新判定、灰烬口径、运算量、啃食节拍与旗帜偏移 |
| `ash_and_cob` | 灰烬与炮输出 | 狭义/类灰烬与玉米炮伤害、爆炸半径、装填与飞行时间 |
| `ice_and_stall` | 冰控与拖延 | 寒冰菇/咖啡豆/模仿者、`ICE1–ICE4` 分级、存冰唤醒与冰波边界 |
| `giants_and_imp` | 巨人与小鬼拦截 | 红白眼砸击与投鬼时序、小鬼落点计血与空炸拦截窗口 |
| `special_zombies` | 特殊僵尸应对 | 舞王/伴舞/冰车/矿工/海豚/小丑/蹦极等机制与反制植物 |
| `rhythm_and_refresh` | 节奏与刷新 | 刷新状态机、倒计时、大波预警、轮间过场与周期域 |
| `roof_and_pool` | 屋顶与水路场景 | 屋顶炮飞阶梯、`RoofFire` 预约、水路载体、珊瑚与浓雾机制 |
| `fodder_and_defense` | 垫材与空间防御 | 6 种垫材卡、南瓜梯子体系、垫舞王定式与防线规则 |
| `avz2_pitfalls` | `AvZ2` 脚本陷阱与 `avz_auto` 原语 | 续档初始化、`HugeWaveCountdown` 守卫与原语入口常量 |

### 理论文档行号索引（ref --doc）

`ref --doc [关键词]` 递归扫描 `docs/` 下全部公开正文文档（自动跳过各目录的 `README.md`），按以下顺序输出精确行号：

- `docs/knowledge/*.md`（核心知识手册 `00-glossary.md` 至 `05-tactics-to-avz2-cookbook.md`）
- `docs/knowledge/lineups/*.md`（各场地经典阵型剖析）
- `docs/*.md`（`architecture.md`、`avz-auto-guide.md`、`check-plan.md`、`cli-query-guide.md`、`design-and-algorithms.md`、`pvzt-guide.md`）
- `docs/algorithms/*.md`（静态分析、推演包络与血量块诊断白皮书）

```text
avz-agent ref --doc
avz-agent ref --doc 轨道
avz-agent ref --doc RoofFire --json
```

匹配规则如下：

- 省略关键词时，列出全部扫描文档的二级标题（`##`）及行号区间。
- 提供关键词时，优先匹配标题文本与相对路径；无命中时回退至正文搜索。
- 正文搜索同时命中父级 `##` 与子级 `###` 时，仅保留粒度更细的 `###` 条目，减少冗余行号。
- `--doc` 不能与实体列表或 `-f` 同时使用。

## 离线物理计算命令（calc）

`calc` 复用 `compiler/physics.py` 的解析包络函数，用于单点验算位移、同行炮命中、剩余血量与发炮时刻换算。

### 血量块与命中试算（calc hp-chunk）

`calc hp-chunk` 支持 9 类对象：`pole`、`zomboni`、`dancing`、`dolphin`、`football`、`garg`、`giga`、`digger` 与 `backup`（也接受对应中文名或别名，须能唯一解析）。

| 参数名 | 类型 | 必填 | 说明 |
| :--- | :--- | :--- | :--- |
| `zombie` | string | 是 | 唯一可解析的目标对象，限于上述 9 类 |
| `times` | float[] | 是 | 一个或多个非负波内时刻（单位 `cs`） |
| `--snow` | flag | 否 | 启用冰瓜持续溅射减速假设 |
| `--ice` | float[] | 否 | 一个或多个冰生效时刻（`cs`），默认置于位置参数之后 |
| `--flag` | flag | 否 | 切换为旗帜波出生点（按第 10 波右移计算） |
| `--scene` | enum | 否 | 场地 `DE`/`NE`/`PE`/`FE`/`RE`/`ME`，默认 `PE` |
| `--aim` | float | 否 | 同行炮落点列（`1..9`），输出覆盖判定与全覆盖余量 `margin_px` |
| `--ash` | int | 否 | 已命中的灰烬发数（非负整数，按每发 `1800` HP 扣减） |
| `--dmg` | int | 否 | 额外伤害 HP（非负整数，与 `--ash` 累加） |
| `--json` | flag | 否 | 输出结构化 JSON |

> [!TIP]
> `--ice` 使用 `nargs="+"` 贪婪收集参数。推荐将 `--ice` 放在查询时刻之后；若必须前置，须使用 `--` 分隔位置参数，例如 `avz-agent calc hp-chunk --ice 200 600 -- giga 550`。

常见调用示例：

```text
avz-agent calc hp-chunk giga 550 --aim 8.2 --ash 1
avz-agent calc hp-chunk 红眼 550 900 --snow --ice 200 600
avz-agent calc hp-chunk --ice 200 600 -- giga 550
avz-agent calc hp-chunk backup 450 --flag --scene PE
```

输出同时给出快边界（`state_fast`、`W_fast`）与慢边界（`state_slow`、`W_slow`）。冰车与矿工穿地包络按绝对时钟推进，不受 `--snow` 与 `--ice` 减速影响。查询 `giga` 或 `garg` 且指定 `--ash`/`--dmg` 时，附加投鬼判定（存活、剩余血量严格小于半血且 `x > 400 px`）。

### 炮弹飞行与发炮换算（calc cob）

`calc cob` 在发炮时刻与生效时刻之间做双向换算，并标出屋顶 `RoofFire` 预约时刻或陆路空行延迟。

| 参数名 | 类型 | 必填 | 说明 |
| :--- | :--- | :--- | :--- |
| `--scene` | enum | 是 | 场地 `DE`/`NE`/`PE`/`FE`/`RE`/`ME` |
| `--row` | int | 否 | 目标行（`1..6` 或 `1..5`），默认 `1` |
| `--tail` | int | 条件必填 | 屋顶炮尾列（`1..8`）；`RE`/`ME` 必填，其他场地禁用 |
| `--aim` | float | 否 | 目标落点列（`1..9`），默认 `9` |
| `--fire` | int | 二选一 | 发炮时刻（`cs`），与 `--hit` 互斥 |
| `--hit` | int | 二选一 | 生效时刻（`cs`），与 `--fire` 互斥 |
| `--json` | flag | 否 | 输出结构化 JSON |

```text
avz-agent calc cob --scene PE --row 3 --hit 550
avz-agent calc cob --scene RE --tail 5 --aim 6.25 --hit 550
avz-agent calc cob --scene RE --tail 5 --aim 6.25 --fire 180 --json
```

陆路空行可能额外延迟 `+3 cs`；屋顶返回按 `tail` 与 `aim` 查表得到的实际飞行 `flight_cs`，以及 `AvZ2` `RoofFire` 统一提前 `387 cs` 的 `reserve_at` 预约时刻。

## 脚本模板与接口检索（avz）

`avz` 子命令直接读取 `avz_reference.json`（基线 `__AVZ_VERSION__ = 261220`），提供最小骨架、红线说明、7 个标准模板与 32 项接口签名。

### 语法与红线速查（avz help）

```text
avz-agent avz help
```

`avz help` 为纯文本输出，集中列出高层（1 起）与底层（0 起）坐标规则、续档初始化位置规范、`w9/w19` 的 `HugeWaveCountdown() > 0` 守卫、屋顶 `RoofFire` 提前量、`ARemovePlant` 显式 `std::vector<int>` 传参要求以及 `<avz_auto/all.hpp>` 头文件路径约定。

### 标准脚本模板（avz template）

不传模板名时列出全部索引；传入模板名时输出完整 `C++20` 代码（加 `--json` 返回含 `pitfalls` 与 `source` 的对象）。

```text
avz-agent avz template
avz-agent avz template avz-auto-cleanup
avz-agent avz template safe-fire --json
```

当前内置 7 个模板：

| 模板 `slug` | 名称 | 核心用途 |
| :--- | :--- | :--- |
| `main-loop` | Layer 1 参数表与精简主循环 | 常规波固定时序连接与顶层续档初始化规范 |
| `special-wave` | Layer 2 特波与分支隔离区 | `w9/w19` 收尾守卫与 `w10` 智能樱桃隔离 |
| `threat-query` | Layer 3 只读遍历谓词 | 统一收口 `aAliveZombieFilter` 过滤口径 |
| `fodder` | 垫材投放与精准铲除 | 按需 4 路垫舞王、精准铲除与避撑杆自动铲 |
| `safe-fire` | 安全发炮与节流收尾 | `GetRecoverList` 非阻塞查炮与协程 `co_await` 节流 |
| `avz-auto-cleanup` | `avz_auto` 智能收尾与出怪分流 | 用 `SmartCleanup::Launch` 与 `DetectZombieProfile` 替代手写收尾 |
| `avz-auto-defense` | `avz_auto` 常驻垫材、安全种植与门控修补 | 组合 `SmartFodder`、`AutoRepair`、`SafePlant` 与 `SafeRemove` |

### 接口签名与原语检索（avz api）

`avz api <keyword>` 对 32 项符号的 `symbol`、`signature`、`purpose` 与 `pitfalls` 字段执行不区分大小写的子串检索，精确命中 `symbol` 的结果排在最前。

```text
avz-agent avz api RoofFire
avz-agent avz api ARemovePlant
avz-agent avz api avz_auto --json
```

32 项符号包含 26 项原生 `AvZ2` 接口与 6 组 `avz_auto::*` 无人值守原语（完整配置与使用方式见 [avz-auto-guide.md](avz-auto-guide.md)）：

- `avz_auto::QueryThreats`：单帧态势快照、防线推导与僵尸 TTC/Deadline 计算。
- `avz_auto::DetectZombieProfile`：开局读取 `AGetZombieTypeList()` 输出 `k00/k0G/kG0/kGG` 档位与特怪标志。
- `avz_auto::SmartCleanup`：波次级智能收尾协程，内建在途炮弹预扣血、加权拆双炮与留炮底线。
- `avz_auto::SafePlant`：自动补水路睡莲与屋顶花盆的安全种植及精准铲除（`SafeRemove`）。
- `avz_auto::SmartFodder`：常驻动态垫材控制器（`ATickRunner`）。
- `avz_auto::AutoRepair`：常驻门控修补与无巨人轮次受控换炮控制器（`ATickRunner`）。

## 典型按需检索工作流

编写或排查计划与脚本时，按以下顺序组合命令可将单轮读取量控制在数行以内：

1. **确认机制常量**：`avz-agent ref --topic core_redlines -f value formula`
2. **定位理论原文**：`avz-agent ref --doc 投掷` 获取精确 `Lx-Ly` 后仅读取对应片段。
3. **试算单波命中**：`avz-agent calc hp-chunk giga 550 --snow --aim 8.2 --ash 1`
4. **换算屋顶发炮**：`avz-agent calc cob --scene RE --tail 5 --aim 6.25 --hit 550`
5. **取回脚本骨架**：`avz-agent avz template avz-auto-cleanup` 与 `avz-agent avz api ARemovePlant`

# 静态阵型体检与阵型码编解码算法详解

本文档面向外部评审者与算法协作者，完整拆解 `AgentsVsZombies` 静态阵型体检模块（`parser/lineup.py`、`analyzer/geometry.py`、`analyzer/combat.py` 与 `analyzer/__init__.py`）的编解码布局、几何审计判据、最坏初相伤害模型及全部工程近似。文中全部常量、公式、函数名与行号均核验自仓库源码，并在第 5 节集中摊开启发式假设与潜在盲区，便于逐条审校与指错。

相关总览与伴生专题：

- 总体架构与算法索引：[design-and-algorithms.md](../design-and-algorithms.md)
- 计划 IR 与闭式解析包络：[ir-and-envelope.md](ir-and-envelope.md)
- 血量块聚类与跨层诊断：[hp-chunk-diagnostics.md](hp-chunk-diagnostics.md)
- 术语与符号四向对照：[00-glossary.md](../knowledge/00-glossary.md)

---

## 1 设计动机与整体管线

### 1.1 零启动确定性体检的定位

在投入多轮真机压测或编写复杂策略脚本之前，先对阵型本身执行零游戏启动的静态体检，可同时服务两类目标：

- **前置排雷**：快速暴露蹦极盲区、后场小鬼/矿工缺口、夜院墓碑覆写风险与各路自然输出短板，降低后续策略试错成本。
- **跨层基线共享**：为离线计划推演（`check-plan`）与真机血量块诊断（`diagnostics`）提供统一的静态几何与火力剖面，避免三层各自重复实现边界口径。

### 1.2 端到端数据流与下游复用

整体管线自阵型码输入与单一数据源常量表出发，经静态体检模块输出报告并供给下游复用：

![静态阵型体检棋盘分区与下游复用管线](../assets/static-analysis-board.svg)

静态体检与下游推演、诊断共用的实体数值（血量、攻击间隔、前摇、移速、爆炸与砸击周期）统一读取自 `src/agents_vs_zombies/data/`（`plants.json`、`zombies.json`、`mechanics.json`），由 [data/\_\_init\_\_.py](../../src/agents_vs_zombies/data/__init__.py) 缓存加载，避免在分析模块内重复硬编码游戏常数。

核心模块职责与下游复用入口见下表：

| 源码文件 | 核心入口 | 产出字段 / 契约 | 下游复用方 |
| :--- | :--- | :--- | :--- |
| [lineup.py](../../src/agents_vs_zombies/parser/lineup.py) | `parse_lineup`（L245）、`encode_lineup_code`（L170） | 不可变 `Lineup` 网格与双格炮锚点 `cob_anchor` | `analyzer`、`compiler`、`diagnostics` |
| [data/\_\_init\_\_.py](../../src/agents_vs_zombies/data/__init__.py) | `get_entity`（L43）、`mechanic`（L47）、`zombie_hp` / `initial_speed_range` | `plants.json` / `zombies.json` / `mechanics.json` 单一数据源 | `combat.py`、`physics.py` |
| [geometry.py](../../src/agents_vs_zombies/analyzer/geometry.py) | `analyze_geometry`（L204）、`front`（L30）、`rear_coverage`（L165） | 蹦极五档、后场审计、墓碑分数概率与前沿 `contact_x` | `checker.py`（L649, L783, L798）、`filters.py`（L56–L59） |
| [combat.py](../../src/agents_vs_zombies/analyzer/combat.py) | `analyze_combat`（L204） | 分段火力 `profile`、冰车/橄榄球结果、`io_level` 与灰冰矩阵 | `checker.py`（L659）、`filters.py`（L106） |
| [\_\_init\_\_.py](../../src/agents_vs_zombies/analyzer/__init__.py) | `analyze_lineup`（L12）、`format_analysis_report`（L72） | 纯 JSON 字典与中文文本体检报告 | `cli.py`（L85, L89） |

---

## 2 阵型码无损编解码与往返守恒

`parser/lineup.py` 实现 PvZ Toolkit RFC 1437 v1.0.4（仅 16 位 `GRID` 形式）与旧版明文格式的无损编解码。全部行列坐标统一采用 1-based 编号（行 `1..5` 或 `1..6`，列 `1..9`）。

### 2.1 紧凑码 16 位网格字与封装流程

每个格点由 `_word()`（L126–L131）与 `_unpack()`（L134–L138）按小端无符号 16 位整数（`<9H`）编解码，位域布局如下：

| 位范围 | 位宽 | 掩码 / 移位 | 字段含义 | 取值说明 |
| :--- | :---: | :---: | :--- | :--- |
| `15..10` | 6 | `>> 10` | 主植物编号 `plant` | `0` 为空；非空存 `SeedType + 1`（合法范围 `0..47`，不含底盘与层叠 ID） |
| `9` | 1 | `& 512` | `plant_im` | 主植物是否为模仿者 |
| `8` | 1 | `& 256` | `plant_awake` | 主植物是否清醒 |
| `7..6` | 2 | `>> 6 & 3` | 底盘 `base` | `0=none`、`1=lily_pad`、`2=flower_pot`、`3=grave` |
| `5` | 1 | `& 32` | `base_im` | 底盘是否为模仿者（仅限睡莲与花盆） |
| `4` | 1 | `& 16` | `pumpkin` | 南瓜头 |
| `3` | 1 | `& 8` | `pumpkin_im` | 南瓜头是否为模仿者 |
| `2` | 1 | `& 4` | `coffee` | 咖啡豆 |
| `1` | 1 | `& 2` | `coffee_im` | 咖啡豆是否为模仿者 |
| `0` | 1 | `& 1` | `ladder` | 梯子 |

编码流程 `encode_lineup_code()`（L170–L177）按固定顺序封装：

1. 将逐行逐列 16 位字按小端 `<{rows*9}H` 打包（6×9 场地 `108` 字节，5×9 场地 `90` 字节）。
2. 调用 `zlib.compress(payload, 9)` 压缩字节流。
3. 末尾追加 1 字节元信息 `rs = (rake_row << 4) | SCENES.index(scene)`；紧凑码场景索引表 `SCENES = ("DE", "NE", "PE", "FE", "RE", "ME")`（L23）。
4. 对整段字节流逐字节异或 `0x54`（`_xor`，L141–L142）。
5. 执行标准 Base64 编码，并立即回解断言 `_decode_code(code) == lineup`。

解码端 `_decode_code()`（L145–L167）同时接受标准（`+/`）与 URL 安全（`-_`）Base64 字符集，限定最大长度 `164`，校验填充规范性；解压时使用 `zlib.decompressobj().decompress(stream[:-1], size + 1)`，严格拒绝长度不符、未达 `eof`、存在 `unused_data` 或 `unconsumed_tail` 的畸形流。

### 2.2 旧版明文分流与本地清醒注解

`parse_lineup()`（L245–L251）去除首尾空白后执行自动分流：

- 若 `len(raw) == 1`、含逗号 `,` 或含任意空白字符，分流至旧版明文解码器 `_decode_string()`（L180–L221）。
- 否则分流至紧凑码解码器 `_decode_code()`。

旧版明文使用逗号分隔条目，首字段为 `[0-5]` 场景索引。须注意旧版场景顺序 `LEGACY = ("PE", "FE", "DE", "NE", "RE", "ME")`（L24）与紧凑码 `SCENES` 不同。后续每条记录匹配 `<hex_seed> <r:1-6> <c:1-9> <state:0-2> <flag:0-4> [im:0|1 [suffix...]]`，其中 `seed == 49` 表示钉耙行（禁止重复），`BASE_IDS = {16: "lily_pad", 33: "flower_pot", 50: "grave"}`（L26），`LAYERS = {30: "pumpkin", 35: "coffee", 48: "ladder"}`（L27）。同一格位重复出现同层对象时直接报错。

白昼易睡植物集合定义为 `SLEEPERS = {8, 9, 10, 12, 13, 14, 15, 24, 31, 42}`（L28），`_can_sleep()`（L33–L34）仅在 `DE`、`PE`、`RE` 且位于 `SLEEPERS` 时允许自然沉睡。当旧版解码器遇到不可睡植物却需保留清零的 RFC 清醒位时，`encode_lineup_string()`（L233）借助旧版文法允许忽略的字母数字后缀附加本地标记 `PA0`；该标记并非 RFC 1437 原生字段（L10–L12）。

### 2.3 网格有效域、双格炮与守恒断言

`Cell.__post_init__`（L50–L61）与 `Lineup.__post_init__`（L75–L85）在构造阶段即拦截非法状态：

- **场地有效域**：`PE` 与 `FE` 的 `water_rows` 为 `(3, 4)`、总行数 `6`；其余场地 `water_rows` 为空、总行数 `5`（L88–L93）。钉耙行 `rake_row` 非零时必须位于陆路 `land_rows`（L78–L79）。
- **层叠宿主约束**：主植物为空时禁止置位 `plant_im` 或 `plant_awake`；无南瓜或无咖啡豆时禁止置位对应模仿者标志；`base_im` 仅允许用于睡莲或花盆（L55–L60）。
- **玉米炮双格占格**：玉米加农炮（`COB = 47`）以左格作为炮尾锚点，强制要求 `col < 9` 且右侧相邻格 `row[i + 1].plant is None`（L84–L85）。`cob_anchor(r, c)`（L109–L114）在炮尾与炮头两格均返回左格锚点坐标，使 `Lineup.occupied(r, c)`（L116–L117）同时覆盖两格（而墓碑底盘与孤立梯子不计入 `Cell.occupied`，L63–L65）。
- **往返守恒断言**：`encode_lineup_code()`（L175–L176）与 `encode_lineup_string()`（L240–L241）均在返回前重新解码并与原 `Lineup` 对象比对，任何层级丢失立即抛出 `ValueError`。

---

## 3 空间几何审计算法

`analyzer/geometry.py` 仅使用清醒植物作为攻击源与保护源（`cell.plant_awake and cell.plant in NAMES`，L205–L206），坐标基准采用 `grid_x(col) = 40 + (col - 1) * 80`（L25–L27）。

### 3.1 陆路与水路前沿接触坐标

`front(lineup, r)`（L30–L44）自第 9 列向左扫描首个 `occupied` 格点，返回 `front_col`、`front_x` 与受击接触坐标 `contact_x`（空行三项均返回 `None`）：

- 玉米炮格点：`grid_x(anchor[1]) + 120`（从炮尾起算）。
- 高坚果（`TALL = 23`）：`grid_x(c) + 70`。
- 其余植物：`grid_x(c) + 50`。
- 若该格套有南瓜头：取 `max(edge, grid_x(c) + 80)`。

### 3.2 五档蹦极覆盖审计

`_bungee_target()`（L47–L58）与 `_bungee()`（L61–L128）按严格优先级为每个 `occupied` 格点评定唯一等级。判定顺序如下：

1. **不可选目标（`ineligible`）**：墓碑底盘，或未唤醒（无咖啡豆）的墓碑吞噬者（`GRAVEBUSTER = 11`）。
2. **炮位免疫（`cob_immune`）**：`cob_anchor(r, c)` 非空，覆盖玉米炮左右两格。
3. **伞护（`umbrella_protected`）**：存在叶子保护伞（`UMBRELLA = 37`）满足 `max(|sr - r|, |c - sc|) <= 1`（3×3 范围）。
4. **一冰可杀（`ice_killable`）**：冰杀单位总和严格大于 `BUNGEE_UNITS = 22.5`（L18，不向上取整；例如被抓忧郁菇加一株自由忧郁菇仅 `1 + 9 + 12 = 22`，判为不足）。
5. **产阳掩护（`sun_shielded`）**：未达冰杀线，但该格为无咖啡豆的向日葵（`1`）、阳光菇（`9`，含沉睡状态）或双子向日葵（`41`），且全场存在至少一个 `non_sun` 占据目标。
6. **可偷盲区（`blind_spot`）**：无上述任何保护。报告层进一步按 `critical`（含主植物或属炮位免疫，L120）拆分「主植物盲区」与「辅助层盲区」。

冰杀模型以寒冰菇自身为基数 `1`（L68），其余清醒单位按首冰（`699/824 cs` 窗口）与晚冰（缩短 `FREEZE_LOSS_CS = 100 cs` 后的 `599/724 cs` 窗口）分别累加（L82–L105）：

| 攻击源 | 相对位置条件（`dc = c - sc`） | 首冰单位 `units` | 晚冰单位 `late_units` | 特殊约束 |
| :--- | :--- | :---: | :---: | :--- |
| 寒冰菇（基数） | 全场生效 | `1` | `1` | 固定计入一次 |
| 忧郁菇（`42`） | `\|sr - r\| <= 1` 且 `\|dc\| <= 2` | 被抓 `9` / 邻格 `12` | 被抓 `8` / 邻格 `10` | 3×5 范围；满 6 株置 `six_gloom` |
| 大喷菇（`10`） | 同行且 `0 <= dc <= 4` | 被抓 `4` / 其余 `5` | 被抓 `3` / 其余 `4` | 仅覆盖右侧 4 列内 |
| 地刺王（`46`） | 被抓格（`dr == 0, dc == 0`） | `14` | `12` | 仅对自身格位有效 |
| 西瓜（`39`）/ 冰瓜（`44`） | 陆路同路且 `dc > 0` | `8` | `4` | 不计水路瓜；不假定邻路直击 |
| 裂荚射手（`28`） | 被抓格（`dr == 0, dc == 0`） | `16` | `0` | 晚冰未验证，保守记 `0` |

减速源（`chill_sources`，L79–L80）定义为周围 3 行内（`dr <= 1`）的冰瓜，或同行左侧及同格（`dc >= 0`）的寒冰射手（`5`）。即使格点属 `cob_immune`，`_bungee()` 仍保留完整 `ice_units`、`second_ice_units`、`ice_requires_winter_melon` 与 `second_ice_requires_winter_melon` 字段（L122–L128）；`format_analysis_report()`（`__init__.py:L51-L53`）仍会列出含冰瓜且一冰达标的免疫炮位（标注「炮位免疫，仅列火力」），供人工评估阵型瓜冰辅助冗余。对于 `ice_killable` 格点，若存在减速源且 `second_ice_units <= 22.5`，置位 `secondary_freeze_risk` 提示晚冰被偷风险。

### 3.3 陆路后场小鬼与矿工审计

`_rear(lineup, r, sources)`（L131–L162）针对每条陆路执行小鬼与矿工覆盖检查（屋顶 `roof = scene in ("RE", "ME")`）：

- **小鬼主落列与清理区**：平地主落列 `primary_cols = [3]`，扫查列 `1..4`；屋顶 `primary_cols = [4, 5]`，扫查列 `1..6`。清理区 `cleanup` 统一统计列 `1..4` 是否被清醒忧郁菇（3×3 范围）或同路左侧 4 列内大喷菇（`1 <= c - sc <= 4`）覆盖。
- **防护分级与 `c2_gap`**：列 `c >= 2` 的占据格进入 `zone`，按南瓜与梯子分级为 `ladder_pumpkin`（梯套）、`normal_pumpkin`（南瓜）或 `exposed`（裸露，含玉米炮格）。若该格仅被第 2 列的忧郁菇覆盖（`all(sc == 2 for _, sc in glooms)`）且缺失梯套，置位 `c2_gap = True`（L152–L153）。
- **矿工覆盖与暴露判定**：统计列 `1..3`。除 3×3 忧郁菇外，同行右侧后向射手（杨桃 `29`、裂荚 `28`，`sc > c`）或同格地刺/地刺王（`21`/`46`，`sc == c`）均计为覆盖。仅在非屋顶场地（屋顶禁出矿工）将「占据且未覆盖」记为 `exposed = True`；并对玉米炮、冰瓜、双子向日葵及沉睡寒冰菇标记 `priority = True`（L159–L160）。

公共函数 `rear_coverage(geometry)`（L165–L176）提炼行级通过结论，供离线推演层与真机诊断层复用：

- 某行通过 `digger` 审计：适用（非屋顶）且列 `1..3` 无任何 `exposed`。
- 某行通过 `imp` 审计：清理区 `{1, 2, 3, 4}` 全部有曾喷覆盖，且 `zone` 内全部占据格均无 `exposed` 与 `c2_gap`。

### 3.4 夜院关底墓碑覆写精确分数概率

`_grave_audit(lineup)`（L179–L201）仅在 `NE` 场地触发（L228–L229）。原版出碑逻辑要求全场墓碑总数小于 `12`（L182, L196）；静态审计仅统计第 5–9 列（`c >= 5`），在占据格与空地中剔除带梯子格位（`not cell.ladder`）得到 `eligible_occupied` 与 `eligible_empty`。

权重与精确分数概率由 Python 标准库 `fractions.Fraction` 计算（L195–L201）：

$$W = 100{,}000 \times N_{\text{empty}} + N_{\text{occupied}}$$

$$P(\text{overwrite}) = \begin{cases} \dfrac{N_{\text{occupied}}}{W}, & N_{\text{total\_graves}} < 12 \text{ 且 } W > 0 \\[8pt] 0, & \text{其余情况} \end{cases}$$

当 `probability == 1`（第 5–9 列无合格空地且存在合格占据格）时，置位 `high_risk = True` 提示必定覆写植物。

---

## 4 最坏初相单怪自然输出与红眼灰冰矩阵

`analyzer/combat.py` 针对 `lineup.land_rows` 逐路计算无操作单怪自然输出。所有时间单位均为 `cs`（1 `cs` = 10 `ms`）。

### 4.1 最坏初相与连发子时刻保留

常见简算习惯直接用「射程驻留时间 × 平均 DPS」估算总伤，这会错误预支首波爆发（尤其对于 4 连发的忧郁菇）。本模块采用 `Weapon` 数据结构（L58–L70）刻画最坏初相：

$$\text{total}(T) = d \cdot \sum_{\delta \in \Delta} \max\!\left(0,\; \left\lfloor \frac{T - \delta}{P} \right\rfloor\right)$$

其中 $d$ 为单击伤害、$P$ 为最大攻击周期、$\Delta$ 为连发子时刻偏移元组。因采用整除向下取整，`ticks` 必须达到 $P + \delta$ 才计入第 1 击（即进场先空等一个完整最大攻击周期再触发首轮）。三类武器参数自 `agents_vs_zombies.data` 读取并定义于 L76–L78，射程规则位于 `_weapons()`（L81–L95）：

| 武器常量 | 对应植物 | 单击伤害 $d$ | 周期 $P$（`cs`） | 延迟序列 $\Delta$（`cs`） | 理论均伤（`DPS`） | 有效水平区间 |
| :--- | :--- | :---: | :---: | :--- | :---: | :--- |
| `BURST` | 忧郁菇（含邻路及邻水路） | `20` | `200` | `(74, 102, 130, 158)` | `40.0` | `[x - 80, x + 160]` |
| `SPRAY` | 大喷菇（仅同行） | `20` | `150` | `(49,)` | `13.3` | `[x + 60, x + 400]` |
| `SPLASH` | 西瓜 / 冰瓜（仅陆路） | `26` | `300` | `(35,)` | `8.7` | `(-∞, +∞)` |

若该路及相邻陆路存在至少一株清醒冰瓜，`chilled` 置 `True`（L92–L94）。以忧郁菇为例，首轮 4 击分别在 `ticks = 274, 302, 330, 358` 落地，完整保留相位阶梯而非按 `40 DPS` 连续放行。

### 4.2 悲观移速推进积分与分段火力剖面

三类建模敌人经 `_enemy()`（L33–L38）从 `agents_vs_zombies.data` 构造，均取最大移速参数作为悲观包络（L41–L43）：

| 敌人常量 | 有效血量 `HP` | 出生 `spawn`（`px`） | 最大移速（`px/cs`） | 受击框 `(左偏移, 宽)` | 攻击框 `(左偏移, 宽)` | 禁出条件 |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `ZOMBONI`（冰车） | `1,350` | `800` | `0.25` | `(0, 153)` | `(10, 133)` | `NE` 场地（L216） |
| `FOOTBALL`（橄榄球） | `1,670`（`1400+270`） | `780` | `0.68` | `(50, 57)` | `(50, 20)` | 无 |
| `GIGA`（红眼巨人） | `6,000` | `845` | `0.37` | `(-17, 125)` | `(-30, 89)` | 无 |

`_walk(enemy, weapons, chilled, contact)`（L102–L141）按 1 `cs` 离散推进直至接触前沿 `stop = contact - enemy.attack[0]`（空行取草坪左缘 `grid_x(1) = 40`）：

- **减速处理**：`chilled` 为真且敌人非 `ZOMBONI` 时移速折半（L113）；冰车在 `x > 400` 区间按 `speed = ZOMBONI.speed - max(0, 700 - x) * 0.0005` 逐帧减速（L118–L119）。
- **不计接触帧**：若本帧移动后 `int(after) <= stop`，立即 `break`，不记入该帧输出（L121–L122）。
- **入场与区间重叠**：每帧受击框满足 `left <= 800 and left < hi and right > lo` 时对应武器计数 `ticks[i] += 1`（L126–L127, L133）。
- **分段火力剖面（`profile`）**：将激活武器下标集合 `active` 相同的连续帧归并为 `{left_x, right_x, dps}` 区段（L128–L131）。

该 `profile` 与 `boundary_x` 同时被真机诊断层 [diagnostics/filters.py](../../src/agents_vs_zombies/diagnostics/filters.py)（L71–L90, L106）直接复用：针对非高危常规地面僵尸，按自身最大移速表 `_SPEED` 在 `max(left_x, boundary_x)` 至 `min(z.x, right_x)` 上积分剩余火力伤害，完成火力区炮灰排除与濒死排头预算判定。

### 4.3 IO 分级与红眼灰冰垫材矩阵

`_giants(weapons, chilled, contact)`（L148–L201）基于红眼推进得到的 `ticks` 与 `profile` 构建峰值定身模型：

1. **峰值输出区与相位延续**：选取 `dps` 最高的区段 `peak`（L150），其定身中点为 `peak_x`。计算额外定身时长 `extra` 时，仅延长 `i in peak["active"]` 对应武器的 `ticks[i]`（L154–L158），保留进场积累的半轮连发相位，不重置攻击周期。
2. **所需时间二分求解**：`needed_time(hp)`（L160–L174）通过倍增法确定上界后二分查找使 `damage_at(t) >= hp` 的最小整数 `cs`（`peak["active"]` 为空时返回 `None`）。
3. **0–3 灰 × 0–3 冰矩阵**：对 `ash ∈ {0, 1, 2, 3}`（`hp = GIGA.hp - ASH_DAMAGE * ash`）与 `ice ∈ {0, 1, 2, 3}`（每冰按 `_ICE_BUDGET = 400 cs` 预算计入，L46, L180–L192），计算残血 `max(0, hp - damage)`、白眼对应残血（基数 `GARG_HP = 3000`，L44）、仍需阻滞时长 `extra = max(0, required - ice * _ICE_BUDGET)`，以及所需垫材数：

$$\text{fodder\_needed} = \left\lceil \frac{\text{extra}}{\text{stall}} \right\rceil, \qquad \text{stall} = \begin{cases} 413\text{ cs}, & \text{chilled} = \text{True} \\ 207\text{ cs}, & \text{chilled} = \text{False} \end{cases}$$

其中砸击周期常量 `SMASH_CS = 207` 与 `CHILLED_SMASH_CS = 413`（L51，自 `mechanic("giant_smash")` 读取）源自 `Zombie_gargantuar.reanim.compiled` 的完整 `anim_smash` 动画周期（至恢复行走为止）。

4. **IO 分级定义**：取 `ice == 0` 且 `fodder_needed == 0` 条件下击杀红眼所需的最小灰烬数 `minimum`（不可达时取 `4`），定义（L193–L196）：

$$\text{io\_level} = 4 - \text{minimum} \in \{0, 1, 2, 3, 4\}$$

`io_level = 4` 表示纯靠自然输出即可在前沿前击杀 6,000 HP 红眼；`io_level = 0` 表示即使投入 3 灰（5,400 伤）仍剩余血无法收掉。最低行等级汇总为 `worst_io_level` 与 `worst_rows`（L222–L224）。

---

## 5 启发式假设、工程近似与可指错清单

### 5.1 已知近似与局限明细

下表集中摊开静态体检源码中全部已知近似、启发式假设与建模边界。评审者可逐项核查其在极限阵型或特殊机制下是否引发误报或漏报。

| # | 近似 / 假设 | 源码定位 | 实战偏差场景 | 潜在改进方向 |
| :-: | :--- | :--- | :--- | :--- |
| 1 | **产阳掩护静态启发式**：只要存在任意非产阳占据目标，未达冰杀线的产阳格即标为 `sun_shielded` | `geometry.py:L56-L57,L112-L115` | 原版仅保护最后一株未被锁定的产阳植物；多只蹦极同时抓取时，前序目标被锁后仍可能抓走产阳格 | 按同波最大并发蹦极数与产阳格数量做下界警告 |
| 2 | **冰杀单位线性阈值与未逐帧模拟**：以 `units > 22.5` 作定性判据，未模拟多源相位重叠、投射物飞行与地刺王被砸毁 | `geometry.py:L18,L82-L105,L110` | 依赖地刺王与冰瓜极限拼伤的边缘组合，实战可能因相位偏移或地刺王耐久耗尽而差一丝血 | 补充极限组合的逐帧相位敏感性验证或标注余量带 |
| 3 | **水路西瓜/冰瓜完全不计入**：蹦极冰杀与自然输出均跳过 `sr not in land_rows` 的瓜类 | `geometry.py:L73-L74`、`combat.py:L92` | 水路部署冰瓜的阵型（如泳池水路瓜）会被低估减速覆盖、蹦极冰杀火力与邻路溅射 DPS | 放开水路瓜判定，并针对水路场景核对真实溅射范围 |
| 4 | **瓜类溅射忽略飞行、选敌与稀释**：`SPLASH` 设为陆路全行恒定 `26 / 300 cs` 溅射，无视抛投飞行时间、目标切换与多怪分摊 | `combat.py:L8-L9,L78,L92-L94` | 高密度尸潮下实际单怪溅射覆盖显著下降；屋顶斜坡阻挡或单怪走过瓜身左侧时亦不会持续命中 | 引入可选密度稀释系数及基于列距的投射范围约束 |
| 5 | **全行恒定减速乐观假设**：只要邻近陆路存在 1 株清醒冰瓜，即假设整路敌人全程处于 `0.5` 倍减速与 `413 cs` 慢砸状态 | `combat.py:L92-L94,L113,L152` | 冰瓜位于前场被遮挡、或单瓜面对大群散列怪时，部分个体可能短暂脱减速导致实际伤害下降 | 结合冰瓜覆盖区间与溅射频率拆分减速与非减速两段包络 |
| 6 | **最坏初相模型未计动态卡槽操作**：自然输出假设全程无干预，不计主动垫材、临时伞、辣椒烧偷或 `I3` 等操作 | `combat.py:L67-L70,L148-L201` | 依赖临时垫材卡步、动态补伞或精准烧偷的阵型，静态体检会输出偏悲观的红眼余血与盲区数量 | 在报告中保持「无操作静态基线」定位，由 `check-plan` 承接动态操作校验 |
| 7 | **矩阵每冰统一 `400 cs`（与推演层口径分叉）**：红眼灰冰矩阵固定每冰加 `400 cs`，未区分首冰/二冰及是否已减速 | `combat.py:L46,L180-L185` | 对比 [ir-and-envelope.md](ir-and-envelope.md) 第 3.1 节的 `399/599/299/399 cs` 模型，冰瓜阵下首冰可能被低估，无瓜连续二冰可能被高估 | 对齐推演层的双窗冻结持续时间表，或显式注明矩阵仅作固定预算估算 |
| 8 | **峰值区定身未校验垫材可种性与位置**：默认红眼可被持续定住在 `peak_dps` 最高区段且任意格均可放垫 | `combat.py:L150-L158` | 若 `peak_x` 位于水路边、玉米炮占用格、满南瓜核心格或前场无空位，实际垫材定身点需前移或后移 | 校验 `peak_x` 所在列的可种植性，必要时回退至最近可垫列重算 |
| 9 | **`NE` 墓碑审计仅统计生新碑覆写**：满 12 座墓碑时直接输出「不生成新墓碑」，未提示既有墓碑的关底出怪威胁 | `geometry.py:L182,L196-L201` | `NE` 第 20 波 `200 cs` 仍会从既有墓碑钻出伏击怪，满碑阵虽无覆写风险但仍有后场防冲压力 | 在 `grave_audit` 中额外统计 5–9 列既有墓碑座数并附加关底出怪提示 |
| 10 | **水路行未纳入自然输出建模**：`analyze_combat` 仅遍历 `lineup.land_rows`，完全跳过 `PE`/`FE` 的第 3、4 路 | `combat.py:L206` | 水路潜水、鸭子、海豚或水路伴舞的自然输出清场能力无法在静态体检表中直接核验 | 为水路行补充水生兵种自然输出估算（至少覆盖忧郁菇/大喷菇覆盖） |
| 11 | **静态阵型无运行期状态演化**：不模拟补套、吸梯、弹坑占格、植物被啃毁，亦不校验睡莲/花盆缺失等合法性 | `lineup.py:L50-L85`、`geometry.py:L181` | `NE` 毁灭菇弹坑降低可出碑空地数；磁力菇吸梯会使梯套降级为普通南瓜并暴露于小鬼啃食 | 扩展可选「弹坑掩码」输入，并在解析期提示陆生植物误置水路/屋顶无底盘 |
| 12 | **冰车减速段边界离散差异**：`_walk` 对 `x > 400` 逐帧重算 `speed`，进入 `x <= 400` 后沿用最后一帧速率而非严格截断为 `0.1` | `combat.py:L118-L119` | 与 [ir-and-envelope.md](ir-and-envelope.md) 第 3.2.1 节的等比通项相比存在极小浮点尾差，对接触时刻影响通常不足 `1 cs` | 直接复用 `physics.py` 的 `_zomboni()` 闭式表达式或显式写明 `else: speed = 0.1` |

### 5.2 评审核查与复现入口

评审者可按以下顺序核对本文全部公式与口径：

1. **校验编解码守恒与位布局**：执行 `avz-agent lineup encode` 与 `avz-agent lineup decode`，对照 [lineup.py](../../src/agents_vs_zombies/parser/lineup.py) 中的 `_word()`、`_unpack()` 与 `SCENES`/`LEGACY` 映射表。
2. **校验静态体检报告与阈值**：对随仓示例或自定义阵型执行 `avz-agent analyze <code>`，逐项比对 [geometry.py](../../src/agents_vs_zombies/analyzer/geometry.py) 与 [combat.py](../../src/agents_vs_zombies/analyzer/combat.py) 输出字段。
3. **重点挑刺方向**：优先审校第 5 节表内编号 **1、3、4、5、7、8**——这六项最容易在水路瓜阵、高密度红眼波、连续用冰阵型及极限蹦极防守中产生显著偏差。

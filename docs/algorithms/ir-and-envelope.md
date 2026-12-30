# IR 与闭式解析包络算法白皮书

本文面向外部评审者与算法协作者，完整拆解离线计划表示层（`.pvzt` / `WavePlan` IR）、零时间步进物理包络推演（`check-plan`）与单向骨架降级（`gen-script`）的核心公式、源码定位及工程近似。文中全部常量、公式与行号均核验自仓库源码，并在第 5 节集中摊开刻意近似与潜在盲区，便于逐条审校与指错。

相关总览与伴生专题：

- 总体架构与算法索引：[design-and-algorithms.md](../design-and-algorithms.md)
- 静态阵型体检与编解码：[static-analysis.md](static-analysis.md)
- 血量块聚类与跨层诊断：[hp-chunk-diagnostics.md](hp-chunk-diagnostics.md)
- 操作语法与命令契约：[pvzt-guide.md](../pvzt-guide.md)、[check-plan.md](../check-plan.md)
- 术语与符号四向对照：[00-glossary.md](../knowledge/00-glossary.md)

---

## 1 设计动机与核心思路

### 1.1 零步进区间包络的取舍依据

在《植物大战僵尸》生存无尽场景中，构建离线逐帧模拟器面临两类结构性失真：

1. **相位敏感失真**：单帧偏移即可改变炮弹对矿工、破土伴舞或空中投鬼的判定结果；若缺少完整实体生命周期与帧内更新顺序复刻，伪精确的逐帧数字反而会制造误导性信心。
2. **随机过程失真**：僵尸出生坐标、步速动画相位、索敌目标、冰瓜溅射分摊与投鬼落点均含随机性，单条模拟轨迹无法代表最坏情况。

因此，本系统放弃「再写一个逐帧模拟器」，改用**效果轴 IR（中间表示）+ 零时间步进的闭式区间包络（Zero Tick-Loop）**。引擎不在 1 `cs`（厘秒，1 `cs` = 10 `ms`）粒度上推进战场状态，而是仅在计划事件时刻 $t$ 处，直接通过闭式数学表达式求取每个僵尸族群在「条件存活、无阻挡」假设下的合法位置区间 $[x_{\min}, x_{\max}]$、高度区间 $[h_{\min}, h_{\max}]$ 与几何命中三态（`full` / `partial` / `miss`）。

该方案换取三项工程性质：

- **可审计性**：每项 `P0` / `P1` 告警都对应一条可手算复核的代数不等式或几何边界，无黑箱状态机。
- **确定性**：无随机种子、无游戏本体依赖，离线单测即可验证全部核心推演逻辑。
- **保守性**：对存在不确定性的区间（如小鬼飞行高度、巨人残血），明确区分「保证命中（`full`）」与「可能命中（非 `miss`）」，避免假阳性安全结论。

### 1.2 双层表示与数据流架构

系统将「面向人类与 LLM 的紧凑书写层」与「面向推演器的规范计算层」分离，整体数据流如下：

![IR 数据流、双极值纵框与屋顶四像素阶梯扫查](../assets/ir-envelope-geometry.svg)

源码职责与核心入口对应关系见下表：

| 层次 | 源码文件 | 核心数据结构 / 入口函数 | 关键约束 |
| :--- | :--- | :--- | :--- |
| 紧凑语法前端 | [pvzt.py](../../src/agents_vs_zombies/compiler/pvzt.py) | `parse_pvzt`（L177）、`dump_pvzt`（L283） | 仅支持效果轴；支持波段步进、`len_min`/`len_max`、`temp_ice` 与负时刻 |
| 统一计划 IR | [ir.py](../../src/agents_vs_zombies/compiler/ir.py) | `PlanOp`（L27）、`WaveSpec`（L43）、`WavePlan`（L53） | 1-based 波/行/列；校验场地禁怪、波长上下界与合法格点 |
| 闭式物理引擎 | [physics.py](../../src/agents_vs_zombies/compiler/physics.py) | `stored_ice_schedule`（L40）、`empty_lane_delay`（L77）、`flight_cs`（L82）、`digger_tunnel_boundary`（L284）、`zomboni_crush_time`（L322）、`zomboni_wave_upper_bound`（L382）、`walk_time`（L439）、`_coverage`（L193）、`imp_envelope`（L527）、`imp_eat_windows`（L616） | 纯解析计算；无时间步进循环 |
| 双边安全窗引擎 | [windows.py](../../src/agents_vs_zombies/compiler/windows.py) | `first_true`（L12）、`_edge`（L24）、`add_windows`（L118） | 分段二分求 `[t_min, t_max]`；含冰护卫与微抖动探测 |
| 资源与态势检查 | [checker.py](../../src/agents_vs_zombies/compiler/checker.py) | `check_plan`（L768）、`_ice_stock`（L48）、`_cobs`（L159）、`_bounds`（L210）、`_probe_resources`（L256）、`_imp_risks`（L421）、`_digger_risks`（L461）、`_ending`（L710）、`_crush_limits`（L742） | 输出 `P0` / `P1` / `P2`、双端资源账本与自然输出校准 |
| 单向骨架生成 | [codegen.py](../../src/agents_vs_zombies/compiler/codegen.py) | `generate_avz2_script`（L353）、`_Generator`（L181） | 默认拒生 `P0` 阻塞计划；三层代码分区与操作数守恒校验 |

### 1.3 上游 `.pvzt` 渊源与本项目扩展

本项目紧凑轨道格式 `.pvzt` 的词法风格参考自开源项目 [BlueRoseMike/pvztools](https://github.com/BlueRoseMike/pvztools)（MIT 许可，详见其 [track-format.md](https://github.com/BlueRoseMike/pvztools/blob/main/docs/track-format.md) 第 4 节），由本仓库独立实现解析与导出，未引入上游代码或运行时依赖。面向离线闭式验证与 LLM 辅助排程需求，本项目在上游基础轨道语法上进行了以下明确约束与扩展：

| 维度 | 上游社区轨道 / `pvztools` 基础形态 | 本项目扩展与约束 |
| :--- | :--- | :--- |
| 时间基准 | 兼容轨道节奏描述与操作时序 | 强制全篇采用相对刷新的**效果轴**（`timing: effect`），支持波前负时刻（`t < 0`）；飞行时间与咖啡提前量统一由引擎反推 |
| 头部元数据 | `scene`、`lineup`、节奏说明等基础头字段 | 保留兼容忽略 `rhythm`/`dialect`/`cards`/`protect`；新增 `len_min`、`len_max`、`temp_ice`、`slots`、`sun`、`game_speed`、`repeat` |
| 波头与周期 | 按波号或区间组织波块 | 支持步进选择器（`w1~7%3`）、`cycle` 多步循环块，以及波级与步骤级覆盖 `len` / `len_min` / `len_max` / `zombies` |
| 操作语义 | 炮击、种植、铲除等基本动作 | 新增白昼存冰唤醒 `I*`、消珊瑚 `CORAL`/`CORAL*`/`CORAL:cob`、收尾补炮 `E[targets]`、条件主动垫材 `C!`/`W!`、定时铲除窗 `C T1~T2` 与同刻串联 `&` / 相对偏移 `+N` |
| 守恒校验 | 语法检查与脚本导出 | 绑定 `WavePlan` AST 与 `plan convert` 往返等价断言，禁止压缩或展开过程静默丢操作 |

表示层与计算层分离带来两项直接收益：

1. **显著压缩上下文体积**：仓库随仓示例实测字符数，[pe10.pvzt](../../examples/pe10.pvzt) 为 341 字符，较 [pe10.json](../../examples/pe10.json)（1,133 字符）压缩 **69.9%**；[pe24.pvzt](../../examples/pe24.pvzt) 为 437 字符，较 [pe24.json](../../examples/pe24.json)（1,481 字符）压缩 **70.5%**。主要压缩来自波头步进选择器（如 `w1~7%3,11~17%3`）、同行合并与省略默认键名。
2. **杜绝手算提前量错误**：计划只记录本波刷新的**生效时刻**（整数 `t <= wavelength`，支持波前负时刻 `t < 0`）。飞行时间、屋顶尾列延迟与咖啡豆唤醒提前量统一由编译器反推，消除操作轴与效果轴混用导致的 100 `cs` 或 373 `cs` 级偏移。

格式互转入口 `_cmd_plan_convert`（[cli.py](../../src/agents_vs_zombies/cli.py) L127–L145）内置**往返守恒断言**：序列化后重新解析得到的 `WavePlan` 必须与原 AST 严格相等，否则抛出 `Plan round-trip mismatch`，防止压缩逻辑静默丢操作。

> [!NOTE]
> `WavePlan.to_dict()`（`ir.py:L73-108`）会对连续同属性操作按行合并，但对无坐标冰（`col is None`）逐个保留独立字典（`ir.py:L229-232`），因为没有行号位串可用于表达多重性。

---

## 2 效果轴资源与跨轮复用算法

### 2.1 效果轴时间反推规则

所有资源账本在计入冷却与阳光前，先将生效时刻 `hit = wave_start + op.t` 反推为实际操作时刻。核心常量与函数位于 `physics.py` 与 `checker.py`：

| 操作类型 | 场景条件 | 提前量（`cs`） | 公式 / 源码定位 |
| :--- | :--- | :--- | :--- |
| 陆路玉米炮 | 非屋顶；非泳池 3/4 路 | `373` | `flight_cs`（`physics.py:L82-89`） |
| 水路玉米炮 | `PE` / `FE` 且 `row ∈ {3, 4}` | `378` | `flight_cs`（`physics.py:L82-89`） |
| 屋顶玉米炮 | `RE` / `ME` | 依炮尾列查表 | `base + max(0, ceil((threshold - int(80 * col + 0.5)) / 32))`（`physics.py:L27,82-88`） |
| 白昼冰菇 / 毁灭菇 | `DE` / `PE` / `RE` | `298` | `COFFEE_LEAD = 298`（`physics.py:L37`、`checker.py:L28,32-36`） |
| 夜场冰菇 / 全部樱桃与辣椒 | 其余冰核或灰烬 | `100` | `card_lead`（`checker.py:L32-36`） |
| 垫材 / 载体 / 铲除 | 全场地 | `0` | `card_lead`（`checker.py:L36`） |

屋顶查表 `ROOF_FLIGHT`（`physics.py:L26-27`，按 1-based 炮尾列索引 `tail`）数值如下：

| 炮尾列 `tail` | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 阈值 `threshold`（`px`） | 515 | 499 | 515 | 499 | 515 | 499 | 511 | 511 |
| 基础飞行 `base`（`cs`） | 359 | 362 | 364 | 367 | 369 | 372 | 373 | 373 |

此外，`_resources`（`checker.py:L93-156`）会自动补账隐式依赖：

- 白昼使用冰菇或毁灭菇时，自动向 `cards["coffee"]` 记入一次同刻唤醒的咖啡豆消耗（`checker.py:L114-119`）。
- 目标格位于水路或屋顶且当前无睡莲/花盆支撑时，自动记入一次同刻垫放的睡莲或花盆消耗（`checker.py:L122-132`），直至遇到对应 `shovel` 移除支撑（`checker.py:L109-111`）。

### 2.2 跨轮模运算复用不等式

生存无尽每 20 波结束进入下一轮选卡与过场，`_resources` 与 `_cobs` 均通过 `_previous()`（`checker.py:L39-45`）执行跨轮模运算回溯。设某一资源事件序列长度为 $m$、并发容量（炮数或同名卡槽数）为 $c$、单轮总时长为 $D$、过场时长为 $T_{\text{tr}}$（当 `repeat=True` 且覆盖完整第 1–20 波时，$T_{\text{tr}} = \text{ROUND\_TRANSITION\_CS} = 599\text{ cs}$，对应 `physics.py:L24`；否则为 `0`）。

对第 $i$ 次使用（$0 \le i < m$），其同一 FIFO（先进先出）槽位的上一次使用由整除取模给出：

$$q, j = \operatorname{divmod}(i - c, m), \qquad t_{\text{prev}} = t_j + q \cdot (D + T_{\text{tr}})$$

当 $q < 0$ 且 `repeat=False` 时返回 `None`（局部片段不作跨轮回绕）。否则，复用裕度（`margin_cs`）为：

$$\Delta_i = (t_i - t_{\text{prev}}) - \text{CD}$$

其中玉米炮 $\text{CD} = 3475\text{ cs}$（`physics.py:L21`），其余卡牌冷却见 `CARDS`（`checker.py:L23-26`）。该公式即使在**炮数大于单轮总炮数**（$|q| \ge 2$）时仍成立，统一覆盖 [03-orbit-and-rhythm-theory.md](../knowledge/03-orbit-and-rhythm-theory.md) 的跨轮复用不等式。

### 2.3 屋顶多轮相位展开

平地场地中，发炮提前量只取决于目标格，因此 `_cobs`（`checker.py:L159-207`）按发射时刻排序即可。但屋顶场地中，飞行时间还取决于**当前轮到哪一门炮（炮尾列 `tail`）**；而 AvZ2 的 `RoofFire` 按请求（生效）顺序 FIFO 预约炮位，当单轮炮数 $m$ 与场地总炮数 $c$ 不整除时，每一轮同一逻辑炮位分配到的物理炮尾列都会发生循环漂移。

若仅检查第 1 轮，极易漏掉「第 1 轮不撞冷却、第 $k$ 轮撞冷却」的隐蔽缺陷。`_cobs` 的展开策略（`checker.py:L166-184`）如下：

$$\text{turns} = \begin{cases} \dfrac{c}{\gcd(m, c)}, & \text{屋顶且 } \text{repeat} = \text{True} \\ 1, & \text{其余情况} \end{cases}$$

对每次发炮 $i$ 及其前驱炮 $j = (i - c) \bmod m$，遍历全部相位 $k \in [0, \text{turns})$，取出该相位下承担这两发炮的同一物理炮 `cob = cobs[(i + k * m) % c]`：

$$\Delta_{i,k} = \bigl(h_i - f(\text{row}_i, \text{col}_i, \text{tail}_{i,k})\bigr) - \bigl(h_{\text{prev}} - f(\text{row}_j, \text{col}_j, \text{tail}_{i,k}) + 3475\bigr)$$

消去相同的 `base` 常数项后，真正随相位 $k$ 变化的量是**不同炮尾列阈值（515 / 499 / 511 `px`）引起的相对飞行差**：

$$\Delta_{i,k} = (h_i - h_{\text{prev}} - 3475) - \bigl(\delta(\text{aim}_i, \text{thr}_{i,k}) - \delta(\text{aim}_j, \text{thr}_{i,k})\bigr)$$

其中 $\delta(\text{aim}, \text{thr}) = \max\!\bigl(0, \lceil(\text{thr} - \text{aim}) / 32\rceil\bigr)$。

**算例（已通过 `physics.flight_cs` 实算核验）**：设屋顶 4 门炮，炮尾列依次为 `[2, 1, 5, 6]`；单轮共 6 发炮，故 $\text{turns} = 4 / \gcd(6, 4) = 2$。假设第 0 发落点 `col = 8.5`（`aim = 680`），第 4 发在 `3475 cs` 后落点 `col = 6.25`（`aim = 500`）：

```text
  相位 turn = 0 : 分配炮 (2, 2) [尾列 2, 阈值 499]
    f(8.5) = 362 cs,  f(6.25) = 362 cs  ──► 飞行差  0 cs  ──► margin =  0 cs (通过)

  相位 turn = 1 : 分配炮 (4, 5) [尾列 5, 阈值 515]
    f(8.5) = 369 cs,  f(6.25) = 370 cs  ──► 飞行差 +1 cs  ──► margin = -1 cs (撞冷却 P0!)
```

由于 `500` 介于 `499` 与 `515` 之间，第 1 轮恰好擦边通过，而第 2 轮轮换到尾列 5 后，发射提前 1 `cs` 即触发冷却违例（`P0`）。一次相位展开即可穷举全部可能循环相位，避免漏报。

此外，`_cobs()`（`checker.py:L159-207`）将轮内违例与完整轮跨界违例显式拆分：

- **轮内或局部片段违例**：仍报 `P0` `COB_CD`。
- **完整轮跨界回绕违例（`w20 -> w1`）**：当跨越轮数 $r = -\lfloor (i - c) / m \rfloor > 0$ 且存在过场时间 `transition_cs` 时，独立归类为 `P0` `COB_CD_WRAP`，并直接给出满足闭环所需的最小第 20 波时长：

$$\text{min\_w20\_len\_cs} = L_{20} + \left\lceil \frac{-\Delta_{\text{worst}}}{r} \right\rceil$$

每向第 20 波多延 1 `cs`，每次跨界均额外获得 1 `cs` 冷却余量，便于策略作者区分「阵型轮内硬伤」与「仅需拖长 `w20` 收尾即可闭合的跨轮约束」。

### 2.4 存冰精确调度与现种预留算法

白昼存冰（`op.stored=True`）消耗的是「预存冰菇 + 开局临时存冰 + 后期补种冰菇」，不直接按每次唤醒扣除冰卡冷却。调度内核 `stored_ice_schedule()`（`physics.py:L40-74`）与账本封装 `_ice_stock()`（`checker.py:L48-90`）联合给出带现种冰预留约束的绝对时钟下界队列：

- **初始存量与空位口径**：`stock = len(asleep) + plan.temp_ice`（开局场上沉睡冰菇数加上头部声明的已备好临时存冰格数 `temp_ice`）；`empty_slots = max(0, len(spare) - plan.temp_ice)`，避免把已计入 `temp_ice` 的唤醒坐标重复视作开局空位。
- **闲置冰卡口径**：`idle_card_slots = max(0, slots - empty_slots)`，反映开局受限于空位数量而无法立即投入补冰的冰卡槽数。
- **无存冰格兜底**：初始空位队列为 `vacancies = [0] * empty_slots + hits[:stock]`。若未声明任何存冰格（`vacancies` 为空），取 `ready = max(0, hit)`，使该次补冰必然晚于 `needed_by_cs = hit - coffee_lead`。
- **现种冰禁区跳过**：`reservations` 初始纳入全部白昼现种冰的种植时刻 `direct_uses`。对每次需补冰的唤醒，扫描每组连续 `slots` 次已预留用卡 `[first, last]`；当 `last - first < cd` 且 `last - cd < ready < first + cd` 时，表明当前时刻落入已被 `slots` 张冰卡占满的禁区，直接跳至 `ready = first + cd`，随后用 `insort(reservations, ready)` 写回预留队列。
- **格位回填与延迟传递**：若 `vacancies` 非空，补冰完成唤醒前仍占用格位，因此回填 `vacancies.append(max(hit, ready + coffee_lead))`；即使本次唤醒已经超期，仍向后传递延迟就绪时刻。
- **条数守恒与缺口口径**：函数退出前强制执行 `assert len(schedule) == max(0, len(hits) - stock)`；逐次输出 `margin_cs = needed - ready` 与 `deficit_cs = max(0, ready - needed)`。

当 `deficit_cs > 0` 时，`_ice_stock()` 对首次缺冰报 `STORED_ICE_DEFICIT`（`P1`）。对循环完整轮次（`plan.repeat=True`），若标称唤醒均未缺冰，继续强制校验**稳态周期速率守恒**：

$$(\text{demand} + \text{len}(\text{direct})) \times 5000 \le \text{slots} \times (D + T_{\text{tr}})$$

同时，若开局满存冰（`empty == 0`）、双冰槽、`w1–w3` 冰卡全闲置且总需求大于初始库存，给出 `ICE_STOCK_IDLE`（`P2`）提示。

### 2.5 波长双端边界、压力情景与无巨人冰车上界

单一标称波长在缺少红眼/白眼巨人的出怪池中极易出现**提前刷新漏报**：当波内灰烬迅速打穿剩余 50%–65% 血量阈值时，原定 `1200–1800 cs` 的波次会塌缩至 `601 cs`（`w9`/`w19` 塌缩至 `1346 cs`），瞬间击穿炮与卡的复用冷却。反之，慢刷新与超时延后会放大跨波巨人的前线推进距离。

`_bounds()`（`checker.py:L210-253`）依据 [Board.cpp L5403-5513](https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/325b2229a7225d73870bb69322eefcda3a45bf8d/Lawn/Board.cpp#L5403-L5513) 与 [02-spawning-refresh-and-board.md](../knowledge/02-spawning-refresh-and-board.md) §4.1，为每波确定 `[min_len, max_len]`（显式 `len_min`/`len_max` 优先，并保证 `0 < len_min <= wavelength <= len_max`）：

| 波次类型 | 最早激活下界（轻压 / 达标后） | 最迟超时上界 | 反编译机制依据 |
| :--- | :---: | :---: | :--- |
| 普通波（`w1–8, 10–18`） | `min(len, min(2500, max(401, trigger) + 200))`（最早 `601 cs`） | `max(len, 3099)` | 401 `cs` 起测 50%–65% 余血，触发后置 200 `cs` 倒计时；超时上限 `2500 + 600 - 1` |
| 大波前收尾（`w9, w19`） | `min(len, min(4500, max(401, trigger) + 200) + 745)`（最早 `1346 cs`） | `max(len, 5245)` | 需清零或达 `4500 cs` 上限，再以 `750 cs` 大波预警替换末尾 `5 cs`（`+745`） |
| 终波（`w20`） | `min(len, max(1, trigger))`（无 200 `cs` 倒计时） | `max(len, 5500)` | `Zombie.cpp:L7091-7161`：清场立即结算，最长 `5499 + 1 cs` |

CLI 选项 `--pressure` 提供五档情景：`auto`（默认，保留计划出怪表同时按轻压探测短波与超时探测长波）、`nominal`（省略端点等于标称值）、`GG`（保留双巨人，按受击一路集中最重巨人累计 35% 扣血或清零时刻估算 `trigger`）、`0G`（剔除红眼）与 `00`（剔除双巨人）。

在拿到全部波次的 `[min_len, max_len]` 后，引擎同步执行双端复验，并在无巨人情景（`pressure == "00"`）下追加冰车碾压上界附注：

1. **左端短波资源复验（`_probe_resources`, `checker.py:L256-299`）**：以每波 `min_len` 重建绝对时钟并重排发炮/用卡顺序，独立复算炮 FIFO、卡槽与存冰账本，将结果写回 `pessimistic_margin_cs`。凡标称通过但短波跌破零者，报 `P1` `EARLY_REFRESH_COB_CD`、`EARLY_REFRESH_CARD_CD` 或 `EARLY_REFRESH_STORED_ICE_DEFICIT`；若波内操作时刻大于 `min_len`，另报 `P1` `EARLY_REFRESH_OVERRUN`。
2. **右端长波前线复验（`_right_front`, `checker.py:L606-638`）**：当任意波 `max_len > wavelength` 时，按各波 `max_len` 累积长时钟 `long_start` 并重排冰点，沿长轨道推进跨波残血巨人直至保证致死或首次触线；仅在名义轨道未报 `SMASH_LINE` 的新触线处报 `P1` `LATE_REFRESH_SMASH_LINE`。
3. **无巨人冰车清除上界（`zomboni_crush_time` / `zomboni_wave_upper_bound` / `_crush_limits`）**：
   - `zomboni_crush_time(contact_x, wave=1)`（`physics.py:L322-338`）从冰车最左出生点出发，先倍增后二分求解满足 `int(_zomboni(x, t)) + 10 <= contact_x` 的首个整数 `cs`（含曲线减速段截断检验）。
   - `PlantTarget` 与 `_targets(board, row, *, crush=True)`（`physics.py:L347-379`）从第 9 列向左提取首个可碾压目标（南瓜头优先且无视梯子；碾压模式跳过种子 ID `{2, 17, 20, 27}` 樱桃/窝瓜/辣椒/三叶草及清醒的 `{14, 15}` 寒冰菇/毁灭菇；非碾压啃食模式则跳过地刺/地刺王与带梯子格位）。
   - `zomboni_wave_upper_bound(board, wave=1)`（`physics.py:L382-394`）汇总各陆路最早接触时刻，取全路最小值 `zomboni_upper_bound_cs`。
   - 当 `pressure == "00"` 时，`check_plan`（`checker.py:L883-884`）调用 `_crush_limits()`（`checker.py:L742-765`），将对应波或前序含冰车短波的 `zomboni_upper_bound_cs` 与最紧格位附注写入各条 `EARLY_REFRESH_*` 告警（`EARLY_REFRESH_OVERRUN` 仅看本波不跨波继承）。

---

## 3 零步进物理包络与几何命中算法

### 3.1 多段不交冰窗等效步行积分

僵尸在原版代码中同时维护独立的冻结倒计时与减速倒计时（并发递减，非串行叠加）。`_motion_windows()`（`physics.py:L405-419`）按时间顺序扫描冰菇命中序列 `ice`，将 $[0, +\infty)$ 切分为一组互不相交的非冻结运动窗 `(start, end, rate)`：

- **冻结持续时间**：若当前命中落在减速期内（`hit < cold`），或处于冰瓜行且考察快端（`winter and not slow`），视为二冻，冻结时长取 `299 cs`（未减速）/ `399 cs`（已减速）；否则视为首冻，取 `399 cs` / `599 cs`（源码对应 `duration - 1`，即 `300/400/600` 减 1）。
- **减速覆盖时间**：每次用冰后统一续写 `cold = hit + 1999`（`CHILL_CS = mechanic("ice_chill_total") - 1`，`physics.py:L399`）。
- **窗口内速度因子**：
  - 慢端（`slow=True`）且位于冰瓜行：假定持续冰瓜溅射，全非冻区间取 `rate = 0.5`。
  - 其余情形：仅在 `thaw < cold` 区间取 `rate = 0.5`，解冻且减速结束后的区间取 `rate = 1`。

`walk_time(t, winter, ice, slow)`（`physics.py:L439-453`）对上述窗口直接积分，无需步进：

$$W(t) = \int_0^t r(\tau)\,d\tau = \sum_{(s,e,r)} \max\bigl(0, \min(e, t) - s\bigr) \cdot r$$

快端（左边界 `lo`）调用 `slow=False`（不依赖冰瓜溅射，允许提前解冻），慢端（右边界 `hi`）调用 `slow=True`（冰瓜行假设持续减速）。对撑杆、橄榄球与双色巨人（`SPEED` 表，`physics.py:L460`），位置包络直接化为：

$$x_{\min}(t) = x_0^{\text{lo}} - v_{\max} \cdot W_{\text{fast}}(t), \qquad x_{\max}(t) = x_0^{\text{hi}} - v_{\min} \cdot 0.47 \cdot \frac{N + 1}{N} \cdot W_{\text{slow}}(t)$$

其中 $0.47 \cdot (N+1)/N$ 为动画循环平均步速折算系数。注意：第 10、20 波旗帜波非特殊出生僵尸（非 `SPECIAL` 表）出生点统一右移 `FLAG_SHIFT = 40 px`（`physics.py:L267-275`）。

### 3.2 特殊僵尸分段闭式位置模型

其余特殊僵尸均在 `_position()`（`physics.py:L471-505`）中给出分段闭式解，彻底消除时间循环：

#### 3.2.1 冰车线性递推的等比通项

原版冰车在 $x > 700$ 时以 `0.25 px/cs` 匀速前进；在 $400 < x \le 700$ 区间每 `cs` 满足一阶线性递推 $x_{k+1} = 0.9995\,x_k + 0.1$；到达 $x \le 400$ 后以 `0.1 px/cs` 匀速滑行。`_zomboni()`（`physics.py:L311-319`）通过不动点代换 $x^* = 200$（满足 $200 = 0.9995 \times 200 + 0.1$）化出等比数列闭式通项：

$$x_k - 200 = 0.9995^k (700 - 200) \implies x_k = 200 + 500 \times 0.9995^k$$

减速段总时长上限为 $k_{\max} = \lceil \ln(0.4) / \ln(0.9995) \rceil = 1833\text{ cs}$（此时 $x \approx 399.91\text{ px}$）。给定任意 $t$：

- 若 $t \le t_{\text{flat}} = 4(x_0 - 700)$：$x(t) = x_0 - 0.25\,t$。
- 否则令 $\tau = t - t_{\text{flat}}$、$k = \min(\tau, 1833)$：$x(t) = 200 + 500 \times 0.9995^k - 0.1(\tau - k)$。

#### 3.2.2 矿工、海豚与舞王伴舞

| 僵尸 | 关键分段逻辑 | 源码位置 |
| :--- | :--- | :--- |
| 矿工（`digger`） | 左端按 `0.68 px/cs` 地下直行并在 `9 px` 截断；右端取地下直行（`0.66`）与破土掉头后回走（转弯时刻 `turn = (lo - 10)/0.68` 加 `130 + 350 cs` 后以 `0.12 px/cs` 折返）的最大值 | `physics.py:L474-478` |
| 海豚（`dolphin`） | 泳前自由游动 → `x = 720` 入水停顿（快端 `282 cs` 免疫冰冻时机；慢端允许每次冰菇额外延长 `299 cs` 并拉长停顿基值至 `563 cs`）→ 跃起位移 `-70 px` 后以骑行速度推进 | `physics.py:L479-493` |
| 舞王（`dancing`） | 滑步（`300–311 cs`）加首次举手（`SUMMON = 342 cs`）与 `200 cs` 停顿；快端仅在 `SUMMON + 200` 后恢复 `0.45 px/cs` | `physics.py:L496-503` |
| 伴舞（`backup`） | 横坐标相对舞王左右扩 `BACKUP_OFFSET = 100 px`；破土埋深 `backup_rise(t)`（`physics.py:L242-257`）随冰菇停滞最早/最晚召唤时刻，在 `RISE_CS = 150 cs` 内从 `200 px` 线性归零（已破土者免疫冰冻） | `physics.py:L237-257,496-503` |

#### 3.2.3 矿工穿地左界与同刻区间并集覆盖

常规包络仅判某发爆炸是否全覆盖区间，但在矿工破土前（`State 32`，不受减速与冰冻影响），战略关键往往在于「左界最快的矿工是否滑出最左炸点」。

- **左界安全列逆算（`digger_tunnel_boundary`, `physics.py:L284-305`）**：当 `t >= 0` 且 `left = lo - DIGGER_FAST * t >= DIGGER_TURN`（`10 px`）时认定仍处于地下 `State 32`。在当前爆点水平半径 `gap >= 0` 下，反演允许的最大爆心横坐标 `max_cx` 与对应浮点列 `max_col`：

$$\text{max\_cx} = \lfloor x_{\text{left}} \rfloor + o_x + w + \text{gap}, \qquad \text{max\_col} = \frac{\text{max\_cx} - x_c(0)}{80}$$

其中 $x_c(0)$ 为 `blast_center(0, plant)[0]`。函数同时返回平地等宽条件下的可覆盖闭区间 `hit_x = (cx - gap - ox - width, cx + gap - ox)` 及左界裕度 `left_margin_px = max_cx - cx`。

- **同刻多爆区区间并集判定（`_digger_risks`, `checker.py:L461-507`）**：同一时刻若有多发炮击或灰烬落向同一陆路（且该行未获后场自动覆盖），引擎收集所有与矿工区间 `[lo, hi]` 相交的 `hit_x`，按左端升序推进并集游标 `cursor`：初始 `cursor = lo`，遇 `start <= cursor` 则更新 `cursor = max(cursor, end + 1)`，遇空洞立即 `break`。若 `cursor > hi`（无空洞全覆），将本行加入 `cleared` 免审后续炸点；若 `cursor > lo`（左界已被本刻联合覆盖），压制本刻左界告警。遇火爆辣椒时直接将本行加入 `cleared`。否则对所有左界失守且与矿工相交（或 `op.col > 3`）的操作报 `P1` `DIGGER_TUNNEL_LEFT_MISS`。

### 3.3 小鬼离散抛物线与单轨迹啃穿分析

#### 3.3.1 双极值高度包络

巨人投掷的小鬼在空中按离散求和式下落，初始高度 `88 px`、水平速度固定 `3 px/cs`、重力加速度 `g = 0.05 px/cs²`。`imp_envelope()`（`physics.py:L527-540`）通过 `_imp_arcs()`（`L508-516`）对父辈位置区间 `parent = (x_lo, x_hi)` 的两个端点分别计算投掷目标距离：

- 平地：`distance = max(40, x - 360)`
- 屋顶：`distance = max(-140, x - 360 - 180)`（左移 180 `px`）

由于原版投鬼存在最大 `100 px` 的随机短投偏移，若 `distance > 140` 则再补充 `distance - 100` 一档，共形成最多 4 条候选轨迹。每条轨迹的初速度、落地时刻与位置/高度为：

$$v_z = \frac{0.05}{2} \cdot \frac{d}{3}, \qquad b = v_z - \frac{0.05}{2}, \qquad t_{\text{end}} = \left\lceil \frac{b + \sqrt{b^2 + 2 \times 0.05 \times 88}}{0.05} \right\rceil$$

取 $t = \min(t_{\text{end}}, \text{elapsed})$：

$$x_{\text{air}}(t) = x - 133 - 3t, \qquad h(t) = \max\!\left(0,\; 88 + v_z t - 0.05 \frac{t(t+1)}{2}\right)$$

落地后（$\text{elapsed} > t$）左界允许以 `IMP_SPEED = 0.37 px/cs` 立即向左行走，右界允许滞留原地。函数返回横向外包络 `[min_x, max_x]` 及高度双极值 `h_min`、`h_max`。

在几何判定 `_span()` 与 `_coverage()`（`physics.py:L113-143,193-232`）中，利用高度区间进行**非对称双极值分类**，示意图见第 1.2 节图 `ir-envelope-geometry.svg`：

- **判 `full`（取极值交集）**：要求在 `h_max` 与 `h_min` 两个高度端点处**同时满足** `full`（等效水平弦长取 `min(gap(h_max), gap(h_min))`）。由于纵向距离 `dy(h) = max(0, top(h) - cy, cy - bottom(h))` 对 `h` 具有准凸性，最大值必然落在区间端点，因此两端点均 `full` 即蕴含区间内任意中间高度均 `full`。
- **判 `miss`（取区间并集）**：构造同时覆盖最高顶边（由 `h_max` 决定）与最低底边（由 `h_min` 决定）的合并纵框；只有该并集仍与爆炸圆无交集时，才判为 `miss`。
- **其余情况**：一律保守归入 `partial`。

#### 3.3.2 单轨迹啃穿窗口（`imp_eat_windows`）

外包络矩形用于快照展示与粗筛，但会丢失不同轨迹之间的 `(x, h)` 配对关系。为准确审计投鬼啃穿风险，`imp_eat_windows()`（`physics.py:L616-648`）保留每条候选轨迹的独立运动学状态，并返回按最早啃穿时刻排序的 `ImpEatWindow` 元组（`physics.py:L557-584`）：

- **投掷边界截断**：若 `max(parent) <= THROW_X`（`400 px`，`L402`），宽包络内已不存在合法投掷起点，直接返回空元组；否则将起点端点截断为 `max(x, THROW_X)`。
- **继承巨人减速与空中免冻**：小鬼出生时继承巨人剩余减速计时器（`cold = max([0] + [hit + CHILL_CS - land for hit in hits if hit < land])`）；空中阶段仅消耗减速倒计时而不受冻结影响，落地后的用冰序列 `ground = tuple(hit - land for hit in hits if hit >= land)` 传入 `_motion_windows()` 构建分段速度窗。
- **接触与啃穿积分（`_imp_contact`, `physics.py:L592-613`）**：以每 `4 cs`（减速 `8 cs`）造成 `4` 伤害（`EAT_DAMAGE = EAT_TICKS = 4`，`L553`）沿 `motion` 积分首个命中植物 `target` 的接触时刻 `contact_cs` 与啃穿时刻 `breach_cs`。接触步长使用 `ceil((x - threshold - 1) / (IMP_SPEED * rate))` 后，显式复核 `if int(x - IMP_SPEED * rate * delta) > threshold: delta += 1`，杜绝浮点边界差 1 `cs`。
- **啃穿后恢复推进**：`ImpEatWindow.position_at(now)`（`L571-584`）在啃食阶段保持静止，超过 `breach_cs` 后恢复按 `IMP_SPEED * rate` 向左行进，以供判定晚发炮击是否仍能拦截。
- **逐轨迹独立拦截（`_imp_risks`, `checker.py:L421-458`）**：按轨迹逐条检索 `hit >= g.throw` 的灰烬与炮击（跳过已通过后场审计的行），要求某发操作在该轨迹精确时刻的 `(x, altitude)` 处满足 `full` 且 `hit <= path.breach_cs`。任一轨迹未获保护即报 `P1` `IMP_EAT_WINDOW` 并附带 `safe_window_cs` 与超时时长 `overdue_cs`，绝不混拼不同轨迹的横坐标与高度。

### 3.4 屋顶四像素阶梯精确扫查

屋顶地形存在斜坡，原版爆炸判定中僵尸纵向偏移遵循 4 像素整数阶梯函数（`physics.py:L136`）：

$$\Delta y(x) = \left\lfloor \max\!\bigl(0,\; 440 - (x + 40)\bigr) \times 0.25 \right\rfloor$$

区间 $x = 392\text{–}401\text{ px}$ 上的 4 像素等高台阶分布见第 1.2 节图 `ir-envelope-geometry.svg`（其中 `392` 为 `2 px`，`393–396` 为 `1 px`，`397–401` 为 `0 px`）。

若仅用区间 `[lo, hi]` 的最左端或最右端估算坡高，会因跨台阶错位 1–2 `px` 导致切边误判。`_coverage()`（`physics.py:L219-232`）先将水平范围裁剪至不可能脱靶的 `[cx - R - ox - width, cx + R - ox]`（越界部分记入 `miss`），再调用 `_roof_steps(lo, hi)`（`L164-168`）按每段严格等高的 4 `px` 台阶切分并扫查：

```python
while lo <= hi:
    end = hi if lo > 400 else min(hi, lo + (400 - lo) % 4)
    states.add(classify(lo, end))
    lo = end + 1
```

子区间 `[lo, end]` 内坡高 $\Delta y$ 恒为常数，只需验证左右端点 `lo` 与 `end` 即可得出该台阶的精确命中状态；将全部台阶的状态聚合后，全同则返回该状态，混合则返回 `partial`。该算法复杂度仅正比于受波及区间宽度除以 4（通常几十次常数时间调用），实现与游戏整数截断 **100% 对齐**，且无需逐帧步进。

> [!TIP]
> 在 `_span()`（`physics.py:L137-140`）中，代码刻意以 `oy + int(y - altitude)` 整体截断，而非分别截断 `y` 与 `oy`，以复刻原版 `Rect` 对 `mY + mBodyY` 求和后向零取整的行为（尤其在跨越零点时）。

### 3.5 巨人跨波血量双界与条件投掷

红眼巨人（`giga`, 6,000 `HP`）与白眼巨人（`garg`, 3,000 `HP`）常跨越多个波次存活。`_giants()`（`checker.py:L368-418`）维护 `Giant` 数据类（`checker.py:L337-350`），同时追踪两条独立的累计伤害界：

- **乐观累计伤害 `damage`**：任何非 `miss` 的灰烬或炮击（含 `partial` 切边）均累加 `ASH_DAMAGE = 1800`，上限不超过自身 `HP`。
- **保证累计伤害 `guaranteed`**：仅当判定为 `full` 时才累加 `1800`，上限同样不超过自身 `HP`。

这两条界共同驱动三类关键推断：

1. **条件投掷（`checker.py:L399-406`）**：仅当巨人已跨过半血（`HP/2 < damage < HP`）、未在本轮轰炸中必然死亡，且右界仍满足 `x[1] > 400` 时，才调度一次投鬼时刻。投掷动画需累计 `105 cs` 的等效动作时间，由 `throw_time()`（`physics.py:L422-435`）沿 `_motion_windows()` 积分求得（冻结期间暂停、减速期间半速），并冻结该巨人之后的位移起点 `origin`。
2. **砸线警报（`checker.py:L377-382`）**：当 `int(x[0]) <= smash_line`（防线接触点减巨人攻击偏移 `-30 px`，含临时垫材推前后的前沿）时记录 `SMASH_LINE`（`P1`）。若某巨人乐观上已死（`damage >= HP`）但因存在 `partial` 尚未被保证击杀（`guaranteed < HP`），保留其追踪直至首次触及防线（`checker.py:L412-414`）。
3. **收尾波自然输出校准与终波门禁（`_lane_output` / `_natural` / `_ending`, `checker.py:L641-739`）**：在第 9、19、20 波结束后，除静态 `io_level` 外，按单怪射程模型沿波内时长解析计算两档自然输出：
   - **`natural_damage`（保守无滞留自然输出）**：仅累计快慢两端均处于武器射程内且尚未触线的完整攻击次数（瓜类预留 `120 cs` 投掷瞄准与飞行延迟）。
   - **`sustained_damage`（持续前线拖延输出估计）**：在目标于接触线持续受阻且处于武器射程内的条件下，累计整波可达输出（短程喷菇/忧郁菇若接触线超出射程则退化为 `natural_damage`）。
   - **分级口径**：若 `damage + sustained_damage < HP` 且 `io_level == 0`，报 `P0` `ENDING_DAMAGE`；若 `damage < HP` 但 `io_level >= 1` 或 `sustained_damage` 可补足缺口，降级为 `P1` `ENDING_NATURAL_OUTPUT` 并标注仍需核对拖延与索敌；若 `damage >= HP > guaranteed`，报 `P1` `ENDING_PARTIAL`。对于第 20 波，若 `guaranteed + natural_damage < HP` 且波内无显式 `ending_cleanup` 补炮，额外报 `P1` `W20_MANUAL_ENDING`，显式标出脚本尚未具备终波无人值守能力。

### 3.6 操作双边安全窗与微延迟抖动检验

单点通过检查无法区分「余量 80 `cs` 的稳健操作」与「差 1 `cs` 即漏怪的悬崖操作」。[windows.py](../../src/agents_vs_zombies/compiler/windows.py) 在不引入时间步进循环的前提下，以每个核心操作（炮、灰烬、冰）的名义生效时刻 `op.t` 为中心，通过**分段二分搜索**反求双边安全时刻窗 `[t_min, t_max]`：

1. **目标集合与合法边界**：
   - **炮与灰烬**：收集名义时刻已被该操作全覆盖（`full`）的目标集合（含同波目标、跨波巨人与已投掷小鬼）；搜索区间 `begin = op.t - jitter if op.t < 0 else 0`、`end = wavelength`（波前负时刻不纳入未出生的本波僵尸；`w20` 消珊瑚按 `Board.cpp:L4826-4829` 限定在 `200..249` 或 `< 200`）。
   - **寒冰菇**：先构造 `_ice_guard()`（`windows.py:L87-115`），校验移冰后本波既有全覆盖灰烬/炮击是否仍保持全覆盖；再遍历活跃巨人，跳过在名义时刻已触线的巨人（避免被既有 `SMASH_LINE` 坍缩为空窗），对未触线巨人用 `first_true(..., start=max(begin, op.t))` 求最早触线截止时刻。
2. **分段二分与延迟扣减**：
   - `_edge()`（`windows.py:L24-33`）在所有冰点、灰烬点及小鬼抛物线最高点/落地点（`imp_phases`, `physics.py:L519-523`）处切分单调子段，向左右两侧二分求取最远安全点 `left` 与 `right_raw`。
   - 计入原生生效延迟不确定度 `delay`：陆路炮 `empty_lane_delay = 3 cs`（`373..376 cs`，水路与屋顶为 `0`，屋顶尾列飞行范围单列于 `flight_cs`），白昼咖啡唤醒 `delay = 1 cs`（`298..299 cs`）。延迟从右界扣除：

$$t_{\min} = \text{left}, \qquad t_{\max} = \text{right}_{\text{raw}} - \text{delay}, \qquad m_L = t - t_{\min}, \qquad m_R = t_{\max} - t$$

若 $m_R < 0$，报 `P1` `ACTIVATION_DELAY`（生效延迟本身已超窗）。

3. **微延迟抖动鲁棒性（`--jitter-cs N`）**：
   - 当 `jitter_cs = N > 0`（如 `N = 2` 对应 `±20 ms`）时，引擎在两层执行对称探测：
     - **空间与时机层（`windows.py:L209-219`）**：验证 `op.t - N`、`op.t + N` 及叠加 `delay` 后均满足 `safe()`；若名义通过（`min(m_L, m_R) >= 0`）但余量小于 `N` 或端点失效，报 `P1` `FRAGILE_TIMING` 并给出精确 `safe_jitter_cs = min(m_L, m_R)`。
     - **资源复用层（`checker.py:L285-293`）**：由于相邻两次同槽发炮或用卡可能一迟一早产生最坏 `2N` 压缩，对标称轨与短波轨分别检查 `0 <= margin < 2N`，命中时同样报 `P1` `FRAGILE_TIMING` 并给出 `safe_jitter_cs = margin // 2`。

---

## 4 单向骨架降级原理

### 4.1 单向编译边界与产物纯净性

`codegen.py` 将已通过 `check-plan`（默认拒绝含 `P0` 错误的计划，除非显式传入 `allow_errors=True`）的 `WavePlan` **单向降级**为纯净原生 AvZ2 C++20 脚本（仅 `#include <avz.h>` 与 `<vector>`）。

选择单向降级而非双向 AST 同步，原因在于两层抽象职责不同：离线 IR 表达的是静态最坏情形的定时骨架，而实战无尽脚本往往需要人工补充动态条件分支（例如根据有无红眼切换收尾、根据阳光与冷却动态换炮、应对偶发抢吃）。单向生成后在 `AScript()` 末尾明确留下两行 `TODO` 注释，让开发者自由接管后续精细调优，而无需维持脆弱的 C++ 反向解析器。同时 `render()`（`codegen.py:L311-312`）校验生成脚本的动作计数与原计划总操作数相等，且屋顶 FIFO 时间线 `Counter` 全部清零核销。

### 4.2 屋顶预约补偿与发炮保护

- **屋顶提前 `387 cs` 预约**：`ROOF_REQUEST_LEAD = 387`（`codegen.py:L22,207-217`）。AvZ2 的 `aCobManager.RoofFire` 内部会自动按「`387 - 实际飞行时间`」延迟发射，因此生成脚本只需在 `op.t - 387` 处统一发起请求，并附带注释标明按 FIFO 估算的炮尾列、真实发射时刻与飞行时长（`codegen.py:L215,301`）。
- **非阻塞 `SafeFire`**：`_fire_helper()`（`codegen.py:L62-91`）在发炮前通过 `GetRecoverList()` 检查可用炮数；屋顶模式下额外查询 `GetRoofRecoverList(drop.col)`，避免「预约时刻尚在冷却、但延迟发射时刻已就绪」的炮被误判跳过。无可用炮时静默跳过，防止整个脚本抛异常或卡死。

### 4.3 选卡推导门禁与载体探测

- **选卡推导与硬门禁**：`_selection()`（`codegen.py:L39-52`）仅收入计划实际用到的卡牌；当某卡在 `slots` 中声明 `>= 2` 时自动追加模仿者 `AM_*`。若模仿者超过 1 张或总卡数超过 10 张，直接抛 `ValueError` 硬中断生成。
- **载体前置探测**：`_support_helper()`（`codegen.py:L145-154`）生成 `SafePoolPlant` 与 `SafeRoofPlant`，在种植主卡前先探测当前格是否已有睡莲/花盆，缺失且可种时自动补放，杜绝水路与屋顶漏种载体。
- **模仿者垫材兜底**：`_plant_helper()`（`codegen.py:L130-142`）在存在双垫材卡时，以原卡类型调用 `AAsm::GetPlantRejectType` 检测落点合法性，若原卡冷却中则回退至模仿者卡槽种植。
- **收尾去矿工优化**：当波次 `ending_cleanup` 未显式点名矿工且后场已覆盖曾哥时（`_ignore_digger()`, `codegen.py:L202-205`），生成的 `HasCleanupThreat(true)` 会忽略残留矿工，避免无谓消耗尾炮。

---

## 5 刻意近似、边界假设与可指错清单

本章完整列出引擎当前**刻意保留或尚未精细化**的假设与近似。欢迎评审者结合实战样本指出某条近似在具体阵型下引发了漏报或过度误报。

### 5.1 核心建模近似与触发场景

| # | 当前近似 / 假设 | 源码位置 | 触发偏差的实战场景 | 潜在改进方向 |
| :-: | :--- | :--- | :--- | :--- |
| 1 | **条件存活与无阻挡假设**：不模拟啃食停滞、随机索敌、弹坑阻挡、吸梯及植物被毁 | `physics.py:L464-467`（`position` 文档声明） | 无炮/低频炮依赖高坚果滞留或南瓜头抗伤拖延的阵型；毁灭菇留坑导致后续无法补种 | 引入可选的「显式阻滞事件」IR 节点，而非回到全量逐帧模拟 |
| 2 | **小鬼展示外包络与单轨迹啃穿分轨**：展示态 `imp_envelope()` 仍返回矩形外包络 `[x_min, x_max] × [h_min, h_max]`，丢失 `(x, h)` 逐轨迹配对相关性；而啃穿判定 `imp_eat_windows()` 已改为保留最多 4 条候选轨迹各自独立追踪 | `physics.py:L527-540,L616-648` | 快照覆盖表与 `BLAST_COVERAGE` 对高低飞极端组合仍略保守（易从 `full` 退化为 `partial`） | 若需对齐快照展示与啃穿口径，可将快照覆盖表亦切换为逐轨迹交并判定 |
| 3 | **屋顶小鬼平飞近似**：`imp_envelope(..., roof=True)` 与 `imp_eat_windows()` 均沿用目标距离左移 `180 px` 的平飞公式，忽略斜坡地面实时抬升对飞行终止条件的影响 | `physics.py:L510,L587-589,L635` | 屋顶前场偏高或极端远投场景，落地时刻与地面坡高存在数 `cs` 偏差 | 按斜坡高度函数求解离散落地步数 `t_end` |
| 4 | **巨人双界独立计数与自然输出脱离投鬼**：`damage` 与 `guaranteed` 各自上限截断；条件投掷仅看 `ASH_DAMAGE`，不计冰瓜/曾哥等自然输出提前触发半血投鬼 | `checker.py:L390-406` | 存在高 IO 行的阵型中，自然输出可能使巨人早于炮击跨过半血并提前投鬼，或改写冰冻中断窗口 | 为 `io_level > 0` 的行引入按时间累加的保守自然输出伤害区间 |
| 5 | **伴舞仅按首次召唤建模**：`backup_rise()` 仅追踪舞王首次举手召唤，不模拟周期性二次、三次补召 | `physics.py:L242-257` | 长波长（如 `> 1200 cs`）拖延波次中，残存舞王二次召出的伴舞位置与破土时机不在包络内 | 扩展为按召唤周期生成的波内多段破土区间 |
| 6 | **未模拟海豚跃起与非冰冻减速源**：海豚慢端按每次冰菇统一加 `299 cs` 处理，未计入水路魅惑/黄油/大蒜改道等交互 | `physics.py:L491-493` | 含玉米投手定身、大蒜改道或特定卡时机免疫的泳池阵型，海豚位置右界偏宽松 | 按实际入水时刻细分冰冻是否命中跃起免疫帧 |
| 7 | **投鬼啃穿忽略自然输出清鬼**：`_imp_risks()` 仅检查显式灰烬与炮击 `blasts` 是否命中，未计忧郁菇、大喷菇、瓜类等自然输出清鬼 | `checker.py:L421-458` | 若后场尚未达到 `rear_coverage` 严格全覆条件但局部火力足够清鬼，可能报出偏保守的 `IMP_EAT_WINDOW` | 结合局部火力剖面为单轨迹啃穿补充可选的自然输出估算提示 |

### 5.2 资源调度、压力情景与边界盲区

| # | 当前近似 / 假设 | 源码位置 | 触发偏差的实战场景 | 潜在改进方向 |
| :-: | :--- | :--- | :--- | :--- |
| 8 | **存冰仍按总池调度、未绑定具体格位**：`stored_ice_schedule()` 与 `_ice_stock()` 已引入 `temp_ice` 与现种冰 `reservations` 预留槽区间调度，但未绑定具体 `(row, col)` 坐标冲突与弹坑阻挡 | `physics.py:L40-74`、`checker.py:L48-90` | 多处指定格位交替补冰且与核坑/临时植物争格时，可能存在局部格位冲突未检出 | 增加格位级占用时间表与核坑 `18000 cs` 生命周期追踪 |
| 9 | **陆路空行 `0..3 cs` 延迟按保守全扣处理**：`windows.py` 与 `flight_cs` 已对全部陆路炮计入 `3 cs` 右界扣减，但未区分目标行实时是否有怪（空行与非空行同口径） | `physics.py:L77-79`、`windows.py:L131-143` | 有怪必落于 `373 cs` 的极限陆路炮可能多报 `1..3 cs` 的 `ACTIVATION_DELAY` 或 `FRAGILE_TIMING` | 结合快照行内是否有必存目标区分「必占行（0 延迟）」与「可能空行（0..3 cs）」 |
| 10 | **双色巨人换炮策略仅作提示**：检测到任意发炮即发 `COB_SWAP`（`P2`），未自动核验 `320 + 625 = 945 cs` 换炮窗口的可行性 | `checker.py:L205-206` | 依赖「炸完现种现补」替代 `3475 cs` 装填的高速阵型，需人工核查阳光与无巨人窗口 | 增加显式换炮 IR 节点并校验 `945 cs` 与阳光消耗 |
| 11 | **收尾与阳光不计自然收入**：`_resources()` 仅累加计划中显式及隐式卡牌支出，不模拟向日葵/天降阳光/小阳光菇收入 | `checker.py:L150-156` | 极长多波循环或频繁补冰/补垫材的阵型，静态 `sun_balance` 会偏悲观 | 支持可选的阳光产出率配置（仅作保守提示） |
| 12 | **压力情景估算缺少出怪数量权重**：`_bounds()` 基于种类表做轻压/重压单路集中假设，不还原随机出怪权重与多路血量分摊 | `checker.py:L210-253` | 中等出怪权重下，实际提前刷新时刻可能介于 `00` 与 `GG` 情景之间 | 结合 `average` / `internal` 权重的解析期望血量分布给出置信区间 |
| 13 | **持续自然输出依赖单怪滞留与无分摊假设**：`_natural()` 的 `sustained_damage` 假定目标停在接触线且未被杂兵分摊火力 | `checker.py:L667-707` | 冰瓜溅射受高密度杂兵抢目标，或前线垫材不足导致巨人提前砸毁植物时，实得输出低于估算 | 引入多怪密度折损系数并联动实测真机 `battle_report` 校验 |
| 14 | **安全窗固定其余事件与既有投鬼历史**：`add_windows()` 仅做单操作局部扫查，不联立求解多门炮同步平移的耦合可行域 | `windows.py:L118-220` | 多操作整体平移同一偏移量时可能仍可行，但单操作固定他项时显示较窄余量 | 增加同波协同偏移（群平移）探针 |
| 15 | **无巨人冰车上界仅作 `pressure="00"` 附注**：`_crush_limits()` 仅附注 `EARLY_REFRESH_*` 告警，不自动修改 `min_len` 或模拟冰道阻挡与非碾压清冰车 | `physics.py:L382-394`、`checker.py:L742-765,L883-884` | `auto` 模式下不输出冰车上界；`00` 模式下即使地刺王挡车，上界仍按无阻滞推进计 | 视需求在 `auto` 报告中增列只读参考字段，并区分地刺王拦车行 |

### 5.3 评审核查与反馈入口

评审者可按以下顺序快速复核本文每一项声明：

1. **校验数学与常量**：对照 [physics.py](../../src/agents_vs_zombies/compiler/physics.py) 中的 `ROOF_FLIGHT`、`ASH_DAMAGE`、`CHILL_CS`、`SPEED`、`empty_lane_delay` 与 [01-entities-and-numbers.md](../knowledge/01-entities-and-numbers.md)、[02-spawning-refresh-and-board.md](../knowledge/02-spawning-refresh-and-board.md) 中的来源标注。
2. **校验往返守恒与压测示例**：执行 `avz-agent plan convert examples/pe24.pvzt --to json` 与 `avz-agent check-plan examples/pe24.pvzt --detail --pressure auto --jitter-cs 2`，对比本文第 1.2 节、第 2 节与第 3.6 节口径。
3. **重点挑刺方向**：优先检查第 5 节表内编号 **1、2、4、7、12、13**——这六项最容易在极限无尽阵型（如极短波长、屋顶多炮循环、无红眼提前刷新、投鬼自然输出清场或依赖自然输出收尾）中触发包络偏差或估算误差。

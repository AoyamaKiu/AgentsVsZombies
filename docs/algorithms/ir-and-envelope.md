# IR 与闭式解析包络算法白皮书

本文面向外部评审者与算法协作者，完整拆解离线计划表示层（`.pvzt` / `WavePlan` IR）、零时间步进物理包络推演（`check-plan`）与单向骨架降级（`gen-script`）的核心公式、源码定位及工程近似。文中全部常量、公式与行号均核验自仓库源码，并在第 5 节集中摊开刻意近似与潜在盲区，便于逐条审校与指错。

相关总览与伴生专题：

- 总体架构与算法索引：[design-and-algorithms.md](../design-and-algorithms.md)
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

```text
  紧凑轨道文本 (.pvzt)  ──┐
                          ├─► 统一 WavePlan AST ──► 闭式解析推演 (check-plan) ──► PlanReport / 血量块
  结构化 JSON 计划 ───────┘    (含往返守恒校验)                  │
                                                                 │ (无 P0 阻塞)
                                                                 ▼
                                                 单向降级纯净 AvZ2 C++20 骨架 (gen-script)
```

源码职责与核心入口对应关系见下表：

| 层次 | 源码文件 | 核心数据结构 / 入口函数 | 关键约束 |
| :--- | :--- | :--- | :--- |
| 紧凑语法前端 | [pvzt.py](../../src/agents_vs_zombies/compiler/pvzt.py) | `parse_pvzt`（L174）、`dump_pvzt`（L280） | 仅支持效果轴；内置波段步进压缩 |
| 统一计划 IR | [ir.py](../../src/agents_vs_zombies/compiler/ir.py) | `PlanOp`（L27）、`WaveSpec`（L43）、`WavePlan`（L51） | 1-based 波/行/列；校验场地禁怪与合法格点 |
| 闭式物理引擎 | [physics.py](../../src/agents_vs_zombies/compiler/physics.py) | `flight_cs`、`walk_time`、`_coverage`、`imp_envelope` | 纯解析计算；无时间步进循环 |
| 资源与态势检查 | [checker.py](../../src/agents_vs_zombies/compiler/checker.py) | `check_plan`（L411）、`_cobs`、`_ice_stock`、`_giants` | 输出 `P0` / `P1` / `P2` 告警与快照 |
| 单向骨架生成 | [codegen.py](../../src/agents_vs_zombies/compiler/codegen.py) | `generate_avz2_script`（L340）、`_Generator`（L181） | 默认拒生 `P0` 阻塞计划；操作数守恒校验 |

表示层与计算层分离带来两项直接收益：

1. **显著压缩上下文体积**：仓库随仓示例实测字符数，[pe10.pvzt](../../examples/pe10.pvzt) 为 341 字符，较 [pe10.json](../../examples/pe10.json)（1,133 字符）压缩 **69.9%**；[pe24.pvzt](../../examples/pe24.pvzt) 为 437 字符，较 [pe24.json](../../examples/pe24.json)（1,481 字符）压缩 **70.5%**。主要压缩来自波头步进选择器（如 `w1~7%3,11~17%3`）、同行合并与省略默认键名。
2. **杜绝手算提前量错误**：计划只记录本波刷新后的**生效时刻**（`0 <= t <= wavelength`）。飞行时间、屋顶尾列延迟与咖啡豆唤醒提前量统一由编译器反推，消除操作轴与效果轴混用导致的 100 `cs` 或 373 `cs` 级偏移。

格式互转入口 `_cmd_plan_convert`（[cli.py](../../src/agents_vs_zombies/cli.py) L120–L138）内置**往返守恒断言**：序列化后重新解析得到的 `WavePlan` 必须与原 AST 严格相等，否则抛出 `Plan round-trip mismatch`，防止压缩逻辑静默丢操作。

> [!NOTE]
> `WavePlan.to_dict()`（`ir.py:L71-99`）会对连续同属性操作按行合并，但对无坐标冰（`col is None`）逐个保留独立字典（`ir.py:L214-217`），因为没有行号位串可用于表达多重性。

---

## 2 效果轴资源与跨轮复用算法

### 2.1 效果轴时间反推规则

所有资源账本在计入冷却与阳光前，先将生效时刻 `hit = wave_start + op.t` 反推为实际操作时刻。核心常量与函数位于 `physics.py` 与 `checker.py`：

| 操作类型 | 场景条件 | 提前量（`cs`） | 公式 / 源码定位 |
| :--- | :--- | :--- | :--- |
| 陆路玉米炮 | 非屋顶；非泳池 3/4 路 | `373` | `flight_cs`（`physics.py:L31-38`） |
| 水路玉米炮 | `PE` / `FE` 且 `row ∈ {3, 4}` | `378` | `flight_cs`（`physics.py:L31-38`） |
| 屋顶玉米炮 | `RE` / `ME` | 依炮尾列查表 | `base + max(0, ceil((threshold - int(80 * col + 0.5)) / 32))`（`physics.py:L22-23,33-37`） |
| 白昼冰菇 / 毁灭菇 | `DE` / `PE` / `RE` | `298` | `COFFEE_LEAD = 298`（`checker.py:L27,31-35`） |
| 夜场冰菇 / 全部樱桃与辣椒 | 其余冰核或灰烬 | `100` | `card_lead`（`checker.py:L31-35`） |
| 垫材 / 载体 / 铲除 | 全场地 | `0` | `card_lead`（`checker.py:L35`） |

屋顶查表 `ROOF_FLIGHT`（`physics.py:L22-23`，按 1-based 炮尾列索引 `tail`）数值如下：

| 炮尾列 `tail` | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 阈值 `threshold`（`px`） | 515 | 499 | 515 | 499 | 515 | 499 | 511 | 511 |
| 基础飞行 `base`（`cs`） | 359 | 362 | 364 | 367 | 369 | 372 | 373 | 373 |

此外，`_resources`（`checker.py:L84-146`）会自动补账隐式依赖：

- 白昼使用冰菇或毁灭菇时，自动向 `cards["coffee"]` 记入一次同刻唤醒的咖啡豆消耗（`checker.py:L104-109`）。
- 目标格位于水路或屋顶且当前无睡莲/花盆支撑时，自动记入一次同刻垫放的睡莲或花盆消耗（`checker.py:L112-121`），直至遇到对应 `shovel` 移除支撑（`checker.py:L99-101`）。

### 2.2 跨轮模运算复用不等式

生存无尽每 20 波结束进入下一轮选卡与过场，`_resources` 与 `_cobs` 均通过 `_previous()`（`checker.py:L38-44`）执行跨轮模运算回溯。设某一资源事件序列长度为 $m$、并发容量（炮数或同名卡槽数）为 $c$、单轮总时长为 $D$、过场时长为 $T_{\text{tr}}$（当 `repeat=True` 且覆盖完整第 1–20 波时，$T_{\text{tr}} = \text{ROUND\_TRANSITION\_CS} = 599\text{ cs}$，对应 `physics.py:L20` 的 `600 - 1`；否则为 `0`）。

对第 $i$ 次使用（$0 \le i < m$），其同一 FIFO（先进先出）槽位的上一次使用由整除取模给出：

$$q, j = \operatorname{divmod}(i - c, m), \qquad t_{\text{prev}} = t_j + q \cdot (D + T_{\text{tr}})$$

当 $q < 0$ 且 `repeat=False` 时返回 `None`（局部片段不作跨轮回绕）。否则，复用裕度（`margin_cs`）为：

$$\Delta_i = (t_i - t_{\text{prev}}) - \text{CD}$$

其中玉米炮 $\text{CD} = 3475\text{ cs}$（`physics.py:L17`），其余卡牌冷却见 `CARDS`（`checker.py:L22-25`）。该公式即使在**炮数大于单轮总炮数**（$|q| \ge 2$）时仍成立，统一覆盖 [03-orbit-and-rhythm-theory.md](../knowledge/03-orbit-and-rhythm-theory.md) 的跨轮复用不等式。

### 2.3 屋顶多轮相位展开

平地场地中，发炮提前量只取决于目标格，因此 `_cobs`（`checker.py:L149-182`）按发射时刻排序即可。但屋顶场地中，飞行时间还取决于**当前轮到哪一门炮（炮尾列 `tail`）**；而 AvZ2 的 `RoofFire` 按请求（生效）顺序 FIFO 预约炮位，当单轮炮数 $m$ 与场地总炮数 $c$ 不整除时，每一轮同一逻辑炮位分配到的物理炮尾列都会发生循环漂移。

若仅检查第 1 轮，极易漏掉「第 1 轮不撞冷却、第 $k$ 轮撞冷却」的隐蔽缺陷。`_cobs` 的展开策略（`checker.py:L155-171`）如下：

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

由于 `500` 介于 `499` 与 `515` 之间，第 1 轮恰好擦边通过，而第 2 轮轮换到尾列 5 后，发射提前 1 `cs` 即触发 `COB_CD`（`P0`）。一次相位展开即可穷举全部可能循环相位，避免漏报。

### 2.4 存冰账本双下界与稳态守恒

白昼存冰（`op.stored=True`）消耗的是「预存冰菇 + 后期补种冰菇」，不直接按每次唤醒扣除冰卡冷却。`_ice_stock()`（`checker.py:L47-81`）维护一条**乐观双下界**队列：

- 初始预存冰数 `stock = len(asleep)`（开局场上沉睡冰菇数）。
- 初始空位 `spare` 为计划唤醒格集合减去 `asleep`（可立即开始预补的空位）。
- 将所有可用空位时间排为序列 `vacancies = [0] * len(spare) + [hit_0, hit_1, ...]`——每次唤醒消费一朵冰菇，立刻腾出一个新空位。

对于超出初始存量的第 $i$ 次补冰需求（对应第 `stock + i` 次唤醒，生效时刻 `hit`），它至少同时受限于「最早空位可用」与「同卡槽上次冰卡冷却完成」：

$$\text{ready}_i = \max\!\bigl(\text{vacancies}_i,\; \text{ready}_{i - \text{slots}} + 5000\bigr)$$

（当 $i < \text{slots}$ 时仅取 $\text{vacancies}_i$。）若 $\text{ready}_i > \text{hit} - 298$（未能在咖啡豆起效前 298 `cs` 完成种植），立刻报出 `STORED_ICE_DEFICIT`（`P1`）。

此外，对循环完整轮次（`plan.repeat=True`），强制校验**稳态周期速率守恒**：

$$(\text{demand} + \text{len}(\text{direct})) \times 5000 \le \text{slots} \times (D + T_{\text{tr}})$$

因为开局存冰属于一次性库存而非周期收入，若存冰需求与现种冰之和超过冰卡在单周期内的最大产能，迟早会在后续轮次耗尽库存。同时，若开局满存冰、双冰槽、`w1–w3` 冰卡全闲置且总需求大于初始库存，额外给出 `ICE_STOCK_IDLE`（`P2`）提示。

---

## 3 零步进物理包络与几何命中算法

### 3.1 多段不交冰窗等效步行积分

僵尸在原版代码中同时维护独立的冻结倒计时与减速倒计时（并发递减，非串行叠加）。`_motion_windows()`（`physics.py:L212-226`）按时间顺序扫描冰菇命中序列 `ice`，将 $[0, +\infty)$ 切分为一组互不相交的非冻结运动窗 `(start, end, rate)`：

- **冻结持续时间**：若当前命中落在减速期内（`hit < cold`），或处于冰瓜行且考察快端（`winter and not slow`），视为二冻，冻结时长取 `299 cs`（未减速）/ `399 cs`（已减速）；否则视为首冻，取 `399 cs` / `599 cs`（源码对应 `duration - 1`，即 `300/400/600` 减 1）。
- **减速覆盖时间**：每次用冰后统一续写 `cold = hit + 1999`（`CHILL_CS = 2000 - 1`，`physics.py:L209`）。
- **窗口内速度因子**：
  - 慢端（`slow=True`）且位于冰瓜行：假定持续冰瓜溅射，全非冻区间取 `rate = 0.5`。
  - 其余情形：仅在 `thaw < cold` 区间取 `rate = 0.5`，解冻且减速结束后的区间取 `rate = 1`。

`walk_time(t, winter, ice, slow)`（`physics.py:L246-260`）对上述窗口直接积分，无需步进：

$$W(t) = \int_0^t r(\tau)\,d\tau = \sum_{(s,e,r)} \max\bigl(0, \min(e, t) - s\bigr) \cdot r$$

快端（左边界 `lo`）调用 `slow=False`（不依赖冰瓜溅射，允许提前解冻），慢端（右边界 `hi`）调用 `slow=True`（冰瓜行假设持续减速）。对撑杆、橄榄球与双色巨人（`SPEED` 表，`physics.py:L267-268`），位置包络直接化为：

$$x_{\min}(t) = x_0^{\text{lo}} - v_{\max} \cdot W_{\text{fast}}(t), \qquad x_{\max}(t) = x_0^{\text{hi}} - v_{\min} \cdot 0.47 \cdot \frac{N + 1}{N} \cdot W_{\text{slow}}(t)$$

其中 $0.47 \cdot (N+1)/N$ 为动画循环平均步速折算系数。注意：第 10、20 波旗帜波非特殊出生僵尸（非 `SPECIAL` 表）出生点统一右移 `FLAG_SHIFT = 40 px`（`physics.py:L186-193`）。

### 3.2 特殊僵尸分段闭式位置模型

其余特殊僵尸均在 `_position()`（`physics.py:L278-311`）中给出分段闭式解，彻底消除时间循环：

#### 3.2.1 冰车线性递推的等比通项

原版冰车在 $x > 700$ 时以 `0.25 px/cs` 匀速前进；在 $400 < x \le 700$ 区间每 `cs` 满足一阶线性递推 $x_{k+1} = 0.9995\,x_k + 0.1$；到达 $x \le 400$ 后以 `0.1 px/cs` 匀速滑行。`_zomboni()`（`physics.py:L196-203`）通过不动点代换 $x^* = 200$（满足 $200 = 0.9995 \times 200 + 0.1$）化出等比数列闭式通项：

$$x_k - 200 = 0.9995^k (700 - 200) \implies x_k = 200 + 500 \times 0.9995^k$$

减速段总时长上限为 $k_{\max} = \lceil \ln(0.4) / \ln(0.9995) \rceil = 1833\text{ cs}$（此时 $x \approx 399.91\text{ px}$）。给定任意 $t$：

- 若 $t \le t_{\text{flat}} = 4(x_0 - 700)$：$x(t) = x_0 - 0.25\,t$。
- 否则令 $\tau = t - t_{\text{flat}}$、$k = \min(\tau, 1833)$：$x(t) = 200 + 500 \times 0.9995^k - 0.1(\tau - k)$。

#### 3.2.2 矿工、海豚与舞王伴舞

| 僵尸 | 关键分段逻辑 | 源码位置 |
| :--- | :--- | :--- |
| 矿工（`digger`） | 左端按 `0.68 px/cs` 地下直行并在 `9 px` 截断；右端取地下直行（`0.66`）与破土掉头后回走（转弯时刻 `turn = (lo - 10)/0.68` 加 `130 + 350 cs` 后以 `0.12 px/cs` 折返）的最大值 | `physics.py:L282-286` |
| 海豚（`dolphin`） | 泳前自由游动 → `x = 720` 入水停顿（快端 `282 cs` 免疫冰冻时机；慢端允许每次冰菇额外延长 `299 cs` 并拉长停顿基值至 `563 cs`）→ 跃起位移 `-70 px` 后以骑行速度推进 | `physics.py:L287-299` |
| 舞王（`dancing`） | 滑步（`300–311 cs`）加首次举手（`SUMMON = 342 cs`）与 `200 cs` 停顿；快端仅在 `SUMMON + 200` 后恢复 `0.45 px/cs` | `physics.py:L302-308` |
| 伴舞（`backup`） | 横坐标相对舞王左右扩 `BACKUP_OFFSET = 100 px`；破土埋深 `backup_rise(t)`（`physics.py:L163-176`）随冰菇停滞最早/最晚召唤时刻，在 `RISE_CS = 150 cs` 内从 `200 px` 线性归零（已破土者免疫冰冻） | `physics.py:L158-176,307-308` |

### 3.3 小鬼离散抛物线双极值包络

巨人投掷的小鬼在空中按离散求和式下落，初始高度 `88 px`、水平速度固定 `3 px/cs`、重力加速度 `g = 0.05 px/cs²`。`imp_envelope()`（`physics.py:L315-334`）对父辈位置区间 `parent = (x_lo, x_hi)` 的两个端点，分别计算投掷目标距离：

- 平地：`distance = max(40, x - 360)`
- 屋顶：`distance = max(-140, x - 360 - 180)`（左移 180 `px`）

由于原版投鬼存在最大 `100 px` 的随机短投偏移，若 `distance > 140` 则再补充 `distance - 100` 一档，共形成最多 4 条候选轨迹。每条轨迹的初速度、落地时刻与位置/高度为：

$$v_z = \frac{0.05}{2} \cdot \frac{d}{3}, \qquad b = v_z - \frac{0.05}{2}, \qquad t_{\text{end}} = \left\lceil \frac{b + \sqrt{b^2 + 2 \times 0.05 \times 88}}{0.05} \right\rceil$$

取 $t = \min(t_{\text{end}}, \text{elapsed})$：

$$x_{\text{air}}(t) = x - 133 - 3t, \qquad h(t) = \max\!\left(0,\; 88 + v_z t - 0.05 \frac{t(t+1)}{2}\right)$$

落地后（$\text{elapsed} > t$）左界允许以 `0.37 px/cs` 立即向左行走，右界允许滞留原地。函数返回横向外包络 `[min_x, max_x]` 及高度双极值 `h_min`、`h_max`。

在几何判定 `_span()` 与 `_coverage()`（`physics.py:L62-92,117-125`）中，利用高度区间进行**非对称双极值分类**，杜绝假阳性 `full`：

- **判 `full`（取极值交集）**：要求在 `h_max` 与 `h_min` 两个高度端点处**同时满足** `full`（等效水平弦长取 `min(gap(h_max), gap(h_min))`）。由于纵向距离 `dy(h) = max(0, top(h) - cy, cy - bottom(h))` 对 `h` 具有单调包络的准凸性，最大值必然落在区间端点，因此两端点均 `full` 即蕴含区间内任意中间高度均 `full`。
- **判 `miss`（取区间并集）**：构造同时覆盖最高顶边（由 `h_max` 决定）与最低底边（由 `h_min` 决定）的合并纵框；只有该并集仍与爆炸圆无交集时，才判为 `miss`。
- **其余情况**：一律保守归入 `partial`。

```text
          top(h_max)  ┌─────────┐
                      │         │  ← 判 miss 用「并集纵框」：连并集都打不到才算 miss
          top(h_min)  ├─────────┤
                      │  重叠区  │  ← 判 full 用「交集要求」：两端点各自都须全覆盖
       bottom(h_max)  ├─────────┤
                      │         │
       bottom(h_min)  └─────────┘
```

### 3.4 屋顶四像素阶梯精确扫查

屋顶地形存在斜坡，原版爆炸判定中僵尸纵向偏移遵循 4 像素整数阶梯函数（`physics.py:L86`）：

$$\Delta y(x) = \left\lfloor \max\!\bigl(0,\; 440 - (x + 40)\bigr) \times 0.25 \right\rfloor$$

以边界 $x = 392\text{–}401\text{ px}$ 为例：

```text
  x (px) :  ...  392  |  393  394  395  396  |  397  398  399  400  |  401  402 ...
  Δy (px):  ...   2   |   1    1    1    1   |   0    0    0    0   |   0    0  ...
                      └─── 4 px 等高台阶 ────┘└─── 4 px 等高台阶 ────┘
```

若仅用区间 `[lo, hi]` 的最左端或最右端估算坡高，会因跨台阶错位 1–2 `px` 导致切边误判。`_coverage()`（`physics.py:L137-152`）先将水平范围裁剪至不可能脱靶的 `[cx - R - ox - width, cx + R - ox]`（越界部分记入 `miss`），再按每段严格等高的 4 `px` 台阶切分并扫查：

```python
while lo <= hi:
    end = hi if lo > 400 else min(hi, lo + (400 - lo) % 4)
    states.add(classify(lo, end))
    lo = end + 1
```

子区间 `[lo, end]` 内坡高 $\Delta y$ 恒为常数，只需验证左右端点 `lo` 与 `end` 即可得出该台阶的精确命中状态；将全部台阶的状态聚合后，全同则返回该状态，混合则返回 `partial`。该算法复杂度仅正比于受波及区间宽度除以 4（通常几十次常数时间调用），实现与游戏整数截断 **100% 对齐**，且无需逐帧步进。

> [!TIP]
> 在 `_span()`（`physics.py:L87-90`）中，代码刻意以 `oy + int(y - altitude)` 整体截断，而非分别截断 `y` 与 `oy`，以复刻原版 `Rect` 对 `mY + mBodyY` 求和后向零取整的行为（尤其在跨越零点时）。

### 3.5 巨人跨波血量双界与条件投掷

红眼巨人（`giga`, 6,000 `HP`）与白眼巨人（`garg`, 3,000 `HP`）常跨越多个波次存活。`_giants()`（`checker.py:L251-293`）维护 `Giant` 数据类（`checker.py:L220-233`），同时追踪两条独立的累计伤害界：

- **乐观累计伤害 `damage`**：任何非 `miss` 的灰烬或炮击（含 `partial` 切边）均累加 `ASH_DAMAGE = 1800`，上限不超过自身 `HP`。
- **保证累计伤害 `guaranteed`**：仅当判定为 `full` 时才累加 `1800`，上限同样不超过自身 `HP`。

这两条界共同驱动三类关键推断：

1. **条件投掷（`checker.py:L280-285`）**：仅当巨人已跨过半血（`HP/2 < damage < HP`）、未在本轮轰炸中必然死亡，且右界仍满足 `x[1] > 400` 时，才调度一次投鬼时刻。投掷动画需累计 `105 cs` 的等效动作时间，由 `throw_time()`（`physics.py:L229-242`）沿 `_motion_windows()` 积分求得（冻结期间暂停、减速期间半速），并冻结该巨人之后的位移起点 `origin`。
2. **砸线警报（`checker.py:L258-262`）**：当 `int(x[0]) <= smash_line`（防线接触点减巨人攻击偏移 `-30 px`，含临时垫材推前后的前沿）时记录 `SMASH_LINE`（`P1`）。若某巨人乐观上已死（`damage >= HP`）但因存在 `partial` 尚未被保证击杀（`guaranteed < HP`），保留其追踪直至首次触及防线（`checker.py:L291-292`）。
3. **收尾波判定（`_ending`, `checker.py:L390-408`）**：在第 9、19、20 波结束后，若 `damage < HP` 且该行无静态自然输出（`io_level == 0`），报 `ENDING_DAMAGE`（`P0`）；有自然输出则降级为 `ENDING_NATURAL_OUTPUT`（`P1`）并打印剩余血量；若仅 `damage >= HP > guaranteed`，报 `ENDING_PARTIAL`（`P1`）。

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
| 1 | **条件存活与无阻挡假设**：不模拟啃食停滞、随机索敌、弹坑阻挡、吸梯及植物被毁 | `physics.py:L271-274`（`position` 文档声明） | 无炮/低频炮依赖高坚果滞留或南瓜头抗伤拖延的阵型；毁灭菇留坑导致后续无法补种 | 引入可选的「显式阻滞事件」IR 节点，而非回到全量逐帧模拟 |
| 2 | **小鬼横向与高度独立外包络**：返回矩形框 `[x_min, x_max] × [h_min, h_max]`，丢失 `(x, h)` 逐轨迹配对相关性 | `physics.py:L315-334` | 小鬼同时出现低飞近落点与高飞远落点时，矩形四角出现不可达组合，使判定略保守（易从 `full` 退化为 `partial`） | 保留 4 条候选轨迹各自的 `(x_i, h_i)` 做逐轨迹交并判定 |
| 3 | **屋顶小鬼平飞近似**：`imp_envelope(..., roof=True)` 仅将目标距离左移 `180 px`，忽略斜坡地面实时抬升对飞行终止条件的影响 | `physics.py:L320,324` | 屋顶前场偏高或极端远投场景，落地时刻与地面坡高存在数 `cs` 偏差 | 按斜坡高度函数求解离散落地步数 `t_end` |
| 4 | **巨人双界独立计数与自然输出脱离投鬼**：`damage` 与 `guaranteed` 各自上限截断；条件投掷仅看 `ASH_DAMAGE`，不计冰瓜/曾哥等自然输出提前触发半血投鬼 | `checker.py:L274-285` | 存在高 IO 行的阵型中，自然输出可能使巨人早于炮击跨过半血并提前投鬼，或改写冰冻中断窗口 | 为 `io_level > 0` 的行引入按时间累加的保守自然输出伤害区间 |
| 5 | **伴舞仅按首次召唤建模**：`backup_rise()` 仅追踪舞王首次举手召唤，不模拟周期性二次、三次补召 | `physics.py:L163-176` | 长波长（如 `> 1200 cs`）拖延波次中，残存舞王二次召出的伴舞位置与破土时机不在包络内 | 扩展为按召唤周期生成的波内多段破土区间 |
| 6 | **未模拟海豚跃起与非冰冻减速源**：海豚慢端按每次冰菇统一加 `299 cs` 处理，未计入水路魅惑/黄油/大蒜改道等交互 | `physics.py:L294-299` | 含玉米投手定身、大蒜改道或特定卡时机免疫的泳池阵型，海豚位置右界偏宽松 | 按实际入水时刻细分冰冻是否命中跃起免疫帧 |

### 5.2 资源调度与几何边界盲区

| # | 当前近似 / 假设 | 源码位置 | 触发偏差的实战场景 | 潜在改进方向 |
| :-: | :--- | :--- | :--- | :--- |
| 7 | **存冰全局乐观下界**：`_ice_stock()` 只校验总量、空位序列与周期平均速率，未解逐格排程与现种冰抢卡顺序 | `checker.py:L47-81` | 同一波次同时出现「白昼现种冰」与「紧接着存冰补种」时，可能存在局部抢卡或阳光尖峰冲突而未报 `STORED_ICE_DEFICIT` | 把 `stored` 补冰时刻并入 `cards["ice"]` 做可行区间调度验证（如贪心 EDF） |
| 8 | **陆路炮固定 `373 cs`**：忽略无僵尸空行发炮时游戏内部 `0–3 cs` 的随机/判定延迟 | `physics.py:L31-38` | 陆路极限预判空行收尾炮或精密拦截刚刷新波次时，实际落地可能晚 `1–3 cs` | 对疑似空行发炮输出 `373–376 cs` 区间并提示 `P2` 风险 |
| 9 | **双色巨人换炮策略仅作提示**：检测到任意发炮即发 `COB_SWAP`（`P2`），未自动核验 `320 + 625 = 945 cs` 换炮窗口的可行性 | `checker.py:L180-182` | 依赖「炸完现种现补」替代 `3475 cs` 装填的高速阵型，需人工核查阳光与无巨人窗口 | 增加显式换炮 IR 节点并校验 `945 cs` 与阳光消耗 |
| 10 | **收尾与阳光不计自然收入**：`_resources()` 仅累加计划中显式及隐式卡牌支出，不模拟向日葵/天降阳光/小阳光菇收入 | `checker.py:L141-145` | 极长多波循环或频繁补冰/补垫材的阵型，静态 `sun_balance` 会偏悲观 | 支持可选的阳光产出率配置（仅作保守提示） |
| 11 | **小鬼与部分僵尸未细化 `0..3 cs` 或跨零取整漂移**：`_span()` 用单点高度代入 `int(y - h)`；虽然 `dy(h)` 保持准凸，但极限 1 `px` 切边仍依赖原版 `Rect` 行为 | `physics.py:L87-90` | 极端 `1 px` 贴边全覆盖场景（如卡格极限边缘炮） | 补齐实测真机截图回归样例，对距离边界 `<= 1 px` 的 `full` 额外加 `P2` 警告 |

### 5.3 评审核查与反馈入口

评审者可按以下顺序快速复核本文每一项声明：

1. **校验数学与常量**：对照 [physics.py](../../src/agents_vs_zombies/compiler/physics.py) 中的 `ROOF_FLIGHT`、`ASH_DAMAGE`、`CHILL_CS`、`SPEED` 与 [01-entities-and-numbers.md](../knowledge/01-entities-and-numbers.md) 中的来源标注。
2. **校验往返守恒与压测示例**：执行 `avz-agent plan convert examples/pe24.pvzt --to json` 与 `avz-agent check-plan examples/pe24.pvzt --detail`，对比本文第 1.2 节与第 2 节口径。
3. **重点挑刺方向**：优先检查第 5 节表内编号 **1、2、4、7、8**——这五项最容易在极限无尽阵型（如极短波长、屋顶多炮循环、白昼高密度存冰或极限切边）中触发包络偏差或漏报。

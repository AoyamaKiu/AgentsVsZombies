# HP Chunk 血量块与跨层诊断算法详解

本文档面向算法评审者与协作者，完整展开 `AgentsVsZombies` 中血量块（`HpChunk`）的数据结构、聚类与折叠算法、守恒校验机制、全部经验诊断阈值及已知算法盲区。所有公式、阈值与函数行号均核验自仓库源码。

> [!NOTE]
> 文中涉及的经验诊断阈值均为工程判读策略，并非原版游戏原生常量。总览与其他伴生白皮书参见 [算法设计与核心模型说明](../design-and-algorithms.md)、[静态阵型体检与阵型码编解码算法详解](static-analysis.md) 及 [IR 与闭式解析包络算法白皮书](ir-and-envelope.md)。

## 1 设计动机与核心直觉

### 1.1 原始对象与行均血的两难

生存无尽高轮次单帧通常存活 50 至 150 只僵尸。若将诊断结果直接交给 LLM（大语言模型）或人工复盘，两端方案均会失真：

- **直接倾倒原始数组**：逐对象输出 ID、坐标、防具与状态位会迅速膨胀上下文，掩盖关键异常与因果归属。
- **仅算行级平均血量**：将同路僵尸压成单一均值，会把「1 只满血漏炸排头 + 19 只残血主力」平均为普通中等血量，直接掩盖破阵根因。

例如，同路同时存在 19 只吃过 1 炮的红眼巨人（`4,200` HP）与 1 只漏炸满血红眼巨人（`6,000` HP），行均血仅为 `4,290` HP。单看均值无法察觉前方已混入满血高危个体。

### 1.2 双态统一抽象

本项目采用「空间先切团、有效血量再分层」的划分思路，将原始对象集合无损压缩为少量可审计的血量块，并用同一套核心语言衔接两类场景：

| 抽象层级 | 核心入口 | 兵种命名口径 | 输入对象 | 核心用途 |
| :--- | :--- | :--- | :--- | :--- |
| 真机实测态（Runtime HP Chunk） | `diagnostics/hp_chunk.py` | 中文显示名（如「红眼巨人」） | 帧内遥测 13 元组存活数组 | 漏炸离群检出、跨帧双守恒账本与排头判读 |
| 离线推演态（Analytical HP Chunk） | `compiler/chunks.py` | 英文 slug（如 `giga`） | 计划推演包络区间与命中状态 | 对称行合并、同构波折叠与静态风险定位 |

两条路径共享空间断裂阈值 `_MAX_GAP = 120` px、有效血量容差函数 `hp_tolerance()` 及静态后场全覆过滤口径，避免离线推演与真机诊断使用两套割裂尺度。

![双态血量块聚类、排除安全阀与行号守恒流水线](../assets/hp-chunk-pipeline.svg)

## 2 真机实测态血量块聚类与漏炸识别

### 2.1 防具拆分与 13 元组结构

帧内遥测头文件与采样实现位于 [cpp/harness/telemetry.cpp](../../cpp/harness/telemetry.cpp)（第 16–80 行），每只存活僵尸采集为 13 元组（历史 10 元组兼容输入在末尾补零）：

```text
[id, row, type, hp, max_hp, x, from_wave, phase, flags, one_hp, one_max_hp, two_hp, two_max_hp]
```

对象 `id` 为 32 位无符号整数，高 16 位存代次（`Rank`），低 16 位存槽位下标（`Index`）。对象死亡并回收槽位后，新对象代次递增，从而杜绝槽位复用造成的跨帧错配。

`diagnostics/hp_chunk.py` 的 `Zombie` 数据结构（第 45–80 行）将防具明确拆分为两层：

- **有效血量（`eff_hp`）**：`hp + one_hp`，仅合并本体血量与头盔类一类防具（如路障、铁桶、橄榄头盔、矿工帽）。对应有效上限 `eff_max_hp`（第 73–76 行）在 `one_max_hp > 0` 时取 `max_hp + one_max_hp`，否则取 `max(max_hp, eff_hp)`。
- **二类盾牌（`two_hp`）**：可被大喷菇、忧郁菇等穿透攻击绕过的盾牌（如铁门、报纸），单独汇总为 `shield_mean`、`shield_min` 与 `shield_max`，不并入 `eff_hp`。

> [!IMPORTANT]
> 铁门与读报的二类盾牌绝不可混入 `eff_hp`。否则未破盾对象在穿透火力下会被误判为抗穿透高血块，扭曲血量分层与火力区排除估算。

状态标志位 `_FLAGS`（第 26 行）按位映射为：`1` 减速、`2` 冻结、`4` 啃食、`8` 升起、`16` 投掷、`32` 碾压、`64` 魅惑。

### 2.2 两阶段聚类与排序逻辑

聚类入口 `cluster_hp_chunks`（`hp_chunk.py` 第 177–185 行）与单组切分 `_cohort`（第 140–152 行）按以下流程执行：

1. **同源分组**：按 `(row, type, from_wave)` 划分独立同源群，隔离不同路数、兵种与出生波次。
2. **空间切团**：群内按 `(z.x, z.id)` 升序排列，相邻横坐标差值满足 `b.x - a.x > _MAX_GAP`（`120` px）时切分为独立空间团。
3. **血量切块**：空间团内按 `(z.eff_hp, z.x, z.id)` 升序排列，相邻两只满足 `_hp_gap(a, b)`（第 136–137 行）时切开：

   ```text
   b.eff_hp - a.eff_hp > hp_tolerance(max(a.eff_max_hp, b.eff_max_hp))
   hp_tolerance(max_hp) = max(200, 0.15 × max_hp)
   ```

4. **输出排序**：按 `chunk_order`（第 104–105 行）即 `(row, x_left, -hp_mean, zombie_type, from_wave)` 排列，保证靠前且血量更高的风险块置于报告顶部。
5. **成员守恒**：聚类结束执行 `Counter` 断言（第 183–184 行），校验全部输出块的 `zombie_ids` 多重集与输入存活集合完全一致。

以 `6,000` HP 红眼巨人为例，容差阈值为 `max(200, 0.15 × 6,000) = 900` HP。吃中一发玉米炮（`1,800` 伤，余血 `4,200`）的主力与满血漏炸个体（`6,000`）之间相差 `1,800 > 900`，无需预设伤害公式即可自动分裂为两个血量块。

### 2.3 几何离群漏炸判定

`main_chunk`（`hp_chunk.py` 第 188–196 行）与 `find_outliers`（第 199–204 行）采用纯几何条件识别疑似漏炸小群。对于非濒死排头块 `c`，在同源 `(row, zombie_type, from_wave)` 集合中检索满足以下全部条件的候选主力块 `m`：

- `m.dying_head` 为假；
- `m.count > c.count`（主力人数严格多于当前块）；
- `m.hp_max < c.hp_min`（主力最高有效血量严格低于当前块最低有效血量）；
- `m.x_left <= c.x_right + 120` 且 `c.x_left <= m.x_right + 120`（两块横坐标间距不超过 `_MAX_GAP`）。

若存在候选块，取 `m.count` 最大者作为参照主力，并将 `c` 标记为「疑似漏炸」。该判据不依赖发炮记录或伤害预测，因此对多炮叠加、早炸、冰瓜溅射等未知伤源同样有效。

### 2.4 濒死排头门禁与贴脸安全阀

实战中偶尔会出现 1 至 3 只残血排头被提前削血，若独立成块会干扰主力阅读。`_handle_head`（`hp_chunk.py` 第 155–174 行）、`has_output` 与 `protected`（`filters.py` 第 108–126 行）设置三重门禁与贴脸安全阀：

| 检查环节 | 源码位置 | 精确判据 | 未通过时的动作 |
| :--- | :--- | :--- | :--- |
| 数量门禁 | `hp_chunk.py` L157–158 | 最靠前块 `len(head) < 4` | 保持独立块，不作濒死合并 |
| 血量上限门禁 | `filters.py` L117–118 | `hp_max > 0` 且整数不等式 `100 × hp_max <= 35 × max_eff_hp` | 保持独立块，防止漏炸高血排头被吞 |
| 自然输出预算 | `filters.py` L119–126 | `io_level == 0` 时需 `hp_max <= remaining_dmg`；`io_level >= 1` 且属已建模常规地面兵种时需 `hp_max <= max(remaining_dmg, 200 × io_level)` | 保持独立块 |
| 贴脸安全阀 | `filters.py` L108–112、`hp_chunk.py` L164–165 | 块内任一成员命中啃食位（`flags & 4`），或常规地面怪距固定核心右缘 `z.x - edge <= frontline_safety_px`（默认 `80` px） | 仅标「濒死排头」，绝不向后合并 |

未命中贴脸安全阀的濒死排头，按 `x_left` 升序查找后方第一个 `len(main) >= 4` 的主力块：

- 若 `hp_max <= min(z.eff_hp for z in main)`，将该排头并入主力块并重算聚合值。
- 否则立即 `break` 终止搜索，**绝不向后并入血量更低的主力块，也绝不跳过更弱主力去并入更远块**。

该设计保证高血排头不会被低血主力掩盖，避免遗漏破阵前兆。

### 2.5 四层排除法则与双守恒账本

`DiagnosticContext.exclusion`（`filters.py` 第 128–143 行）按严格优先级判定单只僵尸是否隐藏：

1. **总开关、手动豁免与安全阀**：`enabled == False`、兵种命中 `unblacklist` 或命中 `protected(z)` 时强制返回 `None`（保留展示），优先级最高。
2. **手动黑名单**：兵种命中 `extra_blacklist` 时记原因 `extra_blacklist`。
3. **高密度默认黑名单**：`use_default_blacklist == True` 且原始存活总数 `raw_count >= density_threshold`（默认 `15`）且兵种属 `_DEFAULT = {0, 1, 2, 5, 10}`（普通、旗帜、路障、读报、鸭子救生圈，不含伴舞 `9`）时记原因 `default_blacklist`。
4. **静态后场自动黑名单**：结合静态后场审计（`_rear_blacklist`，`filters.py` 第 56–59 行），仅在整行矿工（`17`）或小鬼（`24`）全覆盖时记原因 `rear_auto_blacklist`。
5. **火力区炮灰排除**：剔除高危集合 `_HIGH_RISK = {8, 9, 12, 15, 16, 20, 22, 23, 32}`（舞王、伴舞、冰车、小丑、气球、蹦极、投篮、白眼巨人、红眼巨人）后，按悲观最快速率表 `_SPEED`（`filters.py` 第 66–68 行）与 `_damage(require_active=True)`（第 71–90 行）积分剩余路程伤害；仅当当前横坐标处于有效火力区间且 `damage > 0 and damage >= z.eff_hp` 时记原因 `firezone_fodder`。冰车（`12`）与雪橇（`13`）按减速免疫处理，不折半移速。

`_sample`（`analyzer.py` 第 29–52 行）与 `_delta`（第 62–89 行）在离线账本层执行双重守恒断言：

- **单帧人数守恒**：`sum(c.count for c in chunks) + len(excluded) == raw_count`，且排除原因计数之和等于 `len(excluded)`。
- **跨帧原群双守恒**：基于 32 位代次 ID 构建 `transitions` 流向矩阵（非负下标为展示块，`-1` 为排除，`None` 为死亡或离开），强制断言 `sum(count) == len(old)` 与 `sum(hp_loss) == sum(changes.values())`。

### 2.6 前线净距、低空警报与波次标识

- **前线净距**：`frontline_clearance`（`frontline.py` 第 48–56 行）基于固定核心植物受击矩形右缘（`fixed_core_edges`，第 34–45 行，排除临时植物集合 `_TEMPORARY`），排除矿工、小鬼、蹦极以及飞行（阶段 `73`）与爆球（阶段 `74`）状态的气球；落地行走气球（阶段 `75`）恢复计入。
- **低空气球警报**：`low_altitude_balloons`（`frontline.py` 第 28–31 行）检出阶段 `73` 且 `x < 240.0` px 的飞行气球。
- **受损折叠与关底标签**：`_checkpoints`（`report.py` 第 410–439 行，阈值位于 L430）对同一植物间隔 `<= 50` cs 的连续扣血记录合并展示；`format_wave_label`（第 121–129 行）将 w20 伏击怪底层自增后的出生波 `21` 渲染为 `w20(珊瑚)`（`PE`/`FE`）、`w20(墓碑)`（`NE`）或 `w20(空降)`（`RE`/`ME`）。

### 2.7 异常偏短波长检测

除超时与长波异常外，`_detect_short_waves`（`analyzer.py` 第 113–167 行）从 `wave_refresh` 事件中检出异常偏短的已完结波次（过滤 `previous_wave <= 0` 或非有限负时长记录）。判定分三类场景、共五条互斥分支：

| 判定分支 | 触发条件 | 标记原因 `reason` | 基线 `baseline_cs` | 规则属性 |
| :--- | :--- | :--- | :--- | :--- |
| 显式标称基线 | 含正数 `nominal_len_cs` 且 `length < 0.75 × nominal` | `below_nominal` | `nominal` | 启发式比例 |
| 大波前波（`w9`/`w19`）绝对下界 | 无标称值且 `length <= 1,346 cs` | `preflag_min` | `1346` | 原版机制下界 |
| 大波前波（`w9`/`w19`）同辈对比 | 存在同轮另一 `w9`/`w19` 且 `length < 0.75 × max(peers)` | `below_preflag_peer` | `max(peers)` | 启发式比例 |
| 普通波（不含 `w20`）绝对下界 | 无标称值且 `length < 601 cs` | `below_ordinary_min` | `601` | 原版机制下界 |
| 普通波（不含 `w20`）中位数对比 | 普通波样本数 `>= 3` 且 `length < 0.75 × median` | `below_median` | `ordinary_median` | 启发式比例与样本门禁 |

其中 `_ORDINARY_MIN_NATURAL_LEN_CS = 601`（`401 + 200`）与 `_PREFLAG_MIN_NATURAL_LEN_CS = 1346`（`401 + 195 + 750`）取自原版反编译 `Board.cpp:L5403-L5500`；`_SHORT_WAVE_RATIO = 0.75` 与 `_MIN_ORDINARY_WAVE_SAMPLES = 3`（`analyzer.py` 第 95–96 行）属离线复盘启发式阈值，并非游戏引擎常量。

### 2.8 事故前 3 帧关键僵尸轨迹追踪

面对 `plant_lost`、`plant_damaged` 异常或 `loss_reason == "core_lost"` 战败事件，复盘需要定位肇事关键个体的逼近轨迹。`_collect_round_frames` 与 `_build_trajectory`（`analyzer.py` 第 170–254 行）按以下顺序构建轨迹：

1. **弹出前建帧索引**：在 `_round()` 清空事件内的 `pre_zombies`、`post_zombies`、`zombies` 原数组前，先以 `clock` 为键收录每帧 `{zombie_id: Zombie}` 字典；同钟出现多条记录时保留非空且个体更多的快照。
2. **回溯最多 3 个非空帧**：筛选 `c <= incident["clock"]` 且非空的帧，截取末尾 `_MAX_TRAJECTORY_FRAMES = 3` 帧（第 105, 198 行），自动跳过空占位帧。
3. **四级匹配优先级**：按以下顺序取首个非空候选池——`row + attacker_type` 同时匹配 → 仅 `attacker_type` 匹配 → 仅 `row` 匹配 → 全局兜底（仅当 `row` 与 `attacker_type` 均未知时启用）。
4. **按 ID 去重与确定性排序**：同一僵尸保留距事故时刻最近的观测记录，并以排序键 `(mind_controlled, wave_mismatch, x_rank, z.x, -c, z.id)`（第 236–241 行）选出唯一关键个体：优先排除魅惑僵尸（`flags & 64`），其次优先匹配 `attacker_wave`，再按距 `attacker_x` 最近（缺失时按 `z.x` 最靠左）、观测时刻最新与 ID 最小依次决胜。最终输出该个体在所选帧中的 `(clock, x)` 坐标序列。

### 2.9 战报至血量块两段式行号守恒索引

双份报告 `battle_report.md` 与 `hp_chunks.md` 由 `report.py` 联合渲染，后者前半段内嵌完整战报正文，后半段追加逐检查点明细。为确保战报内的跳转行号精确无误，`_RoundIndex`、`_battle_lines`、`_hp_details` 与 `_render_reports`（`report.py` 第 271–514 行）采用两段式索引与三重硬断言：

1. **相对行区间采集**：`_hp_details()`（L442–L499）生成明细行 `details`，并用 `_RoundIndex`（L271–L281）按源事件对象身份 `id(source)` 登记 `by_source`（防止同刻多事件串号），同步维护波次级起止行 `by_wave`。
2. **占位测算 `offset` 与回填**：`_battle_lines()`（L284–L328）先写出含占位索引行的战报正文，以 `offset = len(("\n".join(lines) + "\n").splitlines())` 准确计入多行告警与换行开销，随后将每处相对区间 `(start, end)` 回填为 `L{offset + start}-L{offset + end}`。
3. **三重硬断言**：`_render_reports()`（L502–L514）拼接全文后逐项校核：
   - 总行数守恒：`assert len(hp_lines) == offset + len(details)`（L508）。
   - 区间合法性：`assert 1 <= start <= end <= len(hp_lines)`（L512）。
   - 锚点标题校验：`assert hp_lines[start - 1].startswith("### ")`（L513），保证每个跳转链接精确指向检查点三级标题。

## 3 离线推演态血量块同构折叠

### 3.1 共用阈值与防桥梁断裂机制

`compiler/chunks.py` 直接导入真机诊断层的 `_MAX_GAP`（`120` px）与 `hp_tolerance()`（第 6 行），并在 `build_analytical_chunks`（第 124–152 行）中复用 `report.rear_covered` 过滤后场全覆的地面矿工与已落地小鬼（要求 `m.altitude <= 0`）。

`_clusters`（`chunks.py` 第 101–117 行）对单行同源地面条目依次执行空间扫描、血量分层与二次切带：

1. **特殊风险单列**：跨波留存（`carry == True`）、高空飞行（`altitude > 0`）或破土上升（`rise_px > 0`）条目强制独立成块，不参与地面聚团。
2. **命中属性分组**：地面条目按 `(age, hits, smash, ending)` 分组。若同一条目所受全部爆炸均为 `full`，`_members`（第 73–74 行）将其炸点索引归一化为 `(0, "full")`，保留命中重数同时允许对称行合并；任何非 `full` 命中保留原始炸点编号 `#i`。
3. **区间扫描切带**：`_bands`（第 87–98 行）按左缘排序并持续维护最右端 `right = max(right, m.x[1])`，间距超过 `120` px 时切带，正确处理区间嵌套。
4. **锚点血量分层**：带内按 `hp_max` 升序排列，与当前层首元素差值满足 `m.hp_max - tiers[-1][0].hp_max > hp_tolerance(m.hp_max)`（第 112 行）时新开一层。
5. **二次切带防桥梁断裂**：分层完成后对每一层重新执行 `_bands(tier)`（第 117 行），避免原本夹在中间的另一血量层充当空间桥梁，把相距超过 `120` px 的同层单位错误粘合。

> [!NOTE]
> `hp_chunk.py` 采用相邻元素单链切分（`_hp_gap`），而 `compiler/chunks.py` 采用层首锚点切分并二次切带。二者共用同一 `hp_tolerance()` 公式，但在连续梯度血量下表现不同，详见第 4.2 节。

### 3.2 三层无损压缩结构

推演态报告 `format_chunks_zh`（`chunks.py` 第 309–328 行）在单行聚类之外叠加三层折叠：

- **对称行合并**：`build_analytical_chunks`（第 139–141 行）将 `profile`（剥离行号后的条目集合）与后场隐藏项完全一致的行合并为行组（如 `r1,6`），并断言 `sum(len(c.members) for c in chunks) + len(filtered) == raw_entry_count`。
- **同构波折叠**：`format_chunks_zh` 按 `(wavelength, tuple(snap.profile() for snap in snaps))` 分组。`snap.profile()`（第 265–270 行）仅比较快照标题、新生条目（剔除 `carry`）与隐藏列表；同构波共用同一张表格，跨波差异条目在来源列局部标注 `@w2~8`。无跨波巨人、小鬼、触线或收尾记录的纯波末快照折叠为单行提示。
- **跨波触线归并**：`_digest`（第 189–196 行）将重复的 `SMASH_LINE` 告警按波次差归一化为 `w(k-1)→wk` 或 `w(k-2)→wk` 合并展示；`BLAST_COVERAGE` 仅保留汇总头，逐怪 `partial`/`miss` 详情下沉至波次表格。

### 3.3 实测压缩率与跨层术语对照

在仓库自带的两个示例计划上实测 `avz-agent check-plan` 输出字符数（默认启用后场过滤）：

| 示例计划 | `--detail` 字符（行数） | `--chunks` 全波（压缩率） | `--chunks --no-filter`（压缩率） | `--waves 9,19,20`（压缩率） |
| :--- | :---: | :---: | :---: | :---: |
| `examples/pe10.pvzt` | 89,688（906 行） | 18,192（339 行，`-79.7%`） | 21,451（`-76.1%`） | 13,082（247 行，`-85.4%`） |
| `examples/pe24.pvzt` | 90,314（862 行） | 26,311（533 行，`-70.9%`） | 26,311（`-70.9%`） | 13,217（262 行，`-85.4%`） |

推演态血量块使用 10 个英文 slug（`EFFECTIVE_HP`，`chunks.py` 第 14–18 行），真机战报使用中文显示名（`_NAMES`，`hp_chunk.py` 第 19–24 行）。跨层排查时请对照 [生存无尽术语与符号四向对照词典](../knowledge/00-glossary.md)：

| 推演态 slug | 真机战报显示名 | 有效血量基数（`EFFECTIVE_HP`） |
| :--- | :--- | :---: |
| `giga` | 红眼巨人 | 6,000 |
| `garg` | 白眼巨人 | 3,000 |
| `football` | 橄榄球 | 1,670（本体 270 + 头盔 1,400） |
| `zomboni` | 冰车 | 1,350 |
| `pole` / `dancing` / `dolphin` | 撑杆 / 舞王 / 海豚 | 500 |
| `digger` | 矿工 | 370（本体 270 + 矿工帽 100） |
| `backup` / `imp` | 伴舞 / 小鬼 | 270 |

## 4 经验诊断阈值清单与已知算法盲区

### 4.1 经验诊断阈值表

下表汇总全部启发式诊断参数。**所有参数均为诊断策略选择，非游戏原生常数**，供评审者逐项核查灵敏度。

| 参数或常量 | 默认值 | 源码位置 | 作用范围 | 调大后的灵敏度方向 | 调小后的灵敏度方向 |
| :--- | :---: | :--- | :--- | :--- | :--- |
| `_MAX_GAP` | `120` px | `hp_chunk.py` L27、`chunks.py` L6 | 空间切团与离群搜索邻域 | 更易合并远距怪，离群参照范围扩大 | 团块碎片化，易遗漏跨距漏炸参照 |
| `hp_tolerance` | `max(200, 15% × eff_max_hp)` | `hp_chunk.py` L131–133 | 血量分层容差 | 血差较大的残怪被并入同块，漏炸检出变钝 | 小幅溅射差异触发频繁裂块 |
| 濒死排头数量上限 | `< 4` 只 | `hp_chunk.py` L157 | 排头合并资格门禁 | 允许更大前导小群被并入主力，增加误吞风险 | 2 至 3 只残血排头保持单列，报告略增 |
| 濒死排头血量比例 | `<= 35%` | `filters.py` L118 | 精确整数比 `100 × hp_max <= 35 × max_eff_hp` | 半血以上残怪被视作濒死，漏报风险升高 | 更多低血排头单独成块展示 |
| 自然输出 IO 补足系数 | `200 × io_level` | `filters.py` L125 | 近距离排头自然输出预算 | 高 IO 阵更易吞并残血排头 | 仅靠剩余路程伤害判定，排头更常单列 |
| `frontline_safety_px` | `80.0` px | `filters.py` L29 | 贴脸安全阀保护距 | 更早锁定前排怪免遭排除与合并 | 贴脸非啃食怪被排除或合并的风险升高 |
| `density_threshold` | `15` 只 | `filters.py` L23 | 默认高密度黑名单触发总数 | 低密度场景保留更多杂兵，报告噪声增加 | 少量杂兵即被隐藏，可能弱化前期态势感知 |
| 低空气球告警阈值 | `240.0` px | `frontline.py` L28 | 飞行气球（阶段 `73`）告警 | 更早触发气球逼近提示，可能增加常规误报 | 仅在极近底线时告警，反应窗口变短 |
| 受损合并窗 | `50` cs | `report.py` L430 | 报告层连续扣血合并间隔 | 间歇性啃食被压成一条记录 | 每次短间隔扣血单独成行，报告变长 |
| 长波异常阈值 | `>= 2,500` cs | `analyzer.py` L349–L350 | 非超时长波异常标记（取普通超时下界） | 忽略接近超时边缘的缓慢拖波 | 更敏感地暴露压血偏慢波次 |
| `_SHORT_WAVE_RATIO` | `0.75` | `analyzer.py` L95 | 短波相对标称 / 同辈 / 中位数比例 | 仅极端塌缩短波触发提醒 | 轻微波动即被标记为偏短波 |
| `_MIN_ORDINARY_WAVE_SAMPLES` | `3` | `analyzer.py` L96 | 普通波中位数短波对比所需最少样本 | 短片段会话不触发中位数判据 | 样本极少时易受单波离群值拉偏 |
| `_MAX_TRAJECTORY_FRAMES` | `3` | `analyzer.py` L105 | 事故前关键僵尸回溯非空帧上限 | 轨迹覆盖更长逼近历史，报告略增 | 仅见紧贴事故瞬间坐标，难辨走位趋势 |

### 4.2 已知算法盲区与判读提示

评审与实测复盘时应重点关注以下结构性盲区与判读边界：

| 盲区编号 | 盲区名称 | 产生机制与源码位置 | 实际影响 | 判读与规避建议 |
| :---: | :--- | :--- | :--- | :--- |
| B1 | 漏炸过半盲区 | `main_chunk`（`hp_chunk.py` L192）强制要求 `m.count > c.count` | 漏炸高血群人数大于或等于受击主力群时（如 6 只红眼漏炸 4 只），不触发「疑似漏炸」标记 | 同步核查主块均血与炮后原群净减血量，勿仅凭告警空缺判定全中 |
| B2 | 链式梯度滑移 | `hp_chunk.py` `_hp_gap`（L136–137）采用单链邻接比较（Single-Linkage） | 相邻个体血差均 `<= 15%`，但首尾总跨度超过 `15%`（如冰瓜递进溅射梯队）时仍留在同一块 | 关注表格 `最小..最大` 区间跨度；推演态已改用层首锚点比较规避该问题 |
| B3 | 火力区静态匀速假设 | `_damage`（`filters.py` L71–90）读取开局静态阵型与悲观匀速，不计动态战损 | 未建模植物被啃毁、冰瓜溅射转火或多怪分摊溅射，可能高估剩余火力 | 排除数量突变或核心受损时，应将 `auto_firezone_filter` 设 `false` 复核 |
| B4 | 推演态严格同构合并边界 | `build_analytical_chunks`（`chunks.py` L139–141）仅在 `profile` 与隐藏项完全一致时合并行 | 单行出现跨波巨人、不同非 `full` 炸点编号或临时垫材即拆开行组 | 属于无损设计代价，不造成漏报；需要压缩视图时结合 `--waves` 定向展开 |
| B5 | 轨迹匹配缺失身份时的启发式选怪 | `_build_trajectory`（`analyzer.py` L214–241）在 `attacker_type` 或 `row` 缺失时回退至行内最左非魅惑怪 | 同刻多怪贴脸时可能选中相邻非肇事个体 | 优先结合 `hp_chunks.md` 对应锚点检查全行站位与啃食位 |
| B6 | 短波相对基线未覆盖 `w20` | `_detect_short_waves`（`analyzer.py` L142–156）无标称值时跳过 `w20`，且依赖 `0.75` 与 `3` 样本启发式阈值 | 终波提前清场不计入无标称短波；短会话仅保留 `601`/`1346 cs` 绝对下界判据 | 分析终波时长时显式传入 `nominal_len_cs`，或人工核对 `wave_refresh` 明细 |

> [!WARNING]
> 若真机战报的 `transitions` 中出现大量「排除 → 展示」回流，说明怪群正逼近 `frontline_safety_px`（`80` px）或切换为啃食状态。此时应直接审阅完整快照明细，避免误将安全阀解除隐藏当作新刷僵尸。

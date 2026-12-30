# 离线计划推演与骨架代码生成

`check-plan` 读取 JSON 或 `.pvzt` 计划，根据阵型、预定波长与操作生效时刻做离线验算。仅依赖 Python 3.11+ 标准库，不启动游戏，也不生成 C++。以下命令使用 `avz-agent`（等同 `python -m agents_vs_zombies`）。

```text
avz-agent check-plan examples/pe10.json
avz-agent check-plan examples/pe10.pvzt --chunks --waves 9,19,20
avz-agent check-plan examples/pe10.pvzt --detail --waves 9 --pressure 0G --jitter-cs 2
avz-agent check-plan examples/pe24.pvzt --waves 1%4 --no-filter
avz-agent check-plan examples/pe24.json --json
avz-agent check-plan plan.json --lineup CODE
```

## 分波检查流程

按「先大后小」的顺序检查。先从默认中文总结的 P0 硬伤、P1 风险与双端余量摘要锁定目标波，再用 `--chunks --waves 9,19,20` 查看血量块，最后用 `--detail --waves 9` 核对单波安全窗、坐标与资源时间轴。P2 提示阳光、存冰和换炮条件。零 P0 仍可能有漏炸或提前刷新风险。

可选校验参数：

- `--pressure <auto|nominal|GG|0G|00>`：选择波长双端推导情景（默认 `auto`，同时探测轻压提前刷新与超时延后；`nominal` 将省略的 `len_min`/`len_max` 固定为标称波长；`GG`/`0G`/`00` 按有无红白眼调整压力情景）。当 `--pressure 00` 且波次包含 `zomboni` 时，自动计算无巨人冰车清除上界并附加至短波告警与报告波次对象（详见下文「无巨人冰车清除上界」）。
- `--jitter-cs <N>`：非负整数（默认 `0`），探测各操作在 `t - N`、`t + N` 与相邻资源复用压缩 `2N` 下的稳健性，名义通过但偏移失守时提示 P1 `FRAGILE_TIMING`。

`--chunks` 和 `--detail` 默认展示全部波次。单用 `--waves` 自动展示血量块。选择器沿用轨道波头语法，可省略开头的 `w`，如 `4-8`、`w4~8`、`1~8,11~18`、`1%4`。重复波、计划外波号或非法选择器返回 2。

选波仅限制逐波记录和相关告警。跨波残血、炮复用、卡片冷却、资源概况和告警总数均按完整计划计算。`--json` 始终输出完整结构。退出码 0 表示全程没有 P0，1 表示有 P0，2 表示输入无效。

## 推演态血量块

表头上方给出全程炮卡最小复用余量及瓶颈生效时刻。相同告警按波次合并，`w(k-1)→wk` 表示上一波的巨人在当前波触线。

推演态血量块的僵尸名使用英文短 slug（完整中英与 `.pvzt`/IR 词法对照见 [docs/knowledge/00-glossary.md](knowledge/00-glossary.md)）。聚团与血量切块阈值算法口径统一参见 [docs/design-and-algorithms.md](design-and-algorithms.md)。

- 「行组」合并位置、血量、跨波巨人、命中和过滤状态相同的行。「血量块」列出每行的推演种类，不能据此推断实战出怪数量。
- 「来源」用「本波」或 `w-1`、`w-2` 表示相对波次。同波长、操作和本波推演结果相同的波共用表格，忽略存冰格坐标差异。跨波条目有差异时，`@w2~8` 表示该块只适用于所列波次。
- 「有效血量」按[本体与一类饰品](knowledge/01-entities-and-numbers.md)之和计算。新生单位用初始值，跨波巨人用命中前的余血区间。「x 区间（列）」为各成员自由移动的列坐标包络。同来源、同命中的地面单位按空间与有效血量阈值聚类分层，跨波巨人、空中小鬼和破土伴舞单列。
- 「命中与风险」标出全覆、`partial`、`miss`、触砸炮线、高度、破土埋深与收尾余血。炸点按同一时刻首次出现的顺序从 `#1` 编号，相同炸点共用编号。纯波末快照只在有跨波巨人、小鬼、触线或收尾记录时展开。

默认按静态后场审计过滤矿工和已落地小鬼。矿工要求后场无暴露格，小鬼要求前四列均可清理且落点区无裸露格或二列盲点。快照标题列出已滤种类、行和总条数。空中小鬼始终保留。使用 `--no-filter` 可查看全部推演条目。

## 专项风险校验规则

除常规炮卡冷却、波长双端与覆盖率检查外，`check-plan` 在离线推演中内置四项针对边界失效模式的专项规则，对应 `compiler/physics.py` 与 `compiler/checker.py` 中的精确解析模型。

![check-plan 四项新增推演规则图解](assets/check-plan-new-rules.svg)

### 投鬼啃穿窗口（IMP_EAT_WINDOW）

对应实现为 `physics.imp_eat_windows` 与 `checker._imp_risks`。巨人低于半血且存活、仍持小鬼且 `max(parent) > 400 px` 时，检查器对每条可能抛物线独立求解 `throw_cs → landing_cs → contact_cs → breach_cs` 时间链，不混合不同轨迹的横坐标与高度。

- 若该行小鬼已被静态后场审计标记为全覆盖，跳过该行检查。
- 空中阶段继承母体剩余减速计时（`mChilledCounter`），但不冻结、不减速落地后的地面行走帧。
- 落地后沿 `_targets(board, row)` 寻找首个可达植物，按 `4 HP / 4 cs`（减速 `8 cs`）累计啃穿时刻 `breach_cs`，安全窗定义为 `safe_window_cs = breach_cs - throw_cs`。
- 仅将全覆盖（`full`）命中视作有效清除；若不存在 `clear <= breach_cs` 的后续爆炸，报 P1 `IMP_EAT_WINDOW`，并在告警详情中记录 `plant`、`col`、`throw_cs`、`landing_cs`、`contact_cs`、`breach_cs`、`safe_window_cs`、`next_clear_cs`、`gap_cs` 与 `overdue_cs`。

### 矿工穿地左界（DIGGER_TUNNEL_LEFT_MISS）

对应实现为 `physics.digger_tunnel_boundary` 与 `checker._digger_risks`。仅当波次含 `digger`、`t >= 0` 且快端边界 `x_left >= 10`（处于地下穿行 `State = 32`）时执行校验；该阶段免疫冰冻与减速。

- 仅校验未列入静态后场审计覆盖、且尚未被前序全覆盖炸点清除的陆路行。
- 单个炸点的水平命中 `mX` 区间为 `hit_x = [cx - gap - ox - width, cx + gap - ox]`，若 `limit = int(left) + ox + width + gap < cx`，说明矿工左界已越出爆心覆盖左端，缺口为 `miss_px = cx - limit`。
- 同一生效时刻的多门炮（或灰烬）先取 `hit_x` 区间并集：只有并集完整覆盖 `[lo, hi]` 时，才从后续时刻移除该行；若仅保住左界，则只抑制当前齐射的漏炸告警。辣椒直接视作整行清除。
- 对未覆盖的漏界炸点报 P1 `DIGGER_TUNNEL_LEFT_MISS`，记录 `digger_left_x`、`max_cx`、`max_col`、`left_margin_px` 与 `miss_px`。

### 存冰精确赤字调度（STORED_ICE_DEFICIT）

对应实现为 `physics.stored_ice_schedule` 与 `checker._ice_stock`。系统以开局睡眠寒冰菇（`0x0E`）数量加上计划顶层 `temp_ice` 作为初始库存 `stock`，并扣除唤醒格中已占用的位置计算开局空位 `empty_slots`。

- 每张冰卡在 `[plant, plant + 5000)` 期间占用冷却槽（`ICE_CD = 5000 cs`），现种冰 `direct_uses` 与已排补冰共同形成禁区；候选就绪时刻 `ready_cs` 落入 `slots` 次占用的重叠禁区时，顺延至最早释放时刻 `first + 5000`。
- 若无任何声明空位，首次需要补货的唤醒只能等到自身生效时刻后腾格，必然晚于 `needed_by_cs = hit_cs - 298`（`COFFEE_LEAD = 199 + 100 - 1 = 298 cs`）。
- 任意一次补货出现 `deficit_cs = max(0, ready_cs - needed_by_cs) > 0` 时，报 P1 `STORED_ICE_DEFICIT` 并停止重复报警；若名义轮通过但循环计划不满足稳态速率不等式 `(demand + len(direct)) * 5000 <= slots * period`，同样报 P1 `STORED_ICE_DEFICIT` 并给出所需最小周期。
- 双冰卡开局满位、`w1` 至 `w3` 未用冰且后续依赖补货时，另报 P2 `ICE_STOCK_IDLE`。

### 无巨人冰车清除上界

对应实现为 `physics.zomboni_crush_time`、`physics.zomboni_wave_upper_bound` 与 `checker._crush_limits`。仅在 `--pressure 00` 模式下启用，用于量化无巨人情景中冰车无阻碍直冲防线的最早触线时间。

- 冰车从该波最速出生点 `spawn("zomboni", wave)[0]`（第 1、10 波均为 `800`）出发：`x > 700` 段按 `0.25 px/cs` 匀速，`700` 至 `400` 段按 `x' = 0.9995x + 0.1` 指数减速，`x <= 400` 段按 `0.10 px/cs` 匀速推进。
- 对各陆路行调用 `_targets(board, row, crush=True)` 跳过冰车不会碾压的瞬发植物与唤醒态寒冰菇/毁灭菇，取首个阻挡目标的 `contact_x`，二分求解首个满足 `int(_zomboni(x, t)) + 10 <= contact_x` 的整数时刻 `upper_bound_cs`。
- 波次级 `zomboni_upper_bound_cs` 取各陆路行最小值；`_crush_limits` 将 `zomboni_wave`、`zomboni_rows` 与 `zomboni_upper_bound_cs` 写入波次结果，并自动附加到对应的 `EARLY_REFRESH_*` 短波告警消息与 JSON 对象中（跨波复用类告警可回溯上一波的短波冰车上界）。

## 原生 AvZ2 骨架生成

推荐流程为 `plan.pvzt → check-plan → gen-script → check-script → run`。先核对计划的 P0 和 P1，再生成 C++20 脚本。按阵型补全脚本末尾的巨人分支、补冰和换炮逻辑后，重新检查脚本。实战使用与计划一致的阵型码。

```text
avz-agent check-plan plan.pvzt
avz-agent gen-script plan.pvzt --output strategy.cpp
avz-agent check-script strategy.cpp
avz-agent run --script strategy.cpp --lineup CODE
```

`gen-script` 接受 `.pvzt` 或 JSON，支持 `--lineup CODE`。省略 `--output` 时写到标准输出。生成成功返回 0。计划含 P0 时默认停止并返回 1，`--allow-errors` 可用于导出草稿。输入无效、读写失败、覆盖输入文件、选卡超过 10 张或模仿者超过 1 张均返回 2。

计划记录「生效时刻」，脚本按「操作时刻」预约。平地炮按陆路提前 373 cs、水路提前 378 cs。屋顶按 [AvZ2 的 RoofFire 约定](https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/inc/avz_cob_manager.h#L155-L160) 提前 387 cs 预约，由炮管理器按炮尾列和落点延迟发射。注释标出 FIFO 假定的炮尾列和实际发射时刻。白昼冰核提前 298 cs，夜间冰核和各场地樱辣提前 100 cs。垫材与铲除沿用原时刻。

省略坐标的现种冰优先选初始阵型中无需补载体的空格，存冰则从阵型中的睡眠寒冰菇选择。指定存冰格时只唤醒该格。请核对实际空位、补种冷却及模仿者变身时间。收尾炮受存活威胁和就绪炮数限制，跳过补炮可能改变后续炮序。进退关、出怪和倍速由运行器管理。

## 计划格式转换

```text
avz-agent plan convert examples/pe10.json
avz-agent plan convert examples/pe24.pvzt --to json --output plan.json
avz-agent plan convert plan.json --to pvzt --lineup CODE
```

计划命令优先按 `.json`、`.pvzt` 后缀识别输入。其他文件按首个非空白字符判断，`{` 表示 JSON。`--lineup` 可覆盖文件中的阵型。

`plan convert` 默认转为另一种格式并写到标准输出。`--to` 指定目标格式，`--output` 指定输出文件，禁止覆盖输入。输出前重新解析并核对完整的 `WavePlan`，不一致时返回 2。转换保留展开后的波次、操作顺序与检查参数，合并相同波组，省略注释、别名和说明性字段。

## 紧凑轨道语法

`.pvzt` 格式参考自 [BlueRoseMike/pvztools](https://github.com/BlueRoseMike/pvztools)（MIT 许可）并由本项目独立实现与扩展（强制效果轴、`len_min`/`len_max`、`temp_ice`、负时刻波前生效与 `cycle` 循环块）。完整语法、上游差异对比、操作符号大表、节奏模板与高频易错项统一维护于 [.pvzt 紧凑轨道编写指南](pvzt-guide.md)。下例与下一节的 JSON 计划等价，完整示例见 [PE10](../examples/pe10.pvzt) 和 [PE24](../examples/pe24.pvzt)。

```text
scene: PE
lineup: LI43NMQIf+0BJn+XFVJsVKYzdt9sSCAUtBC4dszuTGQYUlTsWEF5Vg==
len: 750
zombies: giga,football,dancing
repeat: true
sun: 500
slots: puff=2

w1~2
PP 550 @ 25 8.2  # 第 2、5 行各一炮
```

## 最小 JSON 计划

下例用十炮阵重复检查两波，时间单位为 cs。设第一波刷新为全局时刻 0。

```json
{
  "lineup": "LI43NMQIf+0BJn+XFVJsVKYzdt9sSCAUtBC4dszuTGQYUlTsWEF5Vg==",
  "scene": "PE",
  "wavelength": 750,
  "zombies": ["giga", "football", "dancing"],
  "repeat": true,
  "sun": 500,
  "slots": {"puff": 2},
  "waves": [
    {"waves": "1-2", "ops": [
      {"op": "cob", "t": 550, "rows": [2, 5], "col": 8.2}
    ]}
  ]
}
```

- `lineup` 接受紧凑码或旧版明文。命令行 `--lineup` 优先。可用 `scene` 限制场地。
- `waves` 是一组互不重叠的波组。每组的 `waves` 可填单个波号或 `"1-8,11-18"`。合并后须连续，范围为 1 至 20。完整一轮总检查跨轮复用，片段默认只检查内部，`repeat: true` 可闭合片段。
- 波组使用 `ops` 或 `cycle`。后者为多个 `{"ops": [...]}`，在每段连续波号内从第一步重新循环。步骤可覆盖组或全局的 `wavelength`、`len_min`、`len_max` 与 `zombies`（须满足 `0 < len_min <= wavelength <= len_max`）。顶层可选 `temp_ice`（非负整数，白昼开局额外备好的临时存冰格数）。重复波、空循环、未用步骤、未知字段和重复 JSON 键均报错。
- 可选 `zombies` 指定需防御的种类，默认取场地可用的全部建模种类。支持 `pole, zomboni, dancing, dolphin, football, garg, giga, digger`。伴舞与小鬼从母体推导。空数组只验资源。默认按高旗环境，不预测随机出怪。
- `game_speed` 仅用于稳定性提示。`sun` 为可选初始阳光，未提供时仅累计支出。`slots` 表示各类卡可轮用的独立冷却槽数，默认各 1。检查器不替计划验证选卡组合。

## 操作字段

`t` 为相对本波刷新的生效时刻，取不大于波长的整数（支持波前负时刻 `t < 0`，仅作用于当时已在场僵尸）。检查器自动反推发炮和用卡时刻，允许提前到上一波。坐标从 1 起，`rows` 会原序展开为多次操作，如 `[2,5,2,5]` 共耗四门炮。植物使用整数列，炮可用小数列。

| op | 参数与含义 |
| --- | --- |
| cob | `row` 或 `rows` 加 `col`，一发对应一次爆炸 |
| ending_cleanup | 同 cob，写实际选择的补炮分支。可加 `targets: ["ADIGGER_ZOMBIE"]` 检查矿工过滤，目标列表不改变爆炸范围 |
| coral_clear | 默认用冰。炮消时填 `card: "cob"` 并给水路坐标 |
| ice | 冰生效，坐标可省。白昼 `stored: true` 消耗存冰，账本只计咖啡，另验补冰容量 |
| cherry / doom / jalapeno | 需要种植坐标，按圆形或整行计伤 |
| fodder | 需要种植坐标。可填 `card` 为 `puff`（默认）、`sun_shroom`、`squash`、`tall_nut`、`lily`、`pot`。仅算卡片、阳光和接触线。`passive: false` 表示按条件垫巨人，跳过被动垫材冲突提示 |
| shovel | 给坐标与移除的 `card`，检查付费高坚果浪费 |

## 报告口径

- `cob_timeline` 按全局发射时间排列，`ready_cs` 从发射起算，另附 `flight_cs` 区间与短波复验 `pessimistic_margin_cs`。轮内或片段冷却不足报 P0 `COB_CD`；完整轮跨 `w20 -> w1` 冷却不足单列 P0 `COB_CD_WRAP`，并给出可闭环的最小终波时长 `min_w20_len_cs`。屋顶按效果顺序预留炮并展开全部轮换相位；陆路安全窗另扣 `0..3 cs` 空行延迟。参见[轨道理论 §3](knowledge/03-orbit-and-rhythm-theory.md)与[IR 算法白皮书](algorithms/ir-and-envelope.md)。
- `duration_cs` 只累计标称波长；每波另给出 `[min_len, max_len]`。左端短波触发冷却不足或操作跨波时，分别报 P1 `EARLY_REFRESH_COB_CD`、`EARLY_REFRESH_CARD_CD`、`EARLY_REFRESH_STORED_ICE_DEFICIT` 与 `EARLY_REFRESH_OVERRUN`；右端长波累积跨波触线时报 P1 `LATE_REFRESH_SMASH_LINE`。炮与卡每跨一次完整的 w20 到下轮 w1，另加 `transition_cs = 599`（依据 `GameConstants.h:L41`、`Board.cpp:L1233-1235,5461,5486`）。
- `card_ledger` 同样按实际时刻与槽数闭合，并附 `pessimistic_margin_cs`。白昼冰核按 `298..299 cs` 提前量计咖啡与现种卡，夜间及樱辣按 `100 cs`。指定坐标时为空水格、屋顶格补算首次载体。阳光不含自然收入、运行时修补和存冰补货。
- 存冰以开局睡眠寒冰菇（`0x0E`）加 `temp_ice` 为初始库存，结合现种冰用卡预留区间与 `slots.ice`（每卡 `5000 cs` 冷却，`Plant.cpp:L39`）估算最快补货，逐次输出 `waves[].ice_schedule`（含 `wake_index`、`hit_cs`、`needed_by_cs`、`ready_cs`、`margin_cs`、`deficit_cs`、`empty_slots`、`idle_card_slots`）。双冰开局满位、w1 至 w3 未用冰且后续依赖补货时提示 P2 `ICE_STOCK_IDLE`；供不应求或稳态速率超限时报 P1 `STORED_ICE_DEFICIT`（短波复验失守时报 P1 `EARLY_REFRESH_STORED_ICE_DEFICIT`）。
- `--pressure 00` 且波次含 `zomboni` 时，报告波次对象附加 `zomboni_wave`、`zomboni_rows`（每行 `row`、`col`、`plant`、`contact_x`、`upper_bound_cs`）与 `zomboni_upper_bound_cs`；对应 `EARLY_REFRESH_*` 告警同步附加相同字段。
- 风险审计在既有炸点覆盖率检查之外，独立输出 P1 `IMP_EAT_WINDOW`（逐条抛物线投鬼啃穿窗口与超时 `overdue_cs`）与 P1 `DIGGER_TUNNEL_LEFT_MISS`（`State = 32` 地下矿工左界漏出像素 `miss_px` 与安全列 `max_col`）；详见「专项风险校验规则」。
- `waves[].windows` 给出各核心操作的双边安全窗 `[t_min, t_max]` 及左右余量 `left_margin_cs` / `right_margin_cs`；原生延迟超窗报 P1 `ACTIVATION_DELAY`，启用 `--jitter-cs` 时对两端及 `2N` 复用余量不足者报 P1 `FRAGILE_TIMING`。

### 坐标与命中

`waves[].snapshots` 在各生效时刻及波末给出 `rows`、跨波巨人 `carry` 与逐落点 `coverage`。坐标为存活且未受阻时的内存 mX 和对应列。快端沿用静态体检的最大速度参数，慢端按最小动画均速，冰瓜覆盖行允许持续减速。冰车分段求解。伴舞按首召窗口与最大剩余埋深估算。

- `ice` 和冰消珊瑚作用于当时在场的各行巨人。冻结与减速共用 1999 cs 窗口，首次冻结 399 至 599 cs，已减速时冻结 299 至 399 cs。投掷取最早解冻时刻，冻结时暂停，正常速度需 105 cs，全程减速需 210 cs。依据[实体数值](knowledge/01-entities-and-numbers.md) 第 18、328、495 行，`Plant.cpp:L4249-4255`、`Zombie.cpp:L4508-4524,6553-6575,7461-7478,8349-8372` 和《精确数据》（PVZ 中文 Wiki）第 639-642 行。
- 巨人低于半血且存活时按条件投掷。平地离手后第 `t` cs，`x = 巨人起投位置 - 133 - 3t`，`h = 88 + vZ·t - 0.05·t(t+1)/2`，其中 `vZ = 0.5·(投距/3)·0.05`。小鬼判定盒顶边为 `int(mY - h)`，底边为顶边加 115。炮与樱桃均按爆心到矩形的最短距离判定，相切算命中。依据 `Zombie.h:L32`、`Zombie.cpp:L131,2137-2195,2252-2268,3837-3847,6063-6067,8258-8274`、`Board.cpp:L9204-9248,9713-9735`、`Plant.cpp:L4354-4359`、`Projectile.cpp:L613`。
- `altitude_min` 和 `altitude` 表示高度下界与上界。跨波小鬼保留 `from_wave`，直到所有可能轨迹均已落地。横向和高度分别取包络，屋顶忽略飞行中坡高变化。检查器不逐帧重放啃食、碰撞和随机索敌。
- `full` 表示覆盖整个投影区间，`partial` 表示部分可能命中，`miss` 表示未覆盖。炮、樱桃、核弹和辣椒按类型与落点分别检查。每个炸点独立提示潜在漏炸，拦截炮也可能得到提示。

### 收尾分级

巨人按行累积灰烬伤害，`ending.damage` 计可能命中，`guaranteed` 只计全区间命中，各自计至首次致死。第 9、19、20 波新生巨人结合单怪自然输出模型给出 `natural_damage`（无滞留保守下界）与 `sustained_damage`（接触线持续拖延估计）：

- 灰烬与 `sustained_damage` 合计不足且 `io_level == 0` 时，报 P0 `ENDING_DAMAGE`。
- 灰烬不足但 `io_level >= 1` 或 `sustained_damage` 可补足缺口时，报 P1 `ENDING_NATURAL_OUTPUT`，提示核对拖延与索敌。
- 仅全覆盖伤害不足时，报 P1 `ENDING_PARTIAL`。
- 第 20 波若 `guaranteed + natural_damage < HP` 且无显式 `ending_cleanup` 收尾炮，另报 P1 `W20_MANUAL_ENDING`。

## 回归计划

[PE10](../examples/pe10.json) 与 [PE24](../examples/pe24.json) 从 `scripts/` 的两份纯策略提取固定分支。示例波长与补炮时刻是待检查的排程假设，实战协程会根据残怪、刷新和就绪数改变分支。

- PE10 常规波按 750 cs，w10 按 800 cs，三次收尾各安排四对炮。最小发炮间隔 3750 cs，余量 +275 cs。
- PE24 常规波按 601 cs，依次使用 PPDD、PPI 和 PPSSDD，PPI 假定可唤醒存冰。各收尾安排一对 960 cs 补炮，w20 另用一门水路炮消珊瑚。最小间隔 3606 cs，余量 +131 cs。若收尾提前至 953 cs，余量降至 +124 cs。

# M2a 棋盘推演与计划检查

`check-plan` 读取 JSON 或 `.pvzt` 计划，根据阵型、预定波长与操作生效时刻做离线验算。只依赖 Python 3.11+ 标准库。检查器不启动游戏，也不生成 C++。

```text
python -m agents_vs_zombies check-plan examples/pe10.json
python -m agents_vs_zombies check-plan examples/pe10.pvzt --chunks --waves 9,19,20
python -m agents_vs_zombies check-plan examples/pe10.pvzt --detail --waves 9
python -m agents_vs_zombies check-plan examples/pe24.pvzt --waves 1%4 --no-filter
python -m agents_vs_zombies check-plan examples/pe24.json --json
python -m agents_vs_zombies check-plan plan.json --lineup CODE
```

## 分波检查流程

按「先大后小」的顺序检查。先从默认中文总结的 P0 硬伤和 P1 风险锁定目标波，再用 `--chunks --waves 9,19,20` 查看血量块，最后用 `--detail --waves 9` 核对单波坐标和资源时间轴。P2 提示阳光、存冰和换炮条件。零 P0 仍可能有漏炸风险。

`--chunks` 和 `--detail` 默认展示全部波次。单用 `--waves` 自动展示血量块。选择器沿用轨道波头语法，可省略开头的 `w`，如 `4-8`、`w4~8`、`1~8,11~18`、`1%4`。重复波、计划外波号或非法选择器返回 2。

选波仅限制逐波记录和相关告警。跨波残血、炮复用、卡片冷却、资源概况和告警总数均按完整计划计算。`--json` 始终输出完整结构。退出码 0 表示全程没有 P0，1 表示有 P0，2 表示输入无效。

### 推演态血量块

表头上方给出全程炮卡最小复用余量及瓶颈生效时刻。相同告警按波次合并，`w(k-1)→wk` 表示上一波的巨人在当前波触线。

- 「行组」合并位置、血量、跨波巨人、命中和过滤状态相同的行。「血量块」列出每行的推演种类，不能据此推断实战出怪数量。
- 「来源」用「本波」或 `w-1`、`w-2` 表示相对波次。同波长、操作和本波推演结果相同的波共用表格，忽略存冰格坐标差异。跨波条目有差异时，`@w2~8` 表示该块只适用于所列波次。
- 「有效血量」按[本体与一类饰品](knowledge/01-entities-and-numbers.md)之和计算。新生单位用初始值，跨波巨人用命中前的余血区间。「x 区间（列）」为各成员自由移动的列坐标包络。同来源、同命中的地面单位先按空间间隔（至多 120 px）分组，再按血量差（至多 200 HP 或较高血量的 15%，取较大值）分层。跨波巨人、空中小鬼和破土伴舞单列。
- 「命中与风险」标出全覆、`partial`、`miss`、触砸炮线、高度、破土埋深与收尾余血。炸点按同一时刻首次出现的顺序从 `#1` 编号，相同炸点共用编号。纯波末快照只在有跨波巨人、小鬼、触线或收尾记录时展开。

默认按 M1 后场审计过滤矿工和已落地小鬼。矿工要求后场无暴露格，小鬼要求前四列均可清理且落点区无裸露格或二列盲点。快照标题列出已滤种类、行和总条数。空中小鬼始终保留。使用 `--no-filter` 可查看全部推演条目。

## M2b 纯净 AvZ2 骨架生成

推荐流程为 `plan.pvzt → check-plan → gen-script → check-script → run`。先核对计划的 P0 和 P1，再生成 C++20 脚本。按阵型补全脚本末尾的巨人分支、补冰和换炮逻辑后，重新检查脚本。实战使用与计划一致的阵型码。

```text
python -m agents_vs_zombies check-plan plan.pvzt
python -m agents_vs_zombies gen-script plan.pvzt --output strategy.cpp
python -m agents_vs_zombies check-script strategy.cpp
python -m agents_vs_zombies run --script strategy.cpp --lineup CODE
```

`gen-script` 接受 `.pvzt` 或 JSON，支持 `--lineup CODE`。省略 `--output` 时写到标准输出。生成成功返回 0。计划含 P0 时默认停止并返回 1，`--allow-errors` 可用于导出草稿。输入无效、读写失败、覆盖输入文件、选卡超过 10 张或模仿者超过 1 张均返回 2。

计划记录「生效时刻」，脚本按「操作时刻」预约。平地炮按陆路提前 373 cs、水路提前 378 cs。屋顶按 [AvZ2 的 RoofFire 约定](https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/inc/avz_cob_manager.h#L155-L160) 提前 387 cs 预约，由炮管理器按炮尾列和落点延迟发射。注释标出 FIFO 假定的炮尾列和实际发射时刻。白昼冰核提前 298 cs，夜间冰核和各场地樱辣提前 100 cs。垫材与铲除沿用原时刻。

省略坐标的现种冰优先选初始阵型中无需补载体的空格，存冰则从阵型中的睡眠寒冰菇选择。指定存冰格时只唤醒该格。请核对实际空位、补种冷却及模仿者变身时间。收尾炮受存活威胁和就绪炮数限制，跳过补炮可能改变后续炮序。进退关、出怪和倍速由运行器管理。

## 计划格式转换

```text
python -m agents_vs_zombies plan convert examples/pe10.json
python -m agents_vs_zombies plan convert examples/pe24.pvzt --to json --output plan.json
python -m agents_vs_zombies plan convert plan.json --to pvzt --lineup CODE
```

计划命令优先按 `.json`、`.pvzt` 后缀识别输入。其他文件按首个非空白字符判断，`{` 表示 JSON。`--lineup` 可覆盖文件中的阵型。

`plan convert` 默认转为另一种格式并写到标准输出。`--to` 指定目标格式，`--output` 指定输出文件，禁止覆盖输入。输出前重新解析并核对完整的 `WavePlan`，不一致时返回 2。转换保留展开后的波次、操作顺序与检查参数，合并相同波组，省略注释、别名和说明性字段。

## 紧凑轨道语法

速查模板与常见易错项见 [.pvzt 紧凑轨道编写指南](pvzt-guide.md)。下例与下一节的 JSON 计划等价，完整示例见 [PE10](../examples/pe10.pvzt) 和 [PE24](../examples/pe24.pvzt)。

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

- 首个波头前使用「字段名: 值」。`len` 和 `speed` 分别是 `wavelength` 和 `game_speed` 的简写。波长可填整数 cs 或秒数（如 `7.5s`），秒数乘 100 后取整到最近的 cs。`zombies` 和 `slots` 用空格或逗号分隔，`zombies: none` 与 `zombies: []` 等价。仅支持默认的 `timing: effect`，拒绝 `operation`。忽略 `rhythm`、`dialect`、`cards`、`protect`。
- `#` 至行尾为注释。支持全角标点「：，～＠＆；＃」。波头可写 `w1~8,11~18`、`W9-10 len 800 zombies giga`。`w1~8%3` 选第 1、4、7 波，`w1%4` 从第 1 波起每隔 4 波选一次，范围截至第 20 波。各组合并后仍须连续且无重复。
- `w4~8 cycle` 开始循环，独占一行的 `---` 或 `step` 分隔步骤。波头和 `step` 后可依次加 `len 波长`、`zombies 种类`。
- 操作格式为「符号 时刻 @ 行号串 列」，`@` 可省略。`;` 等同换行，`&` 右侧省略时刻时沿用前一操作的开始时刻，如 `PP 295 @ 2525 8.8 & I* @ 4 9`。`+N` 相对本波或本步骤上一操作的开始时刻计算。行号串按原序展开，保留重复行。

| 符号 | 含义 |
| --- | --- |
| `P S B D`、`PP SS BB DD` | 炮击。双字母至少指定两行 |
| `E EE` | 收尾炮，`EE` 至少两行。可加目标过滤，如 `E[ADIGGER_ZOMBIE]`、`EE[digger,imp]` |
| `I I*`、`CORAL CORAL* CORAL:cob` | 现种冰、存冰，以及冰消、存冰消、炮消珊瑚。冰可省坐标 |
| `A N J` | 樱桃、核弹、辣椒。`A'` 同 `J` |
| `C c C:卡名 W` | 默认小喷，`W` 同 `C:squash`。操作符末尾加 `!` 表示条件垫材，如 `C! 500 @ 2 8` 仅在该行有巨人时种植。`C 500~620 25 8` 在 500 cs 种下，620 cs 原位铲除 |
| `X SHOVEL` | 铲除，默认小喷，可指定卡名，如 `X:tall_nut` |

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
- 波组使用 `ops` 或 `cycle`。后者为多个 `{"ops": [...]}`，在每段连续波号内从第一步重新循环。步骤可覆盖组或全局的 `wavelength` 和 `zombies`。重复波、空循环、未用步骤、未知字段和重复 JSON 键均报错。
- 可选 `zombies` 指定需防御的种类，默认取场地可用的全部建模种类。支持 `pole, zomboni, dancing, dolphin, football, garg, giga, digger`。伴舞与小鬼从母体推导。空数组只验资源。默认按高旗环境，不预测随机出怪。
- `game_speed` 仅用于稳定性提示。`sun` 为可选初始阳光，未提供时仅累计支出。`slots` 表示各类卡可轮用的独立冷却槽数，默认各 1。检查器不替计划验证选卡组合。

## 操作字段

`t` 为本波刷新后的生效时刻，取 0 至波长之间的整数。检查器自动反推发炮和用卡时刻，允许提前到上一波。坐标从 1 起，`rows` 会原序展开为多次操作，如 `[2,5,2,5]` 共耗四门炮。植物使用整数列，炮可用小数列。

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

- `cob_timeline` 按全局发射时间排列，`ready_cs` 从发射起算。对每次发射向前找相隔炮数的那次发射，允许回溯多轮。`cob_reuse_margin` 是所有复用间隔减 3475 的最小值。屋顶按效果顺序预留炮并检查尾列轮换。陆路按有目标的 373 cs、水路按 378 cs 反推，不预测空行延迟。参见[轨道理论 §3](knowledge/03-orbit-and-rhythm-theory.md)。
- `duration_cs` 只累计波长。炮与卡每跨一次完整的 w20 到下轮 w1，另加 `transition_cs = 599`。第 2 轮起首波倒计时初值为 600，首次递减后剩 599 cs。未叠加退场白字的 500 cs 或选卡等待。片段循环的过渡时间为 0。依据[出怪与刷新 §4.1](knowledge/02-spawning-refresh-and-board.md) 第 297、315、461 行，`GameConstants.h:L41`、`Board.cpp:L1233-1235,1954,5461,5486-5488`。
- `card_ledger` 同样按实际时刻与槽数闭合。白昼冰核按 298 cs 提前量计咖啡与现种卡，夜间及樱辣按 100 cs。指定坐标时为空水格、屋顶格补算首次载体。阳光不含自然收入、运行时修补和存冰补货。不模拟弹坑、动态叠种或铲种合法性。
- 存冰以睡眠寒冰菇（`0x0E`）为初始库存，另计操作明确指定的空存冰位。咖啡使用时必须有库存，冰生效时腾出位置。按 `slots.ice`（默认 1，双冰填 2）和每卡 5000 cs 冷却（`Plant.cpp:L39`）估算最快补货。双冰开局满位、w1 至 w3 未用冰且后续依赖补货时提示 P2 `ICE_STOCK_IDLE`。任一唤醒时刻供不应求，或重复周期内补冰及现种总量超过持续供给时，报 P1 `STORED_ICE_DEFICIT`。按总库存估算，未排定逐格补种或现种卡与补货的具体轮换。

### 坐标与命中

`waves[].snapshots` 在各生效时刻及波末给出 `rows`、跨波巨人 `carry` 与逐落点 `coverage`。坐标为存活且未受阻时的内存 mX 和对应列。快端沿用 M1 最大速度参数，慢端按最小动画均速，冰瓜覆盖行允许持续减速。冰车分段求解。伴舞按首召窗口与最大剩余埋深估算。

- `ice` 和冰消珊瑚作用于当时在场的各行巨人。冻结与减速共用 1999 cs 窗口，首次冻结 399 至 599 cs，已减速时冻结 299 至 399 cs。投掷取最早解冻时刻，冻结时暂停，正常速度需 105 cs，全程减速需 210 cs。依据[实体数值](knowledge/01-entities-and-numbers.md) 第 18、328、495 行，`Plant.cpp:L4249-4255`、`Zombie.cpp:L4508-4524,6553-6575,7461-7478,8349-8372` 和《精确数据》（PVZ 中文 Wiki）第 639-642 行。
- 巨人低于半血且存活时按条件投掷。平地离手后第 `t` cs，`x = 巨人起投位置 - 133 - 3t`，`h = 88 + vZ·t - 0.05·t(t+1)/2`，其中 `vZ = 0.5·(投距/3)·0.05`。小鬼判定盒顶边为 `int(mY - h)`，底边为顶边加 115。炮与樱桃均按爆心到矩形的最短距离判定，相切算命中。依据 `Zombie.h:L32`、`Zombie.cpp:L131,2137-2195,2252-2268,3837-3847,6063-6067,8258-8274`、`Board.cpp:L9204-9248,9713-9735`、`Plant.cpp:L4354-4359`、`Projectile.cpp:L613`。
- `altitude_min` 和 `altitude` 表示高度下界与上界。跨波小鬼保留 `from_wave`，直到所有可能轨迹均已落地。横向和高度分别取包络，屋顶忽略飞行中坡高变化。检查器不逐帧重放啃食、碰撞和随机索敌。
- `full` 表示覆盖整个投影区间，`partial` 表示部分可能命中，`miss` 表示未覆盖。炮、樱桃、核弹和辣椒按类型与落点分别检查。每个炸点独立提示潜在漏炸，拦截炮也可能得到提示。

### 收尾分级

巨人按行累积灰烬伤害，`ending.damage` 计可能命中，`guaranteed` 只计全区间命中，各自计至首次致死。跨波残血取上下界，达到可能致死后仍检查首次接触风险。第 9、19、20 波新生巨人按 M1 `analyze_combat` 的陆路 `io_level` 分级。

- 可能伤害不足且 IO 为 0 时，报 P0 `ENDING_DAMAGE`。
- 可能伤害不足且 IO 至少为 1 时，报 P1 `ENDING_NATURAL_OUTPUT`，列出 IO 和需自然输出补足的 HP。仍须核对垫材与拖延时间，静态 IO 不保证实战击杀。
- 仅全覆盖伤害不足时，报 P1 `ENDING_PARTIAL`。

## 回归计划

[PE10](../examples/pe10.json) 与 [PE24](../examples/pe24.json) 从 `scripts/` 的两份纯策略提取固定分支。示例波长与补炮时刻是待检查的排程假设，实战协程会根据残怪、刷新和就绪数改变分支。

- PE10 常规波按 750 cs，w10 按 800 cs，三次收尾各安排四对炮。最小发炮间隔 3750 cs，余量 +275 cs。
- PE24 常规波按 601 cs，依次使用 PPDD、PPI 和 PPSSDD，PPI 假定可唤醒存冰。各收尾安排一对 960 cs 补炮，w20 另用一门水路炮消珊瑚。最小间隔 3606 cs，余量 +131 cs。若收尾提前至 953 cs，余量降至 +124 cs。

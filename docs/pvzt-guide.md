# `.pvzt` 紧凑轨道编写指南

本文档面向策略作者与 LLM 智能体，提供 `.pvzt` 效果轴计划的速查语法、常见节奏模板、易错项对照与 CLI 闭环命令。离线推演规则与物理判定口径详见 [docs/check-plan.md](check-plan.md) 与 [IR 与闭式解析包络算法白皮书](algorithms/ir-and-envelope.md)；轨道理论记法与 `.pvzt` 词法、中英术语及 `AvZ2` 符号的四向对照见 [docs/knowledge/00-glossary.md](knowledge/00-glossary.md)。

## 上游渊源与本项目扩展

`.pvzt` 轨道格式的基础风格参考自上游开源项目 [BlueRoseMike/pvztools](https://github.com/BlueRoseMike/pvztools)（MIT 许可，详见其 [track-format.md](https://github.com/BlueRoseMike/pvztools/blob/main/docs/track-format.md) 第 4 节）。本项目独立实现了 `.pvzt` 解析与导出引擎，未引入上游代码或运行时依赖。

为服务于离线闭式物理推演、双端悲观边界校验与 `AvZ2` 骨架生成，本项目在上游基础轨道语法之上作出了以下明确扩展与约束：

| 维度 | 上游 `pvztools` 基础设计 | 本项目扩展与校验约束 |
| :--- | :--- | :--- |
| 时间基准 | 面向轨道描述与执行调度 | 强制全篇采用相对刷新的**效果轴**（`timing: effect`），支持波前负时刻（`t < 0`），自动反推炮弹飞行与咖啡提前量 |
| 头部字段 | 基础元数据与节奏说明 | 兼容忽略上游常见说明键（`rhythm`、`dialect`、`cards`、`protect`）；新增 `len_min` / `len_max`、`temp_ice`、`slots`、`sun`、`game_speed`、`repeat` |
| 波头与循环 | 按波段与波次组织操作 | 扩展步进选择器（`w1~7%3`）、`cycle` 多步循环块及波级/步骤级 `len_min` / `len_max` / `zombies` 覆盖 |
| 专用操作扩展 | 炮击、种植、铲除基础动作 | 扩展白昼存冰 `I*`、消珊瑚 `CORAL`/`CORAL*`/`CORAL:cob`、带目标过滤的收尾炮 `E[targets]`、条件垫材 `C!`/`W!`、定时铲除窗 `C T1~T2` 与同刻/相对串联 `&` / `+N` |
| 往返守恒 | 语法校验与格式转换 | `plan convert` 与 `WavePlan` IR 内置往返一致性断言，确保 `.pvzt` 与 JSON 互转不丢操作 |

## 核心约定

编写 `.pvzt` 文件前，先确认以下四条约束：

1. **全篇使用效果轴**：所有时刻均为相对本波刷新的**生效时刻**（单位 `cs`，整数且满足 `t <= wavelength`）。负值表示波前生效，例如 `I -50` 只冻结当时已在场的僵尸。不要手动减去 `373`/`378`/`387` 飞行时间或 `298`/`100` 种植提前量，编译器会自动反推。
2. **坐标统一 1 起**：行号与列号均从 `1` 起算。炮击支持小数列（如 `8.2`、`7.5875`）；植物种植与铲除仅接受整数列。
3. **波段连续且无重复**：所有波块合并后须构成 `1..20` 内的连续整数区间，同一波号只能出现一次。
4. **首波头前声明头部**：`key: value` 头部字段必须写在首个 `w...` 波头之前；`#` 至行尾为注释，支持全角标点 `：，～＠＆；＃`。

## 头部字段速查

| 字段名 | 简写 | 必填 | 格式与说明 |
| :--- | :--- | :---: | :--- |
| `lineup` | 无 | 是 | RFC 1437 紧凑阵型码或旧版明文；命令行 `--lineup` 优先 |
| `scene` | 无 | 否 | `DE`、`NE`、`PE`、`FE`、`RE`、`ME`，须与阵型一致 |
| `wavelength` | `len` | 否 | 全局默认波长；支持整数 `cs`（如 `750`）或秒数（如 `7.5s`） |
| `len_min` / `len_max` | 无 | 否 | 最短与最长波长，可单独指定，单位同 `len`，须满足 `0 < len_min <= len <= len_max` |
| `temp_ice` | 无 | 否 | 白昼开局额外备好的存冰格数，非负整数，默认 `0`。不含阵型中已有的睡冰，不会自动生成种植操作 |
| `game_speed` | `speed` | 否 | 计划运行倍速（正数，用于稳定性提示） |
| `sun` | 无 | 否 | 初始阳光（非负整数）；省略时仅统计累计支出 |
| `zombies` | 无 | 否 | 防御种类清单，空格或逗号分隔；`none` 或 `[]` 表示空表 |
| `slots` | 无 | 否 | 多槽卡片声明，格式 `卡名=槽数`（如 `puff=2 ice=2`） |
| `repeat` | 无 | 否 | `true` 或 `false`；完整 20 波固定开启跨轮闭合检查 |
| `timing` | 无 | 否 | 仅支持 `effect`（默认）；填写 `operation` 直接报错 |

> [!NOTE]
> 上游社区 `.pvzt` 常见的说明性头部（`rhythm`、`dialect`、`cards`、`protect`）会被自动忽略，便于直接复用社区轨道文件；其余未知键会触发带行号的解析错误。

## 波块选择器与循环写法

波头通用格式为 `w<选择器> [cycle] [len <波长>] [len_min <下界>] [len_max <上界>] [zombies <种类>]`（`w` 不区分大小写）。

| 写法 | 展开结果 | 典型用途 |
| :--- | :--- | :--- |
| `w1~8,11~18` | `1..8` 与 `11..18` | 常规波共享同一套操作 |
| `w9,19 len 3000` | 第 9、19 波，波长覆盖为 `3000 cs` | 收尾波加长与补炮 |
| `w1~7%3,11~17%3` | `1, 4, 7, 11, 14, 17` | 三波循环的第 1 拍 |
| `w2~8%3,12%3` | `2, 5, 8, 12, 15, 18` | 省略上界时步进至第 20 波 |
| `w4~8 cycle` | 块内用 `---` 或 `step` 分隔多步 | 按连续波段循环切换冰格或节奏 |

`cycle` 块内每个步骤均可单独覆盖波长与出怪表，例如 `step len 900 zombies giga`。波段内必须用满全部步骤，不能留空步骤或未触发的冗余步骤。

### 波长区间与压力选项

`len_min`、`len_max` 可写在头部、波头和 `step` 中，逐项继承，后者优先。JSON 在顶层、波组和循环步骤使用同名整数（cs），`temp_ice` 仅在顶层声明。转换时保留显式端点，省略的端点由检查器推导。

```text
lineup: 0
len: 1200
temp_ice: 2
w1~2 len_min 601 len_max 1800
I* 300
```

`check-plan --pressure auto` 默认保留计划出怪表，同时探测轻压提前刷新和超时延后。选 `GG` 探测有巨人的重压情形，`0G` 去掉红眼，`00` 去掉两类巨人，`nominal` 将省略的端点设为名义波长。各档均尊重显式区间。

`--jitter-cs N` 按非负整数开启双向偏移探测，默认 `0`。例如 `--jitter-cs 2` 检查提前、延后各 2 cs 以及相邻复用压缩 4 cs 的风险。`FRAGILE_TIMING` 属于 P1。用 `--detail` 查看单项窗口，用 `--json` 查看 `waves[].windows`、波长端点和资源账本的 `pessimistic_margin_cs`。

## 操作符号速查

单条操作格式为 `符号 [时刻] [@] [行号串 列]`。行号串按原序逐位展开（如 `25` 表示第 2、5 行，`2525` 表示 `2, 5, 2, 5` 共四炮），`@` 可省略。

| 符号 | 对应语义 | 参数与约束 |
| :--- | :--- | :--- |
| `P` / `S` / `B` / `D` | 单炮或多行炮击 | 支持 1 位或多位行号串与小数列 |
| `PP` / `SS` / `BB` / `DD` | 双炮或四炮齐射 | 至少指定 2 位行号（如 `PP 550 @ 25 8.2`、`PP 295 @ 2525 8.8`） |
| `E` / `EE` | 收尾补炮（`ending_cleanup`） | `EE` 至少 2 位行号；可用 `E[ADIGGER_ZOMBIE]` 或 `EE[digger,imp]` 声明目标 |
| `I` / `I*` | 现种冰 / 白昼存冰唤醒 | 坐标可省；`I*` 仅用于白昼（`DE`/`PE`/`RE`），账本只计咖啡豆 |
| `CORAL` / `CORAL*` / `CORAL:cob` | 现种冰 / 存冰 / 炮消珊瑚 | 仅水路场地可用；`CORAL:cob` 须落在水路行（3 或 4） |
| `A` / `N` / `J`（或 `A'`） | 樱桃 / 毁灭菇 / 辣椒 | 须指定整数列坐标 |
| `C` / `c` / `C:<卡名>` / `W` | 垫材（默认 `puff`，`W` 等同 `C:squash`） | 卡名支持 `puff`、`sun_shroom`、`lily`、`pot`、`squash`、`tall_nut` |
| `C!` / `W!` / `C:<卡名>!` | 条件主动垫材（`passive=false`） | `gen-script` 自动包裹行内巨人检测 |
| `C T1~T2 @ 行 列` | 垫材与定时铲除窗 | 等价于 `T1` 种植并在 `T2` 自动生成同格同卡 `shovel` |
| `X` / `SHOVEL` / `X:<卡名>` | 铲除植物（默认 `puff`） | `gen-script` 生成 `std::vector<int>{TYPE}` 安全重载 |

时间串联语法：

- `;` 等同换行，按顺序记录两条操作。
- `&` 表示同刻操作，右侧省略时刻时自动沿用前一操作的起始时刻（如 `PP 600 @ 25 8.8 & A @ 5 9`）。
- `+N` 表示相对本波（或本 `cycle` 步骤）上一操作起始时刻偏移 `N cs`（如 `PP 359 @ 25 8.8` 后接 `PP +107 @ 15 7.7`）。

## 典型节奏模板

### 1. 固定周期纯炮与关底冰消珊瑚（PE 十炮）

完整样例见 [examples/pe10.pvzt](../examples/pe10.pvzt)：

```text
scene: PE
lineup: LI43NMQIf+0BJn+XFVJsVKYzdt9sSCAUtBC4dszuTGQYUlTsWEF5Vg==
len: 750
speed: 3

w1~8,11~18
PP 550 @ 25 8.2

w9,19 len 3000
PP 550 @ 25 8.2
EE 1300 @ 25 8.2
EE 2050 @ 25 8.2
EE 2800 @ 25 8.2

w10 len 800
PP 600 @ 25 8.8 & A @ 5 9

w20 len 3050
CORAL 100 @ 3 8
PP 600 @ 25 8.25
EE 1300 @ 25 8.2
EE 2050 @ 25 8.2
EE 2800 @ 25 8.2
```

### 2. 循环存冰与多拍变速（`cycle` 块写法）

以下两波片段演示 `cycle` 轮换存冰格、相对时刻 `+107`、垫材铲除窗与多槽声明：

```text
scene: PE
lineup: LI43bJyUlNTYBS00RdPXWnxsNHHS3FlXRbJUVHQGQ8pW
len: 601
slots: puff=2
repeat: true

w1~6 cycle
PP 359 @ 25 8.8
PP +107 @ 15 7.7
---
PP 295 @ 25 8.8 & I* @ 4 9
---
PP 295 @ 2525 8.8
PP 405 @ 15 8.8
```

### 3. 垫材窗、条件垫材与夜间无咖啡豆

```text
scene: NE
lineup: 3
len: 750
zombies: giga,football
repeat: false

w1
I 100 @ 1 8 & N 100 @ 3 8
C 500~620 @ 2 8 & C:sun_shroom! @ 1 8
```

## 高频易错项对照

| 常见错误 | 报错或隐患 | 正确写法 |
| :--- | :--- | :--- |
| 把发炮时刻直接写入计划（如 `PP -32`） | 编译器将其视为波前生效，再扣一次飞行时间 | 写炮弹生效时刻（如 `PP 341 @ 25 8.8`） |
| 双字母炮符号只写一行（如 `PP 550 @ 2 8.2`） | 报错 `PP requires at least two rows` | 单门炮用 `P`，双门炮提供两位行号（`25`） |
| 白昼唤醒存冰写成 `I` 而非 `I*` | 误扣寒冰菇卡片冷却与阳光，未核对存冰库存 | 唤醒存冰写 `I*`，现种冰写 `I` |
| 夜间场地使用 `I*` 或 `CORAL*` | 报错 `Stored ice requires daytime coffee` | 夜场统一使用现种冰 `I` / `CORAL` |
| 在非 `fodder` 操作上写 `T1~T2` 窗口 | 报错 `Expected a forward fodder window` | 仅垫材符号（`C`/`c`/`W`）支持 `T1~T2` 铲除窗 |
| 选卡推导超过 10 张或出现 2 张模仿者 | `gen-script` 返回退出码 2 拒绝生成 | 精简用卡种类，确保 `slots` 中至多 1 种卡 `>= 2` |
| 计划含 P0 硬伤时直接生成脚本 | `gen-script` 默认拦截并返回退出码 1 | 先用 `check-plan` 修复 P0；确需草稿时加 `--allow-errors` |

## 推荐 CLI 闭环

安装工具后，终端可直接使用 `avz-agent`（等同 `python -m agents_vs_zombies`）：

```powershell
# 1. 双向格式转换（内置往返守恒校验）
avz-agent plan convert examples/pe10.json

# 2. 先大后小离线推演：先读中文摘要，再按目标波钻取推演态血量块
avz-agent check-plan plan.pvzt
avz-agent check-plan plan.pvzt --waves 9,19,20
avz-agent check-plan plan.pvzt --detail --waves 9 --pressure 0G --jitter-cs 2

# 3. 单向生成纯净 AvZ2 C++20 骨架并执行静态与 32 位 Clang 校验
avz-agent gen-script plan.pvzt --output scripts/my_strategy.cpp
avz-agent check-script scripts/my_strategy.cpp
```

# 生存无尽术语与符号四向对照词典

本词典面向英文思维链（CoT）LLM 与人类协作者，建立「中文社区与轨道理论术语 — 英文标准名与推理锚点 — `AvZ2`/反编译代码符号 — `.pvzt`/IR 词法与 slug」四向映射。全篇数值与枚举核验自 `docs/knowledge/01`–`05`、`external/AsmVsZombies/inc/avz_types.h` 及仓库编译器与诊断源码（`compiler/ir.py`、`compiler/pvzt.py`、`compiler/chunks.py`、`diagnostics/hp_chunk.py`）。坐标默认采用 1 起 `(row, col)`，0 起底层接口单独注明。

## 符号覆盖与词法隔离

英文 PvZ 社区并存两套相互冲突的记法（早期休闲攻略缩写与借用中文社区的现代硬核轨道记法），同时仓库内的 `.pvzt` 编译器词法与轨道理论记法也存在有意差异。LLM 在英文 CoT 推理、生成 `.pvzt` 计划、构建计划 IR 或编写 `AvZ2` C++20 代码时，必须严格遵守以下约束。

### 单字母算子优先级覆盖

以下覆盖规则采用轨道理论算子体系，严禁混入旧英文休闲攻略缩写：

- `P` = 玉米炮（`ACOB_CANNON`），绝非旧攻略的 `Pool lane`。
- `A` = 樱桃炸弹（`ACHERRY_BOMB`）；`A'` 或 `J` = 火爆辣椒（`AJALAPENO`）；`a` = 窝瓜（`ASQUASH`）。
- `N` = 毁灭菇（`ADOOM_SHROOM`）；`N'` = 复制核（`AM_DOOM_SHROOM`）。
- `I` = 寒冰菇（`AICE_SHROOM`）；`I'` = 复制冰（`AM_ICE_SHROOM`），绝非旧攻略的 `Inner lane`。
- `D` = 延迟或拦截玉米炮（Delayed/Intercept Cob），绝非旧攻略的 `Doom-shroom`。
- `C` / `c` = 垫材（`Fodder`），绝非旧攻略的 `Cherry Bomb`。仅在 2025 版 `A` 系节奏展开式（如 `A4: P|C|C`）中临时充当 `N/N'/I` 占位符，在旧节奏名 `C2`/`C3` 中表示 `Card`，须按作用域隔离。

### 轨道记法与编译器词法隔离

轨道理论侧重描述战术语义，`.pvzt` 与计划 IR 侧重无歧义编译。涉及以下易混符号时，必须按层级严格隔离：

| 战术概念 | 轨道理论记法 | `.pvzt` 词法 | 计划 IR 字段 | 隔离说明 |
| :--- | :--- | :--- | :--- | :--- |
| 窝瓜 | `a` | `W` 或 `C:squash` | `op: fodder, card: squash` | `.pvzt` 不识别小写 `a`；`W!` 为条件主动窝瓜 |
| 复制核 / 复制冰 | `N'` / `I'` | 头部 `slots: doom=2` / `slots: ice=2` | `slots` 字典计数 | 不在操作行使用撇号；由 `gen-script` 自动分配 `AM_*` 模仿者 |
| 白昼存冰唤醒 | 多与 `I` 混写 | `I*`（消珊瑚用 `CORAL*`） | `op: ice, stored: true` | 现种冰写 `I`（`stored: false`）；夜场禁用 `I*` 与 `CORAL*` |
| 火爆辣椒 | `A'` 或 `J` | `J` 或 `A'` | `op: jalapeno` | 两种写法在 `.pvzt` 中等价，推荐统一写 `J` |
| 收尾补炮 | `d` / `D` 或文字说明 | `E` / `EE` / `E[目标]` | `op: ending_cleanup` | `targets` 支持英文 slug 及 `ADIGGER_ZOMBIE` |
| 垫材与定时铲除 | `c` / `C` | `C` / `c` / `C:<卡名>` / `C T1~T2` / `X` | `op: fodder` / `op: shovel` | `!` 标示主动条件垫材（`passive: false`） |

### 展开写法与核心常量锁死

- **展开写法优先**：向 LLM 输入示例或生成 `.pvzt` / 计划 IR 时，优先使用展开形式（如 `PP | I-PP | PP | I-PP (6 | 12 | 6 | 12)`、`PPSSDD`），避免极度压缩写法（如 `PSD`、`(6,9)`），以降低波次与炮数计数幻觉。
- **核心 `cs` 常量锁死**：禁止用旧英文休闲先验覆盖仓库厘秒常量。玉米炮装填固定 `3475 cs`（非旧 Wiki 约数 `35–36 s`）；单帧结算顺序固定为「植物 → 僵尸 → 子弹」（`+1 cs` 植物生效等效当帧炮效）。
- **下标基准分离**：`AvZ2` 高层接口（`ACard`/`ARemovePlant`/`aCobManager`/`ANowWave()`）使用 **1 起**下标；底层接口（`GetPlantRejectType`/`Row()`/`Col()`/`AtWave()`/`AGetCardIndex()`）使用 **0 起**下标。
- **内部简写口径**：仓库下游文档偶用的 `AL`（Action Load，运算量）与 `RE`（Refresh Equivalent，刷新量）并非原 Wiki 缩写，对应原文「运算量」「基础/附加运算量」「刷新贡献」「刷新阈值」（见 [03-orbit-and-rhythm-theory.md](03-orbit-and-rhythm-theory.md) §3.1）。

### 高危工程锚点

以下三组概念在跨语言协作与代码生成中最易出错，须统一译法与定义：

- **垫材 = `Fodder`（禁译 `Pad`）**：垫材植物英文统一写作 `Fodder`（或 `Stalling plant`）。严禁直译为 `Pad`，以免与荷叶（`Lily Pad`）混淆。
- **炮尾坐标 = `Cob tail`（1-based left cell）**：玉米加农炮占水平两格，阵型码、`kCobs` 与 `AvZ2` 发炮接口一律以**左侧炮尾格**的 1 起 `(row, col)` 坐标作为锚点。
- **推演态与实测态血量块 = `Analytical / Runtime HP Chunk`**：推演态血量块由 `check-plan` 离线计算产出，兵种使用 `.pvzt`/IR 英文 slug；实测态血量块由真机战报（`battle_report.md`、`hp_chunks.md`）采集汇总，兵种使用中文名称。

## 场地与空间分区

### 无尽场地缩写

| 中文名称 | 场地代码 | 英文标准名 / 社区称呼 | 来源属性 | 网格与核心机制差异（核验自 `04` 册） |
| :--- | :--- | :--- | :--- | :--- |
| 泳池无尽 | `PE` | `Survival: Endless` (`SE`, `Pool Endless`) | `[英文原生]` / `[中→英借用]` | `6×9`（3/4 水路）；w20 刷新 `200 cs` 后出珊瑚三人组（用时 `50 cs`） |
| 白昼无尽 | `DE` | `Survival: Day (Endless)` (`Day Endless`) | `[中→英借用]` | `5×9`；无潜水/海豚，舞王仅中三路 |
| 黑夜无尽 | `NE` | `Survival: Night (Endless)` (`Night Endless`) | `[中→英借用]` | `5×9`；无天降阳光、无冰车；w20 墓碑 `<12` 时 5–9 列补墓碑 |
| 雾夜无尽 | `FE` | `Survival: Fog (Endless)` (`Fog Endless`) | `[中→英借用]` | `6×9`；无天降阳光、开局浓雾；w20 珊瑚机制同 `PE` |
| 天台无尽 | `RE` | `Survival: Roof (Endless)` (`Roof Endless`) | `[中→英借用]` | `5×9`；1–5 列斜坡（`mPosX < 440.0f`），无潜水/海豚/舞王/矿工；w20 空降三人组 |
| 月夜无尽 | `ME` | `Survival: Roof (Night Endless)` (`Moon Endless`) | `[中→英借用]` | `5×9`；无天降阳光，斜坡与空降特性同 `RE` |
| 蘑菇园 / 水族馆 / 智慧树 / 六行昼夜 | `MGE` / `AQE` / `WTE` / `D6E` / `N6E` | `Mushroom Garden / Aquarium / Tree of Wisdom Endless` | `[中文独有]` | 隐藏或自造无尽扩展场景（`.pvzt` 仅支持 `DE`/`NE`/`PE`/`FE`/`RE`/`ME`） |

### 行列坐标与防御分区

| 中文术语 | 英文标准渲染 / 社区词 | 来源属性 | 精确语义与坐标范围（1 起 `(row, col)`） |
| :--- | :--- | :--- | :--- |
| 边路 | `Outer lanes` (`O` in legacy EN) | `[英文原生]` | 六行 1/6 路；五行 1/5 路 |
| 岸路 / 旁路 | `Inner land lanes` / `Shore lanes` (`I` in legacy EN) | `[英文原生]` | 六行 2/5 路称岸路；五行 2/4 路称旁路 |
| 水路 / 中路 | `Pool lanes` (`P` in legacy EN) / `Center lane` | `[英文原生]` | 六行 3/4 路称水路；五行 3 路称中路 |
| 上半场 / 下半场 | `Upper half` / `Lower half` | `[中文独有]` | 六行 1–3 路为上、4–6 路为下；五行 1–2 为上、4–5 为下 |
| 前场 / 中场 / 后场 / 底线 | `Front (Col 7–9)` / `Mid (Col 4–6)` / `Back (Col 1–3)` / `Backline (Col 1–2)` | `[中文独有]` | 英文攻略通常直接报列号（如 `columns 1–2`） |
| 安全区 / 安全炮 | `Safe zone` / `Safe Cob` (`Pool Cobs`) | `[中文独有]` | 后院水路 1–6 列，最低压制可放宽至 `C2f` |
| 鬼位 / 拦截炮位 | `Imp-landing zone` / `Intercept Cob slot` | `[中文独有]` | 平地 2–3/3–4 列、屋顶 3–6 列；每次加速须配额外 `D`/`d` 拦小鬼 |
| 九列炮 / 超前置炮 / 前置炮 / 后置炮 | `Col-9 Cob` / `Ultra-front Cob` / `Front Cob` / `Back Cob` | `[中文独有]` | 对应 `04` 册十类炮位风险表（九列 8–9 列最高危，超前置 6–8 列，前置 5–6 列，后置 4–5 列） |
| 底线炮 / 海豚炮 / 屋顶前置 / 屋顶后置 | `Backline Cob` / `Dolphin Cob` / `Roof Front Cob` / `Roof Back Cob` | `[中文独有]` | 底线 1–2 列（防矿工/投篮）；海豚炮水路 6–8 列；屋顶前置 6–7 列、屋顶后置 2–3 列 |
| 存冰位 / 垫材位 / 核坑位 | `Ice storage slot` / `Fodder slot` / `Crater rotation slot` | `[中→英借用]` | 英文无炮攻略常提 `4-slot Doom rotation`（4 格弹坑轮转，200 s 闭合 180 s 弹坑） |

## 植物实体四向对照

枚举逐字核验自 `external/AsmVsZombies/inc/avz_types.h`；模仿者统一在原枚举前加 `AM_`（如 `AM_ICE_SHROOM`、`AM_DOOM_SHROOM`、`AM_PUFF_SHROOM`、`AM_PUMPKIN`），单次 `ASelectCards` 至多携带 1 张模仿者。`.pvzt` 垫材卡名完整集合为 `puff`、`sun_shroom`、`lily`、`pot`、`squash`、`tall_nut`（核验自 `compiler/ir.py` 的 `FODDER`）。

| 中文标准名 / 常见黑话 | 英文标准名（社区简称） | `AvZ2` 枚举（`APlantType`） | `.pvzt` 符号 / IR 卡名 | 无尽核心角色与关键参数 |
| :--- | :--- | :--- | :--- | :--- |
| 玉米加农炮 / 玉米炮 / 春哥 / 炮 | `Cob Cannon` (`Cob`, verb `to cob`) | `ACOB_CANNON` | `P`/`PP`/`S`/`SS`/`B`/`BB`/`D`/`DD`/`E`/`EE`/`CORAL:cob`（IR: `cob`） | 装填 `3475 cs`；陆飞 `373–376 cs`、水飞 `378 cs`、屋顶 `359–392 cs` |
| 寒冰菇 / 冰 / 白冰（模仿者） | `Ice-shroom` (`Ice`, `Freeze`) / `Imitater Ice-shroom` | `AICE_SHROOM` / `AM_ICE_SHROOM` | `I` / `I*` / `CORAL` / `CORAL*`（IR: `ice`；槽位 `slots: ice=2`） | CD `5000 cs`；首冻 `400–600 cs`、二冻 `300–400 cs`、总控 `2000 cs` |
| 毁灭菇 / 核武 / 核 / 复制核 | `Doom-shroom` (`Doom`) / `Imitater Doom-shroom` | `ADOOM_SHROOM` / `AM_DOOM_SHROOM` | `N`（IR: `doom`；槽位 `slots: doom=2`） | CD `5000 cs`；半径 `250 px`；弹坑 `180 s`；默认 `2` 运算量 |
| 樱桃炸弹 / 樱桃 / 樱 | `Cherry Bomb` (`Cherry`) | `ACHERRY_BOMB` | `A`（IR: `cherry`） | CD `5000 cs`；引爆 `100 cs`；半径 `115 px`；`1` 运算量 |
| 火爆辣椒 / 辣椒 / 椒 | `Jalapeno` | `AJALAPENO` | `J` / `A'`（IR: `jalapeno`） | CD `5000 cs`；引爆 `100 cs`；整行 `1800` 伤兼清冰道/梯子，会解冻僵尸 |
| 倭瓜 / 窝瓜 | `Squash` | `ASQUASH` | `W` / `C:squash` / `X:squash`（IR: `squash`） | CD `3000 cs`；触发至命中 `181 cs`（AvZ 常用 `182 cs`）；6 种垫材之一 |
| 小喷菇 / 小喷 / 垫材 | `Puff-shroom` (`Puff`, `Fodder`) | `APUFF_SHROOM` | `C` / `c` / `C:puff` / `X`（IR: `puff`） | 0 阳光、CD `750 cs`；默认廉价垫材 |
| 阳光菇 | `Sun-shroom` | `ASUN_SHROOM` | `C:sun_shroom` / `X:sun_shroom`（IR: `sun_shroom`） | 25 阳光、CD `750 cs`；常用辅助垫材 |
| 荷叶 / 睡莲 | `Lily Pad` | `ALILY_PAD` | `C:lily` / `X:lily`（IR: `lily`） | 25 阳光、CD `750 cs`；水路载体与垫材（严禁将垫材误译 `Pad`） |
| 花盆 | `Flower Pot` | `AFLOWER_POT` | `C:pot` / `X:pot`（IR: `pot`） | 25 阳光、CD `750 cs`；陆地与屋顶载体兼垫材 |
| 高坚果 / 高坚 | `Tall-nut` | `ATALL_NUT` | `C:tall_nut` / `X:tall_nut`（IR: `tall_nut`） | 125 阳光、CD `3000 cs`；水路 8 列拦海豚（忌 9 列，防栈位跳过） |
| 咖啡豆 / 豆 | `Coffee Bean` | `ACOFFEE_BEAN` | 隐式随 `I*`/`CORAL*`（槽位 `slots: coffee`） | CD `750 cs`；唤醒耗时 `199 cs`（白昼点冰 `298/299 cs`） |
| 忧郁菇 / 曾哥 / 曾 | `Gloom-shroom` (`Gloom`) | `AGLOOM_SHROOM` | `—`（由阵型码声明） | 3×3 穿透输出（对蹦极宽判定 3×5）；动画 `201 cs` |
| 冰西瓜投手 / 冰瓜 | `Winter Melon` (`Winter`) | `AWINTER_MELON` | `—`（由阵型码声明） | 溅射与 50% 减速；动画 `109 cs`；车抗换算基准 |
| 西瓜投手 / 西瓜 | `Melon-pult` (`Melon`) | `AMELON_PULT` | `—`（由阵型码声明） | 无减速溅射输出 |
| 胆小菇 | `Scaredy-shroom` | `ASCAREDY_SHROOM` | `—` | 25 阳光、CD `750 cs`；常见垫材（当前未纳入 `.pvzt` `FODDER`） |
| 南瓜头 / 南瓜 | `Pumpkin` (`pk`, verb `re-pumpkin`) | `APUMPKIN` | `—`（由阵型码声明） | 护套植物；搭梯后可免疫小鬼啃食 |
| 叶子保护伞 / 保护伞 / 伞 | `Umbrella Leaf` (`Umb`, `Umbrella`) | `AUMBRELLA_LEAF` | `—`（由阵型码声明） | 3×3 防蹦极偷取与投篮车篮球 |
| 大喷菇 / 大喷 | `Fume-shroom` (`Fume`) | `AFUME_SHROOM` | `—`（由阵型码声明） | 穿透输出（动画 `86 cs`）；岸路 5 列防 8 列冰道 |
| 双子向日葵 / 双子 | `Twin Sunflower` (`Tsun`) | `ATWIN_SUNFLOWER` | `—`（由阵型码声明） | 经济核心 |
| 香蒲 / 猫尾草 / 猫 | `Cattail` | `ACATTAIL` | `—`（由阵型码声明） | 水路全图追踪防气球；有前置炮时慎用防击落气球啃炮 |
| 地刺 / 地刺王（钢地刺） | `Spikeweed` / `Spikerock` | `ASPIKEWEED` / `ASPIKEROCK` | `—`（由阵型码声明） | 扎爆冰车或抗红眼砸击；底线防矿工 |
| 三叶草 | `Blover` | `ABLOVER` | `—` | CD `750 cs`；吹气球与吹雾 `4000 cs` |
| 大蒜 | `Garlic` | `AGARLIC` | `—`（由阵型码声明） | 搭梯分流与 `Gloomwalk` 分流核心 |
| 墓碑吞噬者 / 墓碑苔藓 | `Grave Buster` | `AGRAVE_BUSTER` | `—` | `NE` 清墓碑 |
| 机枪射手 / 火炬树桩 / 磁力菇 | `Gatling Pea` (`Gatling`) / `Torchwood` / `Magnet-shroom` | `AGATLING_PEA` / `ATORCHWOOD` / `AMAGNET_SHROOM` | `—`（由阵型码声明） | 火炬流输出；磁力菇会吸走已搭好的梯子 |

## 僵尸实体四向对照

枚举逐字核验自 `external/AsmVsZombies/inc/avz_types.h`，关键血量与动画帧核验自 `docs/knowledge/README.md` 与 `04` 册。

> [!NOTE]
> 离线推演态血量块（`check-plan`）与 `.pvzt` 计划统一使用英文 slug（共 10 项：`giga`、`garg`、`imp`、`zomboni`、`dancing`、`backup`、`dolphin`、`football`、`digger`、`pole`）；真机战报（`battle_report.md`、`hp_chunks.md`）统一使用中文显示名（核验自 `diagnostics/hp_chunk.py`）。排查问题时须按本表跨层对照。

| 中文标准名（战报显示名） | 英文标准名（社区简称） | `AvZ2` 枚举（`AZombieType`） | 推演 IR slug（`.pvzt`） | 核心机制与刷新/战术锚点 |
| :--- | :--- | :--- | :--- | :--- |
| 暴走伽刚特尔（红眼巨人） | `Giga-gargantuar` (`Giga`, `Giga-Garg`) | `AGIGA_GARGANTUAR` | `giga` | `6000` 血；刷新贡献 `60`（旗帜波权重 ×6）；砸击 `207/413 cs`、投鬼 `142/284 cs` |
| 伽刚特尔（白眼巨人） | `Gargantuar` (`Garg`) | `AGARGANTUAR` | `garg` | `3000` 血；刷新贡献 `45`；半血投鬼进度 `0.74`（`105/210 cs`） |
| 小鬼僵尸（小鬼） | `Imp` | `AIMP` | `imp` | 计入本波剩余血量；`295 cs` 前触发投掷会拖累 `401 cs` 刷新判定；`E[imp]` 有效 |
| 冰车僵尸（冰车） | `Zomboni` | `AZOMBONI` | `zomboni` | `1350` 血；免疫冰、减速与垫材；留冰道；速度 `0.25 → 0.10` |
| 舞王僵尸（舞王） | `Dancing Zombie` (`MJ`, `Dancing`) | `ADANCING_ZOMBIE` | `dancing` | 7 列召唤伴舞；`RE`/`ME` 无；`DE`/`NE`/`MGE` 仅中三路 |
| 伴舞僵尸（伴舞） | `Backup Dancer` (`Backup`, `Dancer`) | `ABACKUP_DANCER` | `backup` | 不计入波次刷新血量；防伴舞啃超前置炮最晚波长 `664 cs`；`E[backup]` 有效 |
| 海豚骑士僵尸（海豚） | `Dolphin Rider Zombie` (`Dolphin`) | `ADOLPHIN_RIDER_ZOMBIE` | `dolphin` | 仅 `PE`/`FE`；高速跃过水路植物，威胁海豚炮 |
| 橄榄球僵尸（橄榄球） | `Football Zombie` (`Football`, `Footballer`) | `AFOOTBALL_ZOMBIE` | `football` | 头盔 `1400` + 本体 `270`；刷新贡献 `33.4` |
| 挖掘僵尸（矿工） | `Digger Zombie` (`Digger`) | `ADIGGER_ZOMBIE` | `digger`（`E[...]` 亦收 `ADIGGER_ZOMBIE`） | 绕后至 1 列出土；`RE`/`ME` 无；关底收尾补炮常须过滤 |
| 撑杆僵尸（撑杆） | `Pole Vaulting Zombie` (`Pole Vaulter`) | `APOLE_VAULTING_ZOMBIE` | `pole` | 跳越首株植物；`359 cs` 为最早全伤撑杆激活时机 |
| 玩偶匣僵尸（小丑） | `Jack-in-the-Box Zombie` (`Jack`, `Early pop`, `Jaccident`) | `AJACK_IN_THE_BOX_ZOMBIE` | `—` | `500` 血；`1/20` 早爆（`4.4–7.54 s`）；开盒 `110 cs` 免疫冰冻与黄油，减速不停表 |
| 蹦极僵尸（蹦极） | `Bungee Zombie` (`Bungee`) | `ABUNGEE_ZOMBIE` | `—` | `450` 血；不计刷新血量；下落 `375–394 cs`、滞留 `300 cs`、抓取 `63 cs` |
| 扶梯僵尸（扶梯） | `Ladder Zombie` (`Ladder`) | `ALADDER_ZOMBIE` | `—` | 搭梯核心单位；被磁力菇或 3×3 爆炸清除梯子 |
| 潜水僵尸（潜水） | `Snorkel Zombie` (`Snorkel`) | `ASNORKEL_ZOMBIE` | `—` | 水中免疫平射；陆地速度 `0.66–0.68`、水中 `0.3f` |
| 气球僵尸（气球） | `Balloon Zombie` (`Balloon`) | `ABALLOON_ZOMBIE` | `—` | 空中单位；免疫冰冻（仅减速） |
| 投篮车僵尸（投篮） | `Catapult Zombie` (`Catapult`) | `ACATAPULT_ZOMBIE` | `—` | 远程砸底线最左侧植物，刷新计算血量 `850` |
| 跳跳僵尸（跳跳） | `Pogo Zombie` (`Pogo`) | `APOGO_ZOMBIE` | `—` | 连续跳跃；免疫冰冻（仅减速） |
| 铁桶 / 铁门 / 读报 / 路障 / 普僵 / 旗帜 / 鸭子救生圈 | `Buckethead` / `Screen Door` / `Newspaper` / `Conehead` / `Zombie` / `Flag` / `Ducky Tube` | `ABUCKETHEAD_ZOMBIE` / `ASCREEN_DOOR_ZOMBIE` / `ANEWSPAPER_ZOMBIE` / `ACONEHEAD_ZOMBIE` / `AZOMBIE` / `AFLAG_ZOMBIE` / `ADUCKY_TUBE_ZOMBIE` | `—` | 铁门与报纸防具在刷新血量中按 `0.2` 倍折算；鸭子对应 w20 珊瑚三人组 |

其中 `giga`、`garg`、`zomboni`、`dancing`、`dolphin`、`football`、`digger`、`pole` 八项可出现在 `.pvzt` 头部或波头的 `zombies` 过滤列表；`imp` 与 `backup` 由母体自动推导，亦可直接出现在推演态血量块与 `E[...]` 目标过滤中。

## 轨道理论与节奏家族

### 核心机制与战术原语

| 中文术语 | 推荐英文技术锚点（社区用语） | 来源属性 | 精确定义与数值约束（核验自 `03`/`04` 册） |
| :--- | :--- | :--- | :--- |
| 轨道理论 / 节奏体系 | `Orbit Theory` / `Track Theory` | `[中文独有]` | 离散事件时间轴模型；区分操作轴 `OT` 与效果轴 `ET`（`t_ET = t_OT + delay`） |
| 刷新 / 激活 / 刷新真空 | `WaveRefresh` / `WaveActivation` / `RefreshCountdown (200 cs)` | `[英文原生]` + `[中文独有]` | `>= 401 cs` 且剩余血量 `<= 50%–65%` 触发不可逆 `200 cs` 倒计时；最短波长 `601 cs`；超时强制刷新 `[2500, 3099] cs` |
| 刷新激活窗口 (`L-200`) | `ActivationWindow (t_act <= L - 200)` | `[中文独有]` | 目标波长 `L` 下，激活生效时刻不得晚于 `L - 200` |
| 运算量（基础 / 附加） | `ActionLoad` (`BaseLoad` / `ExtraLoad`) | `[中文独有]` | 常规每波需 `BaseLoad >= 2` 稳定激活；`1 N ≈ 2 P ≈ P + A`；`D`/`S`/热过渡属 `ExtraLoad` |
| 刷新贡献 | `RefreshContribution` | `[中文独有]` | 出怪权重乘刷新计算血量（红眼 `60`、白眼 `45`、铁桶 `41.1`、橄榄 `33.4`、冰车 `27`） |
| 波长 / 节奏 | `Wavelength` / `Tempo` (`Rhythm`) | `[中→英借用]` | 相邻两波刷新间隔与循环周期（白天炮周期 `30–36 s`，夜晚卡周期 `48–54 s`） |
| 冰波（减速波）与加速波（灰波） | `IceWave (SlowWave)` vs. `FastWave (AshWave)` | `[中→英借用]` | 2025 公理：用冰 `>600 cs` 后激活为冰波（变奏冰，波长 `>=1150 cs`）；`<=600 cs` 内激活或无冰为加速波（代奏冰，波长 `<=950 cs`） |
| 预判与反应 | `Pre-timed (Pre-emptive)` vs. `Reactive` | `[中文独有]` | 本波刷新前提前落指令（靠时序/内存）或刷新后反应操作 |
| 空炸拦截 (`PD`/`PSD`) | `AirIntercept` (`Air bomb`) | `[中→英借用]` | 原速激活后 `+107` 至 `+128 cs` 补炮空中截杀巨人扔出的小鬼 |
| 尾炸 (`d`) | `TrailingBlast` (`Late-land Cob`) | `[中文独有]` | 压在小鬼即将落地时炸杀并兼收后场矿工 |
| 热过渡与冷过渡 | `HotTransition (IPP-)` vs. `ColdTransition (I-)` | `[中文独有]` | 冰波内寒冰菇叠加清冰车/矿工的分离炮（须控不刷）或纯冰拖延 |
| 代奏（核代 / 冰代） | `Substitution` (`DoomSub` / `IceSub`) | `[中文独有]` | 用毁灭菇、寒冰菇或灰烬填补炮数与压制缺口 |
| 冰代奏分级 (`ICE1`–`ICE4`) | `ICE1` / `ICE2` / `ICE3 (AIce3)` / `ICE4` | `[中文独有]` | `ICE1` 冻撑杆；`ICE2` 冻投掷中巨人；`ICE3` 炮后精确 `+106 cs`（减速 `+211 cs`）`1 cs` 窗口取消投鬼；`ICE4` 垫后 `+134 cs` 取消锤击 |
| 冰消珊瑚 / 冰杀小偷 | `IceCancelAmbush` / `IceKillBungee` | `[中文独有]` | 利用 `mIceTrapCounter` 阻止 w20 珊瑚冒头；冻蹦极拉长输出窗至约 `7 s` 配合忧郁菇击杀 |
| 存冰 / 点冰 | `StoredIce (Pre-placed Ice)` / `TriggerIce` | `[中→英借用]` | 白昼提前种休眠寒冰菇（`aIceFiller`），按时机用咖啡豆唤醒 |
| 垫材拖延 / 铲南瓜骗砸 | `FodderStalling (Delay/Stall)` / `PumpkinRemovalTrick` | `[英文原生]` | 轮换廉价快充植物定住巨人（减速双垫、原速四垫）；红眼砸前铲南瓜保内层植物 |
| 搭梯 / 无梯 | `Laddering (Laddered)` / `Ladderless (Non-laddering)` | `[英文原生]` | 引导扶梯僵尸给南瓜搭梯防小鬼啃食 |
| 车抗 | `ZomboniDPSThreshold` (`SplashEquivalents`) | `[中文独有]` | 以「1 冰瓜溅射 = 1 单位」量化的无炮或弱炮杀冰车及格线（见 `04` 册《车抗》表） |
| 运阵 / 守阵 / 冲关 / 挂机 | `Piloting` / `Holding` / `FlagPushing` / `AFK / Auto-run` | `[中文独有]` / `[英文原生]` | 操作循环、稳定防破阵、刷高旗数与自动化挂机 |

### 节奏家族对照

> [!IMPORTANT]
> 参数防混淆：`P`/`S`/`D`/`A`/`N` 系参数 = `2 × 冰波数 + 1 × 加速波数`（并非炮数）；无炮历史 `C` 系参数 = `50 s` 内过怪波数；白昼连续冰波 `I` 系参数 = 最接近 `3475 cs` 的循环节数 `× 2`。

| 2025 规范族名 | 2021 旧称 / 英文借用名 | 周期域 | 典型展开示例 | 英文社区常见对应 |
| :--- | :--- | :--- | :--- | :--- |
| `P` 系（`P3`–`P6`） | `P3`–`P6` | 白天 36 s（无冰波） | `P6: PP \| PP \| PP \| PP \| PP \| PP (6 \| 6 \| 6 \| 6 \| 6 \| 6)` | 直接借用 `P4`/`P5`/`P6` |
| `C` 系（精准 `C2`/`C3`） | `C2` / `C3` / `C4IO` | 50 s（无炮卡片循环） | `C3: IN \| N \| AJw (18 \| 16 \| 16)` | 英文 Wiki 亦称 `Card 3` (`C3IO`)、`Card 4` (`C4IO`) |
| `S` 系（`S3`–`S6`） | `S3`–`S6` | 白天 36 s 单冰 | `S6: I-PP \| PP \| PP \| PP \| PP (12 \| 6 \| 6 \| 6 \| 6)` | 直接借用 `S6` |
| `D` 系（`D4`–`D6`） | `ch4` / `ch5` / `ch6` | 白天 36 s 双冰 | `D6 (ch6): I-PP \| PP \| I-PP \| PP (12 \| 6 \| 12 \| 6)` | 英文社区仍普遍沿用旧称 `ch4`/`ch5u`/`ch6` |
| `I` 系（`I4`–`I6`） | `c6i` / 连续冰波 | 白天连续冰波 | `I6: I-PP \| I-PP \| I-PP (13 \| 13 \| 13)` | 英文圈极少区分，多写 `ice wave` |
| `A` 系（`A3`/`A4`/`A6`/`A7`） | `c3n` / `c4n` / `s3n` | 夜晚 50 s 单冰 | `A4: I-N \| N \| PP (22 \| 14 \| 14)` | 2025 新增，英文圈尚无通行名 |
| `N` 系（`N5`–`N8`） | `Cxu`（如 `C6u`） | 夜晚 50 s 双冰 | `C6u: PP \| I-PP \| I-PP \| N (9 \| 18 \| 18 \| 9)` | 英文社区普遍沿用旧称 `C6u` |

## 经典阵型与流派名称

| 中文阵型 / 流派名 | 英文社区通行名 | 来源属性 | 说明 |
| :--- | :--- | :--- | :--- |
| N 炮阵（四/八/十/十二/十六/二十四炮） | `N-Cob` (`4-Cob`, `8-Cob`, `10-Cob`, `12-Cob`, `16-Cob`, `24-Cob`) | `[英文原生]` | 英文按炮数统一命名 |
| 传统四炮 / 经典八炮 / 经典十炮 | `Traditional 4-Cob` / `Classic 8-Cob` / `Classic 10-Cob` | `[中→英借用]` | 经典基准阵的英文直译 |
| 纯炮（如纯十二炮、纯二十四炮） | `Pure Cob` (`Pure 12 Cob`, `Pure 24 Cob`) | `[中→英借用]` | 剥离常规 `IO` 输出的全炮阵 |
| 无炮 | `Cobless` (`Non-cobbed`) | `[英文原生]` | 0 炮阵型 |
| 机械钟无炮 / 神之无炮 | `Mechanical Clock Cobless` / `God's Cobless`（直译） | `[中→英借用]` / `[中文独有]` | 前者已在英文视频通行，后者暂无固定英译 |
| 曾哥通道 / 大蒜忧郁阵 | `Gloomwalk` / `Gloomwall` | `[英文原生]` | 英文社区原生大蒜与忧郁菇流派名 |
| 无南瓜 / 无向日葵 / 无冰 / 无曾 / 挂机阵 | `Pumpkinless` / `Sunflowerless` / `Ice-shroomless` / `Gloomless` / `AFK Setup` | `[英文原生]` | 英文习惯用 `-less` 后缀标注限制条件 |

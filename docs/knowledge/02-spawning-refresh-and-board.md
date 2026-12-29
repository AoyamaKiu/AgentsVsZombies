# 生存无尽出怪、刷新与场地机制手册

本文面向算法与编译器设计，梳理植物大战僵尸（PvZ）生存无尽模式的场地几何、出怪规则、刷新机制、栈位理论、关键时序锚点与核心内存状态。文中每项常量、公式与偏移均标注原文溯源，便于机器解析与人工复核。

> [!NOTE]
> 溯源基准包含两部分：原始 Wiki 文本（多基于 `1.0.0.1051` 社区实测）取自 PVZ 中文 Wiki；反编译 C++ 源码（对应 `0.9.9.1029`）位于 `external/PlantsVsZombies-decompilation/`。二者存在差异处均已在对应章节及文末「差异核对总表」中并列标注。

## 1 基础约定与术语

- **时间单位**：核心逻辑帧单位为 `cs`（厘秒，即 `0.01 秒`），`1 秒 = 100 cs`（《刷新导论》）。
- **波次编号**：玩家口径为 `w1` 至 `w20`（1-based）；源码 `mZombiesInWave` 与 `theWaveIndex` 为 `0` 至 `19`（0-based）。`mCurrentWave` 在 `w1` 刷出前为 `0`，每执行一次 `SpawnZombieWave()` 后自增 `1`（刷出 `w1`..`w20` 后取值为 `1..20`），故判定当前刚刷出波次时索引为 `mCurrentWave - 1`（`external/PlantsVsZombies-decompilation/Lawn/Board.cpp:L5079`）。
- **行列编号**：玩家口径为 `1` 至 `6` 路、`1` 至 `9` 列；源码 `mRow`、`mPlantCol` 与 `theGridX`/`theGridY` 为 `0` 至 `5` 行、`0` 至 `8` 列（`external/PlantsVsZombies-decompilation/Lawn/Board.h:L18-L19`）。
- **无尽轮数**：生存模式已完成轮数对应 `mChallenge->mSurvivalStage`（每轮 `20` 波、`2` 个旗帜），源码中已完成旗帜数由 `GetSurvivalFlagsCompleted()` 计算（`external/PlantsVsZombies-decompilation/Lawn/Board.cpp:L5136-L5145`；`L9757-L9766`）。

---

## 2 六大无尽场地几何与环境规则

### 2.1 场地矩阵与行类型

| 简称 | 中文场地名 | 背景枚举 | 网格尺寸（列×行） | 行类型 `mPlantRow[0..5]` | 夜间 | 泳池 | 迷雾 | 墓碑 | 屋顶 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `DE` | 白昼前院无尽 | `BACKGROUND_1_DAY` | `9×5` | `[N, N, N, N, N, D]` | 否 | 否 | 否 | 否 | 否 |
| `NE` | 黑夜前院无尽 | `BACKGROUND_2_NIGHT` | `9×5` | `[N, N, N, N, N, D]` | 是 | 否 | 否 | 是 | 否 |
| `PE` | 白昼泳池无尽 | `BACKGROUND_3_POOL` | `9×6` | `[N, N, P, P, N, N]` | 否 | 是 | 否 | 否 | 否 |
| `FE` | 黑夜浓雾无尽 | `BACKGROUND_4_FOG` | `9×6` | `[N, N, P, P, N, N]` | 是 | 是 | 是 | 否 | 否 |
| `RE` | 白昼屋顶无尽 | `BACKGROUND_5_ROOF` | `9×5` | `[N, N, N, N, N, D]` | 否 | 否 | 否 | 否 | 是 |
| `ME` | 黑夜屋顶无尽 | `BACKGROUND_6_BOSS` | `9×5` | `[N, N, N, N, N, D]` | 是 | 否 | 否 | 否 | 是 |

注：`N = PLANTROW_NORMAL`，`P = PLANTROW_POOL`，`D = PLANTROW_DIRT`。溯源见 `external/PlantsVsZombies-decompilation/Lawn/Board.cpp:L1014-L1070`、`L8854-L8918`。

> [!IMPORTANT]
> 原版源码中 `BACKGROUND_6_BOSS` 仅绑定于冒险 `5-10` 僵王关（`GAMEMODE_CHALLENGE_FINAL_BOSS`），并无原生黑夜屋顶无尽模式（`external/PlantsVsZombies-decompilation/Lawn/Board.cpp:L992-L994`）。社区所称 `ME` 属于修改/扩展玩法，其几何与环境标志直接继承 `BACKGROUND_6_BOSS` 的属性函数。

### 2.2 像素与网格坐标换算

基础屏幕与草坪常量定义如下（`external/PlantsVsZombies-decompilation/GameConstants.h:L10-L19`）：

- `BOARD_WIDTH = 800`，`BOARD_HEIGHT = 600`
- `LAWN_XMIN = 40`，`LAWN_YMIN = 80`
- `HIGH_GROUND_HEIGHT = 30`（正式版已废弃高地行，但 `GridToPixelY` 仍保留减法分支）
- 格宽固定 `80 px`；泳池与屋顶行高 `85 px`，前院（`DE`/`NE`）行高 `100 px`（`external/PlantsVsZombies-decompilation/Lawn/Board.cpp:L9029-L9151`）。

#### 2.2.1 横坐标换算

- **像素转列** `PixelToGridX(x, y)`（`Board.cpp:L9013-L9030`）：
  - 若 `x < 40`，返回 `-1`；否则返回 `clamp((x - 40) / 80, 0, 8)`（整数向下取整）。
  - 边界兜底版 `PixelToGridXKeepOnBoard` 取 `max(PixelToGridX(x, y), 0)`（`Board.cpp:L9032-L9036`）。
- **列转像素** `GridToPixelX(col, row)`（`Board.cpp:L9081-L9096`）：
  - `pixel_x = col * 80 + 40`（`0` 列起点为 `40 px`，`8` 列起点为 `680 px`，右侧底线为 `760 px`）。

#### 2.2.2 纵坐标换算

- **像素转行** `PixelToGridY(x, y)`（`Board.cpp:L9039-L9071`）：
  - 先计算 `aGridX = PixelToGridX(x, y)`；若 `aGridX == -1` 或 `y < 80`，返回 `-1`。
  - **屋顶**（`StageHasRoof()`）：若 `aGridX < 5`，先修正 `y -= (4 - aGridX) * 20`；再返回 `clamp((y - 80) / 85, 0, 4)`。
  - **泳池**（`StageHasPool()`）：返回 `clamp((y - 80) / 85, 0, 5)`。
  - **前院**：返回 `clamp((y - 80) / 100, 0, 4)`。
- **格转像素** `GridToPixelY(col, row)`（`Board.cpp:L9116-L9156`）：
  - **屋顶**：`slope_offset = (col < 5) ? (5 - col) * 20 : 0`；`pixel_y = row * 85 + slope_offset + 80 - 10 = row * 85 + slope_offset + 70`。
  - **泳池**：`pixel_y = row * 85 + 80`。
  - **前院**：`pixel_y = row * 100 + 80`。
  - 若 `mGridSquareType[col][row] == GRIDSQUARE_HIGH_GROUND`，再减 `30`。
- **连续坐标转行基准纵坐标** `GetPosYBasedOnRow(pos_x, row)`（`Board.cpp:L9099-L9113`）：
  - **屋顶**：若 `pos_x < 440.0f`，`slope_offset = (440.0f - pos_x) * 0.25f`，否则 `0.0f`；返回 `GridToPixelY(8, row) + slope_offset`。
  - **非屋顶**：返回 `GridToPixelY(0, row)`。

> [!WARNING]
> 注意 `PixelToGridY` 与 `GridToPixelY` 在屋顶的坡度偏移系数相差 `20 px`：`PixelToGridY` 使用 `(4 - col) * 20`，`GridToPixelY` 使用 `(5 - col) * 20` 并额外减 `10`（`Board.cpp:L9057-L9060`；`L9132-L9140`）。算法建模须按目标实体实际调用函数选择公式。

### 2.3 屋顶斜坡与抛投弹道

屋顶左侧 `1` 至 `5` 列（`col = 0..4`，`pos_x < 440.0f`）呈向右上升的斜坡，斜率为每格抬升 `20 px`、每像素 `0.25f`（`Board.cpp:L9103-L9107`）。

- **普通抛投（西瓜/冰瓜/卷心菜/玉米）**：
  - 运动类型 `MOTION_LOBBED`（`external/PlantsVsZombies-decompilation/Lawn/Plant.cpp:L4764-L4768`）：
    - `mVelX = max(aRangeX, 40.0f) / 120.0f`
    - `mVelY = 0.0f`
    - `mVelZ = aRangeY / 120.0f - 7.0f`
    - `mAccZ = 0.115f`
  - 飞行期间每帧按坡度变化量修正：`aSlopeHeightChange = GetPosYBasedOnRow(mPosX, aOldRow) - aOldY`，并同步更新 `mPosY += aSlopeHeightChange`、`mPosZ -= aSlopeHeightChange` 与 `mShadowY += aSlopeHeightChange`（`external/PlantsVsZombies-decompilation/Lawn/Projectile.cpp:L732-L760`）。
  - 最小碰撞高度 `aMinCollisionZ`（`Projectile.cpp:L531-L558`）：西瓜/冰瓜 `-35.0f`、卷心菜/玉米粒 `-30.0f`、黄油 `-32.0f`、篮球 `60.0f`；若位于水路（`PLANTROW_POOL`），统一 `+40.0f`。
- **玉米加农炮弹（`PROJECTILE_COBBIG`）**：
  - 发射前置状态：点击后 `mCobCannonCursorDelayCounter = 30`，发射后 `mShootingCounter = 206`、`mTargetX = theTargetX - 47.0f`（`Plant.cpp:L4242`；`L4509-L4514`）。
  - 高空重定位：当 `mPosZ < -700.0f` 时，强制重置 `mVelZ = 8.0f`、`mRow = mCobTargetRow`、`mPosX = mCobTargetX`、`mPosY = GridToPixelY(PixelToGridXKeepOnBoard(mCobTargetX, 0), mCobTargetRow)`、`mShadowY = mPosY + 67.0f`、`mRotation = -PI / 2`（`Projectile.cpp:L499-L508`）。
  - 碰撞与爆炸：下降阶段 `mPosZ > -40.0f` 判定触地，调用 `KillAllZombiesInRadius(mRow, mPosX + 80, mPosY + 40, 115, 1, true, mDamageRangeFlags)`（`Projectile.cpp:L575-L579`、`L611-L614`）。
  - 「紫金之巅」缺陷：反编译原版中炮弹也会执行 `aSlopeHeightChange` 修正（仅在 `DO_FIX_BUGS` 编译宏下归零），导致屋顶左半坡落点与理论高度存在耦合偏差（`Projectile.cpp:L743-L748`）。

### 2.4 自然阳光、墓碑与迷雾规则

#### 2.4.1 自然阳光（`UpdateSunSpawning`）

- 夜间场地（`NE`/`FE`/`ME`）不掉落自然阳光（`Board.cpp:L5313`）。
- 初始倒计时：`RandRangeInt(425, 700)`（`Board.cpp:L1419`）。
- 后续间隔公式（`GameConstants.h:L44-L46`；`Board.cpp:L5340-L5341`）：
  $$\text{mSunCountDown} = \min(950,\ 425 + \text{mNumSunsFallen} \times 10) + \text{Rand}(275)$$
- 落点横坐标范围：`[100, 649]`，初始纵坐标 `60`（`Board.cpp:L5343`）。

#### 2.4.2 黑夜墓碑（`NE`）

- **开局排布**：仅 `BACKGROUND_2_NIGHT` 在 `StageHasGraveStones()` 为真时生成；非冒险模式（含 `NE`）按列固定数量 `[1, 1, 2, 2, 3]`，分布于源码列 `4..8`（即 `5..9` 列），共 `9` 座（`Board.cpp:L1119-L1126`；《墓碑》）。
- **每轮追加**：`mCurrentWave == mNumWaves - 1`（即 `w20` 刷新时），若 `GetGraveStonesCount() < 12`，调用 `GraveDangerSpawnRandomGrave()` 在 `4..8` 列（`5..9` 列）生成 `1` 座新墓碑（`external/PlantsVsZombies-decompilation/Lawn/Challenge.cpp:L3017-L3025`）。
- **选格权重差异**：Wiki 称「有空余草地则随机挑空地，否则毁植物」（《墓碑》）；反编译源码实为加权随机，有植物格权重为 `1`，空地格权重为 `100000`（`Challenge.cpp:L2968-L2971`），仍存在极小概率直接顶掉已有植物。
- **合法位置限制**：`CanAddGraveStoneAt` 拒绝水池、裸地以及已有墓碑、弹坑或梯子的格子（`Board.cpp:L419-L437`）。墓碑生成时会销毁本格所有植物（`Challenge.cpp:L2941-L2948`）。
- **黑夜禁冰车原因**：`StageHasGraveStones()` 为真时禁止选出冰车，避免冰道覆盖墓碑后无法种植墓碑吞噬者（`Challenge.cpp:L2523`；《墓碑》）。

#### 2.4.3 浓雾机制（`FE`）

- **覆盖范围**：生存模式 `LeftFogColumn()` 返回 `5`（源码 `0`-based 第 `5` 列，即玩家第 `6` 列起向右覆盖，最左列浓度上限 `200` 较淡，其余为 `255`），对应 Wiki 标注 `4.5` 列（`Board.cpp:L8921-L8929`、`L7498-L7505`；《迷雾》）。
- **最大偏移量**：`aMaxFogOffset = 1065.0f - LeftFogColumn() * 80.0f`；在 `FE` 下为 `665.0f`（`Board.cpp:L5782`）。
- **开场与重选卡**：开局 `mFogBlownCountDown = 200`，重选卡进入新一轮设为 `FOG_BLOW_RETURN_TIME = 2000`（`Board.cpp:L1298`、`L1573`；`GameConstants.h:L43`）。
- **三叶草吹雾**：触发时设置 `mBoard->mFogBlownCountDown = 4000`（`Plant.cpp:L4320`）。`4000 -> 2000` 期间雾向右退开且每帧减淡 `40`；`1999 -> 0` 期间雾按 `CURVE_EASE_OUT` 回卷且每帧回浓 `1`（正常为 `3`）（`Board.cpp:L5780-L5795`、`L7488-L7505`、`L7432-L7441`）。
  - **差异说明**：Wiki 称「三叶草吹散迷雾 `2400 cs`」（《迷雾》），反编译源码总倒计时为 `4000 cs`（其中完全吹散阶段占 `2000 cs`，回卷期前段仍有部分无雾视野）。
- **照明植物开雾**：`UpdateFog()` 每帧调用 `ClearFogAroundPlant`（`Board.cpp:L7514-L7521`）：
  - **路灯花**（`theSize = 4`）：清除 `|Δx| <= 3` 且 `|Δy| <= 2` 且 `|Δx| + |Δy| != 5` 的雾格（`Board.cpp:L7460-L7470`）。
  - **火炬树桩**（`theSize = 1`）：清除曼哈顿距离 `|Δx| + |Δy| <= 1` 的雾格（`Board.cpp:L7471-L7474`）。
  - 淡出速度：常规 `6/cs`，吹雾期间（`>= 2000`）为 `40/cs`，回卷期间（`1..1999`）为 `2/cs`（`Board.cpp:L7432-L7441`）。

---

## 3 生存无尽出怪规则

### 3.1 出生点横坐标

`ZombieInitialize` 先写入通用出生点，若属于旗帜波则统一 `+40.0f`；随后部分僵尸的 `switch` 分支会**覆盖** `mPosX`，因此不受旗帜波右移影响（`external/PlantsVsZombies-decompilation/Lawn/Zombie.cpp:L91`、`L162-L165`；《出怪机制》）。

| 僵尸类型 | 普通波 `mPosX` | 旗帜波 `mPosX` | 反编译源码公式与位置 |
| :--- | :--- | :--- | :--- |
| 旗帜僵尸 | — | `800` | `WIDE_BOARD_WIDTH`（`Zombie.cpp:L523`） |
| 冰车僵尸 | `800~809` | `800~809` | `WIDE_BOARD_WIDTH + Rand(10)`（`Zombie.cpp:L391`） |
| 投篮僵尸 | `825~834` | `825~834` | `WIDE_BOARD_WIDTH + 25 + Rand(10)`（`Zombie.cpp:L401`） |
| 白眼/红眼巨人 | `845~854` | `845~854` | `WIDE_BOARD_WIDTH + 45 + Rand(10)`（`Zombie.cpp:L350`） |
| 撑杆僵尸 | `870~879` | `870~879` | `WIDE_BOARD_WIDTH + 70 + Rand(10)`（`Zombie.cpp:L312`） |
| 雪橇小队 | `880`（队首） | `880`（队首） | `WIDE_BOARD_WIDTH + 80`；队员 `+ (pos+1)*50`（`Zombie.cpp:L465`、`L484`） |
| 其他僵尸 | `780~819` | `820~859` | `780 + Rand(40)`，旗帜波 `+40.0f`（`Zombie.cpp:L91`、`L162-L165`） |

注：Wiki 标注雪橇出生点为 `880~1030`（《出怪机制》），正好覆盖队首 `880` 及 `3` 名队员（`880 + 50/100/150 = 930/980/1030`）。

### 3.2 出怪类型决定算法

选卡时生成的准许标志存放在 `Board.mZombieAllowed[100]`（偏移 `+0x54D4`，实际有效索引 `0..32`）（`Board.h:L142`；《出怪机制》）。

#### 3.2.1 随机种子

`GetLevelRandSeed()` 采用 `MT19937`（`Board.cpp:L798-L809`；《出怪机制》）：

```text
seed = mApp->mPlayerInfo->mId       // [[[6a9ec0]+82c]+20] 用户 ID
     + mBoardRandSeed               // [[[6a9ec0]+768]+561c] 出怪种子
     + mChallenge->mSurvivalStage * 101  // [[[[6a9ec0]+768]+160]+6c] * 101
     + mApp->mGameMode              // [[6a9ec0]+7f8] 游戏模式
```

#### 3.2.2 第 0 轮与后续轮筛选规则

- **第 `0` 轮（`mSurvivalStage == 0`）**：生存无尽固定准许普僵、路障、铁桶（`Challenge.cpp:L2559-L2563`）。
- **第 `1` 轮及以后（`InitZombieWavesSurvival`，`Challenge.cpp:L2503-L2534`）**：
  1. 必选 `ZOMBIE_NORMAL`。
  2. 以 `1/5` 概率选 `ZOMBIE_NEWSPAPER`，否则选 `ZOMBIE_TRAFFIC_CONE`（未选中者在下一步仍可能被抽中）。
  3. 剩余名额 `aCapacity = min(mSurvivalStage + 1, 9)`。
  4. 循环抽取 `aRandZombie = aLevelRNG.Next(NUM_ZOMBIE_TYPES)`（`0..32`），若命中以下任一条件则跳过重抽：
     - 已被选中（`mZombieAllowed[aRandZombie]`）。
     - 非泳池场地抽到潜水或海豚（`IsZombieTypePoolOnly && !StageHasPool()`）。
     - 屋顶场地抽到矿工或舞王（`StageHasRoof()`）。
     - 黑夜墓碑场地抽到冰车（`StageHasGraveStones()`）。
     - `GetSurvivalFlagsCompleted() < 10` 时抽到红眼（即前 `5` 轮不出红眼）。
     - 仅衍生怪（`IsZombieTypeSpawnedOnly`：伴舞、雪橇、小鬼）、植物僵尸（`IsZombotany`）、鸭子（`ZOMBIE_DUCKY_TUBE`）、雪人（`ZOMBIE_YETI`）。
  5. 选中后 `aCapacity--`，直至 `aCapacity == 0`。

> [!WARNING]
> **Wiki 与反编译源码（`0.9.9.1029`）重大差异**：
> 1. **「轮数」定义**：Wiki 写 `轮数 = 选卡时已完成 flag 数 / 2 - 1`（《出怪机制》），但源码实为 `mSurvivalStage = 选卡时已完成 flag 数 / 2`（如 `2f` 完成后 `mSurvivalStage = 1`，`aCapacity = 2`，总种数最多 `4` 种，与 Wiki 自带概率表一致）。
> 2. **随机上限**：Wiki 写 `0~33`（《出怪机制》），源码为 `Next(NUM_ZOMBIE_TYPES)`（`NUM_ZOMBIE_TYPES = 33`，范围 `0..32`）（`Challenge.cpp:L2519`）。
> 3. **冰车/白眼轮数限制**：Wiki 称 `轮数 < 2` 禁止冰车/白眼（《出怪机制》），反编译 `0.9.9.1029` 中无此判断，仅限制红眼（`< 10f`）（`Challenge.cpp:L2525`）。
> 4. **占位怪与 9/10/11 怪**：Wiki 称步骤 6 将摇旗、僵博强制设为 `false` 从而出现 `9/10/11` 怪（《出怪机制》；《刷新导论》），且反编译 `0.9.9.1029` 的 `IsZombieTypeSpawnedOnly()`（`Board.cpp:L9925-L9928`）**并未包含** `ZOMBIE_FLAG` 与 `ZOMBIE_BOSS`，因此 `0.9.9.1029` 中摇旗与僵博确实可消耗 `aCapacity` 成为占位怪（而 `1.0.0.1051` 是否同理需以目标版本内存为准）。

#### 3.2.3 理论出怪概率公式

设步骤 4 可选怪总数（不含普僵及步骤 2 已选怪）为 `a`，剩余抽取数 `b = min(mSurvivalStage + 1, 9)`。在 `mSurvivalStage >= 5` 时，六大场地 `a` 值为：`DE=18`、`NE=17`、`PE=20`、`FE=20`、`RE=16`、`ME=16`；`mSurvivalStage >= 8` 时 `b = 9`（《出怪机制》；《刷新导论》）：

- 路障入选概率：`0.8 + 0.2 * b / a`
- 读报入选概率：`0.2 + 0.8 * b / a`
- 其他单个僵尸入选概率：`b / a`
- 最终有效种数（含普僵，计入 `2` 个占位怪时）：
  - `b` 种（两占位全中）：`b * (b - 1) / (a * (a - 1))`
  - `b + 1` 种（中一占位）：`2 * b * (a - b) / (a * (a - 1))`
  - `b + 2` 种（未中占位）：`(a - b) * (a - b - 1) / (a * (a - 1))`

例：`DE` 在 `mSurvivalStage >= 8` 时，红眼关占比 `9/18 = 50%`，红白关占比 `(9/18) * (8/17) = 23.53%`，单红关占比 `26.47%`（《刷新导论》）。

### 3.3 僵尸定义表与动态权重

基础表 `gZombieDefs[33]` 位于 `external/PlantsVsZombies-decompilation/Lawn/Zombie.cpp:L20-L54`（对应内存基址 `0x69DA80`，每项步长 `0x1C`）（《内存基址》）。以下列出无尽模式相关条目：

| ID | 枚举/名称 | 级别 `mZombieValue` | 基础权重 `mPickWeight` | 最早波次 `mFirstAllowedWave` | 无尽动态调整（`Board.cpp:L2467-L2524`） |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `0` | 普僵 `NORMAL` | `1` | `4000` | `1` | `10f~50f` 线性衰减至 `400` |
| `1` | 旗帜 `FLAG` | `1` | `0` | `1` | 每个旗帜波固定 `1` 只 |
| `2` | 路障 `TRAFFIC_CONE` | `2` | `4000` | `1` | `10f~50f` 线性衰减至 `1000` |
| `3` | 撑杆 `POLEVAULTER` | `2` | `2000` | `5` | — |
| `4` | 铁桶 `PAIL` | `4` | `3000` | `1` | — |
| `5` | 读报 `NEWSPAPER` | `2` | `1000` | `1` | — |
| `6` | 铁门 `DOOR` | `4` | `3500` | `5` | — |
| `7` | 橄榄 `FOOTBALL` | `7` | `2000` | `5` | — |
| `8` | 舞王 `DANCER` | `5` | `1000` | `5` | 非泳池需上下行均为可出怪行 |
| `9` | 伴舞 `BACKUP_DANCER` | `1` | `0` | `1` | 仅由舞王召唤 |
| `10` | 鸭子 `DUCKY_TUBE` | `1` | `0` | `5` | 由水路普/路/桶转换 |
| `11` | 潜水 `SNORKEL` | `3` | `2000` | `10` | 仅水路 |
| `12` | 冰车 `ZAMBONI` | `7` | `2000` | `10` | 单波上限 `10f~50f`：`2 -> 50` |
| `13` | 雪橇 `BOBSLED` | `3` | `2000` | `10` | 需存在冰道，无冰道改出 `4` 只普僵 |
| `14` | 海豚 `DOLPHIN_RIDER` | `3` | `1500` | `10` | 仅水路 |
| `15` | 小丑 `JACK_IN_THE_BOX` | `3` | `1000` | `10` | — |
| `16` | 气球 `BALLOON` | `2` | `2000` | `10` | — |
| `17` | 矿工 `DIGGER` | `4` | `1000` | `10` | — |
| `18` | 跳跳 `POGO` | `4` | `1000` | `10` | — |
| `19` | 雪人 `YETI` | `4` | `1` | `1` | 需已解锁且极低权重 |
| `20` | 蹦极 `BUNGEE` | `3` | `1000` | `10` | 无尽中仅旗帜波生成 |
| `21` | 梯子 `LADDER` | `4` | `1000` | `10` | — |
| `22` | 投篮 `CATAPULT` | `5` | `1500` | `10` | — |
| `23` | 白眼 `GARGANTUAR` | `10` | `1500` | `15` | 单波上限 `10f~50f`：`2 -> 50` |
| `24` | 小鬼 `IMP` | `10` | `0` | `1` | 仅由巨人投掷 |
| `25` | 僵博 `BOSS` | `10` | `0` | `1` | — |
| `32` | 红眼 `REDEYE_GARGANTUAR` | `10` | `6000` | `15` | 非旗帜波权重 `1000` 且全轮累计上限 `10f~110f`：`1 -> 50`；旗帜波单波上限 `14f~100f`：`1 -> 50` |

### 3.4 波次点数预算与饱和阈值

`PickZombieWaves()` 在选卡阶段预先填满 `mZombiesInWave[100][50]`（每波上限 `50` 只）（`Board.h:L20-L21`、`L141`；`Board.cpp:L655-L686`、`L785-L789`）：

- **基础点数**：
  - `mSurvivalStage > 0`：`aZombiePoints = (mSurvivalStage * 20 + aWave) * 2 / 5 + 1`（整数除法）。
  - 旗帜波（`aWave == 9` 或 `19`，即 `w10`、`w20`）：
    1. `aPlainZombiesNum = min(aZombiePoints, 8)`。
    2. `aZombiePoints *= 2.5f`（向零取整）。
    3. 先填入 `aPlainZombiesNum` 只普僵与 `1` 只旗帜（各自扣除级别 `1` 点），再按权重补足剩余点数。
- **波次阶数提前解锁公式**（`Board.cpp:L2472-L2478`）：
  $$\text{aFirstAllowedWave} = \max\Big(1,\ \text{base} - \text{TodAnimateCurve}(18,\ 50,\ \text{flags},\ 0,\ 15,\ \text{LINEAR})\Big)$$
- **差异说明**：`Board.cpp:L2492-L2507` 明确包含白眼/冰车单波上限与旗帜波红眼单波上限曲线，且 `mFlags = 10..50` 衰减普僵/路障、`mFlags = 10..110` 增长非旗帜波红眼上限（对应 《出怪机制》的红眼上限与权重备注一致）。
- **出怪难度饱和旗帜数**（《出怪机制》）：
  - `47f`：阶数（`mFirstAllowedWave`）不再起限制作用。
  - `85f`：级别上限对常规出怪分布已不构成统计层面的实际约束。
  - `109f`：红眼数量上限（`50` 只）不再起限制作用（引发「变速」机制的临界点在未满 `50` 只红眼时，非旗帜波打完上限后停止出红眼）。
  - `126f`：任何随机分支均不再受级别上限约束，严格意义上限制已完全解除。

> [!NOTE]
> **Wiki 与源码的 `mZombiesInWave` 维度差异**：
> - `Board.h:L20-L21` 定义 `MAX_ZOMBIES_IN_WAVE = 50`、`MAX_ZOMBIE_WAVES = 100`，内存范围 `0x6B4..0x54D4` 共 `20,000` 字节（`100 × 50 × 4`）。
> - 《出怪机制》 写「长度 `2000`，共记录 `40` 波」（系常规关卡上限 `mNumWaves <= 40`，`Board.cpp:L614`）。
> - 《内存基址》 误写为「最多 `50` 波，每波 `100` 种僵尸」，行列维度颠倒。

### 3.5 出怪选行平滑算法

`PickRowForNewZombie(zombieType)` 执行以下步骤（`Board.cpp:L2601-L2659`；`external/PlantsVsZombies-decompilation/Sexy.TodLib/TodCommon.cpp:L180-L246`）：

1. **钉耙优先**：若场上存在状态为 `GRIDITEM_STATE_RAKE_ATTRACTING` 且对目标僵尸合法的钉耙，直接将其改为 `WAITING`、更新平滑数组并返回钉耙所在行（`Board.cpp:L2607-L2613`）。
2. **合法行判定** `RowCanHaveZombieType`（`Board.cpp:L2541-L2598`）：
   - 必须满足 `RowCanHaveZombies(row)`（排除前院/屋顶第 `6` 行）。
   - 水路仅允许可入水僵尸，且 `mCurrentWave < 5` 时水路仅允许潜水与海豚（即前 `5` 波水路不出普/路/桶/气球）。
   - 非水路禁止潜水与海豚；无冰道（`!mIceTimer[row]`）禁止雪橇。
   - 非泳池场地舞王要求 `row - 1` 与 `row + 1` 均可出怪。
3. **小推车丢车权重惩罚**（`Board.cpp:L2637-L2655`）：
   - `aWavesMowered = mCurrentWave - mWaveRowGotLawnMowered[row]`。
   - `<= 1`：`0.01f`；`<= 2`：`0.5f`；其他：`1.0f`。
4. **平滑权重计算** `TodCalcSmoothWeight`（`TodCommon.cpp:L180-L195`）：
   - 归一化 `w = Weight_i / sum(Weight)`。若 `w < 1e-6f`，返回 `0.0f`。
   - `Factor1 = 2 * w * LastPicked_i + 2 * w - 1`
   - `Factor2 = w * SecondLastPicked_i + w - 1`
   - `SmoothWeight_i = w * clamp(0.75 * Factor1 + 0.25 * Factor2, 0.01, 100.0)`
   - 若所有行权重之和为 `0`，循环结束默认落到 `row = 5`（第 `6` 路）（`TodCommon.cpp:L217-L227`；《出怪机制》）。
5. **更新历史**：对所有 `Weight_i > 0` 的行，`LastPicked` 与 `SecondLastPicked` 各 `+1`；选中行 `SecondLastPicked = LastPicked`、`LastPicked = 0`（`TodCommon.cpp:L231-L246`）。

### 3.6 旗帜波特殊事件

每轮第 `20` 波（`mCurrentWave == mNumWaves - 1`）执行 `SpawnZombieWave()` 时，同时设置 `mRiseFromGraveCounter = 200`（`Board.cpp:L5071-L5074`）。`200 cs` 后调用 `SpawnZombiesFromGraves()`（`Board.cpp:L4964-L5006`）：

| 场地 | 调用函数 | 生成内容与位置 | 冰消/反制机制 |
| :--- | :--- | :--- | :--- |
| `PE` / `FE` | `SpawnZombiesFromPool()`（`Board.cpp:L4826-L4885`） | 珊瑚三人组：`3` 只救生圈僵尸（自普/路/桶加权抽取），位置 `col = 5..8`（`6..9` 列）、`row = 2..3`（`3..4` 路） | `mIceTrapCounter > 0` 时直接返回不生成（`Board.cpp:L4828`）；寒冰菇生效置 `mIceTrapCounter = 300`（`Plant.cpp:L4257`） |
| `RE` / `ME` | `SpawnZombiesFromSky()`（`Board.cpp:L4919-L4961`） | 空降三人组：`3` 只领带僵尸由蹦极投放，位置 `col = 4..8`（`5..9` 列）、`row = 0..4`（`1..5` 路） | `mIceTrapCounter > 0` 时直接返回（`Board.cpp:L4921`）；叶子保护伞可弹走（`Zombie.cpp:L1241-L1243`；《珊瑚与空降》） |
| `NE` | `SpawnZombiesFromGraves()`（`Board.cpp:L4981-L5005`） | 遍历场上 `mGridItemCounter >= 100` 的墓碑各钻出 `1` 只僵尸 | 仅受 `PickGraveRisingZombieType()` 控制（见下差异） |

> [!WARNING]
> **Wiki 与反编译差异（墓碑出怪）**：《墓碑》 称墓碑可钻出「普通/路障/铁桶」，但 `Board.cpp:L2422-L2427` 明确写出 `if (!StageHasGraveStones())` 才将铁桶加入候选！因此 `NE` 墓碑仅出普僵与路障，而 `PE`/`FE` 珊瑚与 `RE`/`ME` 空降（`StageHasGraveStones() == false`）才可出铁桶。

- **常规蹦极（`ZOMBIE_BUNGEE`）**：无尽模式下仅在旗帜波生成（`Board.cpp:L2458-L2464`）。初始高度 `mAltitude = 3000 + RandRangeInt(0, 150)`，下落速度 `8.0f px/cs`，故下落时长为 `375..394 cs`；落地后 `mPhaseCounter = 300`（`Zombie.h:L13`；`Zombie.cpp:L234`、`L1265`、`L1280`）。

---

## 4 波次刷新机制

### 4.1 核心倒计时与状态机

`UpdateZombieSpawning()` 每帧执行一次（`Board.cpp:L5371-L5515`；`GameConstants.h:L38-L42`）。

| 场景 | 初始 `mZombieCountDown`（cs） | `mZombieHealthToNextWave` | 源码依据 |
| :--- | :--- | :--- | :--- |
| 第 `1` 轮开局 `w1` 前 | `1800`（`ZOMBIE_COUNTDOWN_FIRST_WAVE`） | `-1` | `Board.cpp:L1239`、`L1248` |
| 第 `2+` 轮开局 `w1` 前 | `600`（`ZOMBIE_COUNTDOWN_RANGE`） | `-1` | `Board.cpp:L1233-L1235` |
| 普通波（`w1~w8`、`w10~w18`） | `2500 + Rand(600)`（即 `2500..3099`） | `RandRangeFloat(0.5f, 0.65f) * mZombieHealthWaveStart` | `Board.cpp:L5502-L5511` |
| 旗帜前波（`w9`、`w19`） | `4500`（`ZOMBIE_COUNTDOWN_BEFORE_FLAG`） | `0` | `Board.cpp:L5497-L5500` |
| 终波（`w20`） | `5500`（`ZOMBIE_COUNTDOWN_BEFORE_REPICK + 1`） | `0` | `Board.cpp:L5491-L5495` |

注：`SpawnZombieWave()` 后 `mCurrentWave` 自增 `1`，因此判定 `IsFlagWave(mCurrentWave)` 实际对应**刚刚刷出 `w9`/`w19` 准备迎接下一波 `w10`/`w20`**；而刚刷出 `w10` 时 `IsFlagWave(10)` 为假，故 `w10` 仍按普通波公式计算刷新阈值与倒计时。

**四条刷新触发路径**

1. **提前激活（加速刷新）**：同时满足下列条件时，强行置 `mZombieCountDown = 200`（`Board.cpp:L5471-L5474`）：
   - `mZombieCountDown > 200`
   - `mZombieCountDownStart - mZombieCountDown > 400`（本波已刷出至少 `401 cs`）
   - `TotalZombiesHealthInWave(mCurrentWave - 1) <= mZombieHealthToNextWave`（剩余血量达标，即打掉 `35%~50%`）
   - 一旦进入 `200 cs` 倒计时，后续即使血量回升（如再丢小鬼）也不再撤回（《刷新导论》）。
2. **超时强制刷新**：一直未达血量阈值时，`mZombieCountDown` 递减至 `0` 强制刷出下一波（`2500..3099 cs`；Wiki 约写作 `2500-3100cs`，《刷新导论》）。
3. **大波预警（旗帜波）**：当 `mZombieCountDown == 5` 且 `IsFlagWave(mCurrentWave)` 为真时，置 `mHugeWaveCountDown = 750` 并暂缓正常倒计时；`725` 播放预警音效；白天/泳池/迷雾/屋顶 `400` 触发音乐高潮，黑夜 `700` 触发；`mHugeWaveCountDown == 0` 时置 `mZombieCountDown = 1`，次帧刷出旗帜波（`Board.cpp:L5403-L5440`、`L5475-L5485`）。
4. **`w9`/`w19` 与 `w20` 收尾**：
   - **`w9`/`w19`**：因 `mZombieHealthToNextWave = 0`，清光该波（不计伴舞/蹦极）且已过 `401 cs` 后进入 `200 cs` 倒计时刷 `w10`/`w20`；若超时则 `4500 cs` 后强刷。
   - **`w20`（两套结束条件）**：`UpdateZombieSpawning` 中 `mCurrentWave == mNumWaves` 分支**仅**检查 `mZombieCountDown == 0` 时调用 `FadeOutLevel()`（`Board.cpp:L5461-L5468`，上限 `5500 cs`）；而提前收尾由僵尸死亡时触发 `TrySpawnLevelAward()`：满足 `mCurrentWave >= mNumWaves && !AreEnemyZombiesOnScreen()`（即场上无有头、存活且未魅惑的僵尸）立即调用 `FadeOutLevel()`（`external/PlantsVsZombies-decompilation/Lawn/Zombie.cpp:L7091-L7161`；`Board.cpp:L257-L268`）。随后 `mNextSurvivalStageCounter = 500`，倒计时至 `0` 置 `mLevelComplete = true` 并调用 `RemoveZombiesForRepick()` 进入下一轮选卡（`Board.cpp:L1729-L1768`、`L1954`）。

### 4.2 血量统计公式与刷新贡献

`TotalZombiesHealthInWave(theWaveIndex)` 源码实现如下（`Board.cpp:L5009-L5022`）：

```cpp
if (aZombie->mFromWave == theWaveIndex && !aZombie->mMindControlled &&
    !aZombie->IsDeadOrDying() && aZombie->mZombieType != ZOMBIE_BUNGEE &&
    aZombie->mRelatedZombieID == ZOMBIEID_NULL)
{
    aTotalHealth += aZombie->mBodyHealth + aZombie->mHelmHealth
                  + aZombie->mShieldHealth * 0.2f + aZombie->mFlyingHealth;
}
```

- **忽略对象**：魅惑僵尸、濒死/死亡僵尸、蹦极僵尸、带 `mRelatedZombieID` 的衍生体（伴舞、雪橇队员、空降投放僵尸）。
- **计入对象**：**小鬼僵尸计入**其所属巨人的 `mFromWave`，且 `mRelatedZombieID == ZOMBIEID_NULL`。在 `295 cs` 及以前被激活投掷的小鬼会在 `401 cs` 判定前落地存活，抬高剩余血量但不改写 `mZombieHealthWaveStart`（《刷新导论》）。
- **二类饰品折算**：铁门、报纸等 `mShieldHealth` 仅按 `0.2f` 计入刷新血量。

主要僵尸刷新贡献（`刷新贡献 = 权重 × 刷新血量 / 10000`，《刷新导论》）：

| 僵尸 | 权重 | 刷新血量 | 刷新贡献（×10000） |
| :--- | :--- | :--- | :--- |
| 红眼 | `1000`（旗帜波 `6000`） | `6000` | `60` |
| 白眼 | `1500` | `3000` | `45` |
| 铁桶 | `3000` | `1370` | `41.1` |
| 橄榄 | `2000` | `1670` | `33.4` |
| 冰车 | `2000` | `1350` | `27` |
| 铁门 | `3500` | `490` | `17.15` |
| 投篮 | `1500` | `850` | `12.75` |
| 撑杆 | `2000` | `500` | `10` |

### 4.3 刷新稳定性量化要点

以下实测结论摘自 《刷新导论》（均基于 `AvZ1` 刷新测试器，`500` 次选卡共 `10,000` 波）：

- **评价基准**：单波意外率 `< 0.05%` 视为「接近严谨」；`总和意外率` 为会导致破阵各波的意外率加权之和。
- **加速波激活**：`225PP` 意外率达 `4.710%`（漏慢速铁桶）；`341 cs` 后撑杆可伤大幅下降（`0.577% -> 0.163% -> 0.062%`）；`296 cs` 避开小鬼投掷后 `PP` 意外率从 `1.088%` 突变至 `0.723%`。
- **激活后接冰**：`PP` 延迟后约 `20%` 概率被寒冰菇伤害「冰激活」，`PSD/B` 延迟后约 `10%`。
- **晚冰优势**：减速波中 `100` 冰 `1150` 波意外率较 `1` 冰 `1250` 波降低近半（`1.975% -> 1.027%`）。
- **冰车主导分离意外**：单红关意外刷新波次的平均冰车数高达 `10.9`，「夹 0」并非主因；但「变速前最后一波」因上限截断易仅出 `1~2` 只红眼，意外率约为正常波次的 `2` 倍。
- **场地分离特性**：`NE` 无冰车，红白关 `IPP-B` 接近定态，半场无冰分离意外率 `0.064%`；`PE` 炸一行岸路巨人分离意外率高达 `13.55%`。
- **旗帜波激活**：`PE` 三炮炸实不稳定，需晚激活（`>= 401 cs`）且智能炸红眼多的半场；四炮炸实 `PPDD` 可严谨激活。
- **相关性系数**：同一选卡内激活与激活间相关系数约 `8`、分离与分离间约 `3`，而激活与分离之间接近 `0`。

---

## 5 核心内存状态字段（面向遥测与调试）

以下仅摘录刷新、波次时钟与实体状态监测必需的高价值偏移，均已对照 `Board.h:L105-L194` 与 《内存基址》 核验（基址 `[0x6A9EC0]`）。

| 所属对象 | 偏移 | 类型 | 源码成员名 | 语义与用途 | Wiki 与源码核对 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `LawnApp` | `+0x768` | `Board*` | `mBoard` | 关卡面板指针 | 一致（《内存基址》） |
| `LawnApp` | `+0x7F8` | `int` | `mGameMode` | 游戏模式枚举 | 一致（《内存基址》） |
| `LawnApp` | `+0x82C` | `PlayerInfo*` | `mPlayerInfo` | `+0x20` 为用户 ID | 一致（《内存基址》） |
| `Board` | `+0x90` | `DataArray<Zombie>` | `mZombies` | 僵尸数组（步长 `0x15C`） | 一致（`Board.h:L107`；《内存基址》） |
| `Board` | `+0xAC` | `DataArray<Plant>` | `mPlants` | 植物数组（步长 `0x14C`） | 一致（`Board.h:L108`；《内存基址》） |
| `Board` | `+0x11C` | `DataArray<GridItem>` | `mGridItems` | 场地物数组（墓碑/梯子/弹坑，步长 `0xEC`） | 一致（`Board.h:L112`；《内存基址》） |
| `Board` | `+0x160` | `Challenge*` | `mChallenge` | `+0x6C` 为 `mSurvivalStage`（已完成轮数） | 一致（`Board.h:L123`；《内存基址》） |
| `Board` | `+0x5D0` | `float` | `mFogOffset` | 浓雾向右偏移量 | 一致（`Board.h:L132`） |
| `Board` | `+0x5D4` | `int` | `mFogBlownCountDown` | 吹雾倒计时（三叶草 `4000`） | 一致（`Board.h:L133`） |
| `Board` | `+0x5D8` | `PlantRowType[6]` | `mPlantRow` | 六行地形类型 | 一致（`Board.h:L134`） |
| `Board` | `+0x5F0` | `int[6]` | `mWaveRowGotLawnMowered` | 各行上次丢车波次 | 一致（`Board.h:L135`） |
| `Board` | `+0x60C` | `int[6]` | `mIceMinX` | 各行冰道最左 X | 一致（`Board.h:L137`） |
| `Board` | `+0x624` | `int[6]` | `mIceTimer` | 各行冰道剩余时间 | 一致（`Board.h:L138`） |
| `Board` | `+0x654` | `TodSmoothArray[6]` | `mRowPickingArray` | 选行平滑数组 | 一致（`Board.h:L140`） |
| `Board` | `+0x6B4` | `ZombieType[100][50]` | `mZombiesInWave` | 预生成出怪表 | **差异**：Wiki 写 `50×100` |
| `Board` | `+0x54D4` | `bool[100]` | `mZombieAllowed` | 准许出怪标志（有效 `0..32`） | 一致（`Board.h:L142`） |
| `Board` | `+0x554C` | `BackgroundType` | `mBackground` | 场地场景枚举 | 一致（`Board.h:L148`） |
| `Board` | `+0x5564` | `int` | `mNumWaves` | 本轮总波数（无尽为 `20`） | 一致（`Board.h:L154`） |
| `Board` | `+0x5568` | `int` | `mMainCounter` | 逻辑帧时钟（不含选卡） | 一致（`Board.h:L155`） |
| `Board` | `+0x5570` | `int` | `mDrawCount` | 绘制帧计数 | **差异**：Wiki 误标「失焦重置计时」 |
| `Board` | `+0x5574` | `int` | `mRiseFromGraveCounter` | 珊瑚/空降/墓碑延迟倒计时（`200`） | 一致（`Board.h:L158`） |
| `Board` | `+0x557C` | `int` | `mCurrentWave` | 当前已刷新波次（`1..20`） | 一致（`Board.h:L160`） |
| `Board` | `+0x5580` | `int` | `mTotalSpawnedWaves` | 累计已刷新波数 | 一致（`Board.h:L161`） |
| `Board` | `+0x5594` | `int` | `mZombieHealthToNextWave` | 刷新血量阈值 | 一致（`Board.h:L166`） |
| `Board` | `+0x5598` | `int` | `mZombieHealthWaveStart` | 本波初始总血量 | 一致（`Board.h:L167`） |
| `Board` | `+0x559C` | `int` | `mZombieCountDown` | 下一波倒计时 | 一致（`Board.h:L168`） |
| `Board` | `+0x55A0` | `int` | `mZombieCountDownStart` | 本波倒计时初值 | 一致（`Board.h:L169`） |
| `Board` | `+0x55A4` | `int` | `mHugeWaveCountDown` | 大波预警倒计时（`750`） | 一致（`Board.h:L170`） |
| `Board` | `+0x55FC` | `bool` | `mLevelComplete` | 本轮完成标志 | 一致（`Board.h:L177`） |
| `Board` | `+0x5600` | `int` | `mBoardFadeOutCounter` | 退场淡出倒计时（非 bool） | **差异**：Wiki 误标为逻辑值 |
| `Board` | `+0x5604` | `int` | `mNextSurvivalStageCounter` | 下一轮选卡过渡倒计时（`500`） | **差异**：Wiki 误标为「退出关卡倒计时」 |
| `Board` | `+0x5618` | `int` | `mIceTrapCounter` | 冻结水面/天空倒计时（`300`） | Wiki 漏注屋顶天空 |
| `Board` | `+0x561C` | `int` | `mBoardRandSeed` | 出怪种子 | 一致（`Board.h:L185`） |
| `Zombie` | `+0x1C` / `+0x24` / `+0x28` | `int` | `mRow`/`mZombieType`/`mZombiePhase` | 行号、类型、行为状态 | 《内存基址》 |
| `Zombie` | `+0x2C` / `+0x30` | `float` | `mPosX`/`mPosY` | 坐标基准（另 `+0x84` 为 `mAltitude`） | 《内存基址》 |
| `Zombie` | `+0x6C` | `int` | `mFromWave` | 出生波次（0-based） | 《内存基址》 |
| `Zombie` | `+0xC8`/`+0xD0`/`+0xDC`/`+0xE4` | `int` | 本体/1类/2类/气球血量 | 刷新血量计算输入 | 《内存基址》 |
| `Zombie` | `+0xB8` / `+0xEC` / `+0x158` | `bool/bool/uint` | 魅惑/消失/`mID` | 实体存活与 `(key<<16)\|slot` | 《内存基址》 |
| `Plant` | `+0x1C`/`+0x24`/`+0x28` | `int` | `mRow`/`mSeedType`/`mPlantCol` | 所在行、类型、列 | 《内存基址》 |
| `Plant` | `+0x3C`/`+0x40`/`+0x50`/`+0x148` | `int/int/int/uint` | 状态/血量/生效倒计时/`mID` | 灰烬核冰与炮状态监测 | 《内存基址》 |

注：`DataArray<T>` 头部含数组指针与分配元数据，各偏移与 《内存基址》 等处一致。

---

## 6 栈位理论与同格分层

### 6.1 底层实现（DataArray 槽位与序列号）

玩家所称「栈位」本质上是 `DataArray<T>` 的空闲链表槽位索引（`external/PlantsVsZombies-decompilation/Sexy.TodLib/DataArray.h:L32-L148`；《栈位理论》）：

- **分配逻辑**（`DataArrayAlloc`，`DataArray.h:L127-L147`）：
  - 若 `mFreeListHead == mMaxUsedCount`，顺序使用末尾新槽并自增 `mMaxUsedCount`。
  - 否则复用 `mFreeListHead` 指向的槽位，表现类似「后进先出（LIFO）」栈顶弹出。
  - 生成唯一句柄：`mID = (mNextKey++ << DATA_ARRAY_KEY_SHIFT) | aNext`（低位为槽位编号「栈位」，高位为递增序列号 `mNextKey`）。
- **释放逻辑**（`DataArrayFree`，`DataArray.h:L78-L86`）：植物消失后其槽位写回 `mFreeListHead`，成为下次种植优先复用的「低栈位」。
- **重进关卡影响**：`mNextKey` 会重置初值，可被利用构造相同 `(slot, mNextKey)`（《栈位理论》）。

### 6.2 同格四槽分层与判定优先级

`GetPlantsOnLawn()` 将同一格植物归入四个独立槽位，并由 `GetTopPlantAt()` 按场景枚举决定受击或交互顺序（`Board.cpp:L2222-L2283`）：

| 优先级枚举 | 返回顺序（从高到低） | 典型应用场景 |
| :--- | :--- | :--- |
| `TOPPLANT_EATING_ORDER` | 南瓜套 → 普通植物 → 底座（荷叶/花盆） | 僵尸啃食、僵尸豌豆命中（`Projectile.cpp:L161`） |
| `TOPPLANT_DIGGING_ORDER` | 普通植物 → 底座 | 矿工/铲除相关顺序 |
| `TOPPLANT_BUNGEE_ORDER` / `CATAPULT_ORDER` / `ANY` | 飞行（咖啡豆） → 普通植物 → 南瓜套 → 底座 | 蹦极偷取、篮球砸中（`Projectile.cpp:L165`） |
| `TOPPLANT_ZEN_TOOL_ORDER` | 飞行 → 南瓜套 → 普通植物 → 底座 | 禅境花园工具交互 |

### 6.3 实战影响清单

- **伤害与垫材判定顺序**：僵尸同时可攻击（巨人锤击、啃食）两格或多种判定（碾压、飞跃、举锤）同帧发生时，引擎按 `DataArray` 槽位从小到大遍历，先命中低栈位对象（《栈位理论》）。
  - 例：后置炮场景中，若 `3` 列南瓜/梯子南瓜栈位低于炮，小鬼在 `x = 230 px` 不啃炮、`231 px` 啃炮；反之在 `229 px` 不啃炮、`230 px` 啃炮（《栈位理论》）。
  - 车底垫风险：冰车/篮球车与巨人/撑杆重叠时，低栈位巨人先举锤、高栈位巨人被碾压跳过，因此常规车底垫不严谨（《栈位理论》）。
- **海豚/撑杆越过高坚果**：仅发生于下水即跃（`8` 列有植物）的海豚，若 `7` 列有低栈位空南瓜（或高坚果）且其栈位低于 `8` 列高坚果，则 **100%** 越过 `8` 列高坚果；否则 **0%** 越过（《栈位理论》）。
- **蹦极与舞王标识绑定**：蹦极依据 `(slot, mNextKey)` 锁定偷取目标（可衍生「偷炮」与「飞贼荷叶 skip / BLS」）；舞王同样以 `(slot, mNextKey)` 识别伴舞（《栈位理论》）。
- **Ice3 交接误差**：咖啡豆与寒冰菇相对栈位不同会导致交接生效总时长相差 `1 cs`（《栈位理论》）。
- **空降首次啃食**：僵尸每 `4 cs` 造成 `4 hp` 啃食；空降着地时刻为 `4` 的倍数时，低栈位空降僵尸晚 `4 cs` 啃食，高栈位立即啃食（《栈位理论》）。
- **撑杆无敌土豆雷**：每只低栈位无杆撑杆使同行土豆雷触发判定右移 `40 px`（`0.5` 格），多只撑杆可令土豆雷完全免疫啃食（《栈位理论》）。
- **106 cs 拦截 bug**：`Ice3` 原速激活后 `106 cs`（减速 `211 cs`）拦截小鬼时，若小鬼栈位低于巨人，该帧小鬼坐标尚未初始化，存在拦截失败概率；`107+ cs`（减速 `212+ cs`）稳定（《栈位理论》）。
- **水草/大嘴花索敌**：优先锁定栈位较低的僵尸（《栈位理论》）。

---

## 7 零度大表说明与已核验时序锚点

> [!IMPORTANT]
> 原始 Wiki 文件 《零度大表》 仅嵌入两张外部图片（`零度大表第三版.jpg` 与 `不知道什么版本的大黄表.png`），不包含任何纯文本数值表。为严格遵守「不编造、全溯源」纪律，本节仅汇总在已读 Wiki 文本与反编译 C++ 源码中直接验证的关键时序锚点（单位 `cs`）。

| 类别 | 事件/参数 | 数值（cs） | 溯源依据 |
| :--- | :--- | :--- | :--- |
| 波次时钟 | 首轮 `w1` 准备倒计时 | `1800` | `GameConstants.h:L38`；`Board.cpp:L1239` |
| 波次时钟 | 第 `2+` 轮 `w1` 准备倒计时 | `600` | `GameConstants.h:L40`；`Board.cpp:L1235` |
| 波次时钟 | 普通波自然刷新上限 | `2500..3099` | `GameConstants.h:L39-L40`；`Board.cpp:L5510` |
| 波次时钟 | 提前激活最早允许时刻 | `401`（`> 400`） | `Board.cpp:L5471`；《刷新导论》 |
| 波次时钟 | 血量达标后至刷新延迟 | `200` | `Board.cpp:L5473`；《刷新导论》 |
| 波次时钟 | `w9`/`w19` 旗帜前波上限 | `4500` | `GameConstants.h:L41`；`Board.cpp:L5499` |
| 波次时钟 | 旗帜预警 `mHugeWaveCountDown` | `750`（音效 `725`） | `Board.cpp:L5414`、`L5481` |
| 波次时钟 | `w20` 终波上限与下一轮过渡 | `5500` / `500` | `GameConstants.h:L42`；`Board.cpp:L5494`、`L1954` |
| 特殊事件 | `w20` 珊瑚/空降/墓碑出怪延迟 | `200` | `Board.cpp:L5073`；《珊瑚与空降》 |
| 特殊事件 | 寒冰菇冻结水面/天空时长 | `300` | `Plant.cpp:L4257`；《珊瑚与空降》 |
| 特殊事件 | 珊瑚炸死推荐开炮时机 | `w20` 前 `-150`（示例） | 《珊瑚与空降》 |
| 特殊事件 | 蹦极下落时长与停留时长 | `375..394` / `300` | `Zombie.cpp:L234`、`L1265`、`L1280`；《栈位理论》 |
| 迷雾与炮 | 开局/重选卡起雾倒计时 | `200` / `2000` | `Board.cpp:L1298`、`L1573` |
| 迷雾与炮 | 三叶草吹雾总倒计时 | `4000`（回卷点 `2000`） | `Plant.cpp:L4320`；`Board.cpp:L5787` |
| 迷雾与炮 | 玉米炮点炮保护/发射计时 | `30` / `206` | `Plant.cpp:L4242`、`L4510` |
| 刷新与拦截 | 激活避开小鬼投掷分界 | `295` vs `296` | 《刷新导论》 |
| 刷新与拦截 | 撑杆开始可伤分界（参考） | `341` | 《刷新导论》 |
| 刷新与拦截 | `Ice3` 拦截 bug 帧 | `106`（减速 `211`） | 《栈位理论》 |
| 刷新与拦截 | 炸虚分离海豚最晚不伤时机 | `1191`（极限波长 `1623`） | 《刷新导论》 |

---

## 8 差异核对总表（Wiki vs 反编译 `0.9.9.1029`）

| 主题 | Wiki 描述 | 反编译源码（`0.9.9.1029`） | 对算法/工程的影响 |
| :--- | :--- | :--- | :--- |
| 无尽「轮数」定义 | `选卡时已完成 flag 数 / 2 - 1`（《出怪机制》） | `mSurvivalStage = 已完成 flag 数 / 2`（`Challenge.cpp:L2517`） | 以 `mSurvivalStage` 为准，否则波次预算与种类数差 `1` 轮 |
| 出怪随机上限 | `0~33`（《出怪机制》） | `Next(NUM_ZOMBIE_TYPES)` 即 `0..32`（`Challenge.cpp:L2519`） | 实现复现器时须用 `33` 取模 |
| 冰车/白眼轮数禁令 | `轮数 < 2` 禁止（《出怪机制》） | 无此分支，仅禁 `< 10f` 红眼（`Challenge.cpp:L2525`） | `1.0.0.1051` 可能含补丁，须以实机验证为准 |
| 占位怪（摇旗/僵博） | 步骤 6 强制设 `false`（《出怪机制》） | `IsZombieTypeSpawnedOnly()` 未含摇旗/僵博（`Board.cpp:L9925-L9928`） | `0.9.9.1029` 同样允许占位消耗名额 |
| `mZombiesInWave` 维度 | `40×50`（《出怪机制》）或 `50×100`（《内存基址》） | `ZombieType[100][50]`（`Board.h:L20-L21`、`L141`） | 读取内存偏移须按 `wave * 50 + idx` |
| `NE` 墓碑出怪 | 普僵/路障/铁桶（《墓碑》） | `StageHasGraveStones()` 为真时排除铁桶（`Board.cpp:L2422-L2427`） | 仅泳池珊瑚与屋顶空降出铁桶 |
| `NE` 新墓碑选格 | 有空地必选空地（《墓碑》） | 空地权重 `100000`，植物格权重 `1`（`Challenge.cpp:L2968-L2971`） | 极端情况下仍可能顶掉现有植物 |
| 三叶草吹雾时长 | `2400 cs`（《迷雾》） | `mFogBlownCountDown = 4000`（`Plant.cpp:L4320`） | 模拟器需按 `4000 -> 2000 -> 0` 曲线建模 |
| 屋顶炮弹坡度修正 | 社区称「紫金之巅」 | 原版计入 `aSlopeHeightChange`；`DO_FIX_BUGS` 归零（`Projectile.cpp:L743-L748`） | 屋顶精确落点判定需区分原版与修复版 |
| `Board` 内存字段 | `+0x5570` 失焦计时、`+0x5600` bool、`+0x5604` 退出倒计时（《内存基址》） | `mDrawCount`、`mBoardFadeOutCounter`、`mNextSurvivalStageCounter`（`Board.h:L157`、`L178-L179`） | 遥测探针读取须以 `Board.h` 类型与语义为准 |
| 超时刷新上界 | `2500-3100 cs`（《刷新导论》） | `2500 + Rand(600)` 即 `2500..3099 cs`（`Board.cpp:L5510`） | 精确边界为闭区间 `[2500, 3099]` |

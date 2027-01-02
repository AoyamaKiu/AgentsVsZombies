# 系统架构设计

本文档描述 `AgentsVsZombies`（Python 包名 `agents_vs_zombies`）的分层职责、模块边界与核心运行闭环。具体算法推导与数值口径见 [算法设计与核心模型说明](design-and-algorithms.md)。

## 设计目标

植物大战僵尸生存无尽兼具强时空约束与高维组合空间。将 LLM（大语言模型）直接暴露于长篇攻略或逐帧内存日志，容易诱发数值幻觉、长程归因失效与局部补丁循环。架构通过职责切分约束上述风险：

- **确定性下沉**：数值查表、盲区审计、包络验算、脚本守卫、血量块聚类与首次偏离点定位均由确定性程序执行。
- **人工主导与智能体辅助**：当前阶段聚焦人工定策略、确定性程序算账与智能体辅助编码，暂不实现 AI 自迭代布阵或自动解阵。
- **来源可核查**：结构化常量与判定公式均溯源至公开技术资料或上游开源源码。

> [!NOTE]
> `docs/knowledge/` 中的战术与机制文档尚未经过全场景绝对验证，关键边界以真机观测和实测回归结果为准。

## 总体架构与核心闭环

仓库采用「离线推演先门禁、真机压测早停取证、战报诊断回流修订」的端到端闭环。全部离线核心模块与低上下文查询工具共享包内 JSON 真相表，真机执行通过 C++20 扩展双轨与纯净策略脚本解耦。

![AgentsVsZombies 全链路总览](assets/overview.svg)

各子包按单向数据流解耦，严禁跨层循环依赖。`parser`、`analyzer`、`compiler`、`diagnostics` 与 `agent` 均可在无游戏本体的环境中独立运行并通过单元测试。

![系统分层与模块边界](assets/architecture-layers.svg)

## 分层职责与模块边界

### 阵型解析层（`parser`）

负责社区通用阵型码（RFC 1437 v1.0.4 与旧版明文）的无损编解码与 6×9 或 5×9 网格渲染。所有解析与编码转换器均配备条目数及往返一致性断言，禁止静默丢数据。

### 静态体检层（`analyzer`）

在未启动游戏的前提下对阵型布局执行确定性审计。报告包含五档蹦极覆盖、陆路小鬼与矿工暴露，以及 `NE` w20 墓碑覆写精确概率。同时输出最坏初相单怪自然输出与红眼灰冰矩阵。专题推导见 [静态阵型体检与阵型码编解码算法详解](algorithms/static-analysis.md)。

### 声明式推理层（`compiler`）

定义面向人类与智能体的轻量棋盘推理中间表示（IR，`WavePlan`），支持紧凑 `.pvzt` 轨道语法与 JSON 双向无损转换（`plan convert`）。离线校验入口 `check-plan`（说明见 [check-plan.md](check-plan.md)）与骨架生成入口 `gen-script` 覆盖以下能力：

- **双端波长与无巨人冰车上界**：支持 `--pressure` 五档情景推导 `len_min`/`len_max`，分离跨轮复用失败 `COB_CD_WRAP`；对含冰车波次额外计算无阻碍冰车触及防线的时间上界（`zomboni_upper_bound_cs`），回注早刷告警。
- **操作安全窗与微抖动检验**：分段二分计算每项操作的双边安全窗 `[t_min, t_max]`，并通过 `--jitter-cs` 探测 `±N cs` 微延迟下的脆弱时序（`FRAGILE_TIMING`）。
- **投鬼啃穿窗口与矿工穿地左界**：追踪巨人半血后小鬼抛物线与地面啃食轨迹，报告首次未保护啃穿（`IMP_EAT_WINDOW`）；对地下矿工 `State=32` 阶段校验炮与灰烬左界覆盖，拦截越界漏炸（`DIGGER_TUNNEL_LEFT_MISS`）。
- **存冰精确调度与赤字告警**：按开局睡眠寒冰菇与 `temp_ice` 建立初始库存，结合空位、冰卡槽数、现种占用与 `5000 cs` 冷却逐次核算补货时刻，定位精确赤字（`STORED_ICE_DEFICIT`）与闲置卡槽（`ICE_STOCK_IDLE`）。
- **推演态血量块与原生骨架降级**：输出合并对称行与同构波次的推演态血量块；在零 P0 错误（或显式 `--allow-errors`）时将计划单向降级为纯净原生 `AvZ2` C++20 骨架。

专题公式与边界清单见 [IR 与闭式解析包络算法详解](algorithms/ir-and-envelope.md)。

### 真机执行层（`runtime`）

使用纯 Python `subprocess` 编排预检、编译、注入、存档暂存、超时守护与运行归档，不依赖平台相关 `.bat` 批处理：

- **静态红线与守卫检查（`check-script`）**：离线拦截选卡超限、多模仿者、AvZ1 旧版 API、`ARemovePlant` 单元素花括号重载陷阱、脚手架越权调用及水路睡莲漏检。新增拦截直接等待子协程（`co_await_coroutine_call`，P0）、首波负时刻续档初始化（`resume_init_in_w1_connect`，P1）、w9/w19 误判 `RefreshCountdown() <= 200`（`flag_prewave_refresh_countdown`，P1）与 w9/w19 收尾循环缺失 `HugeWaveCountdown()` 守卫（`flag_prewave_cleanup_guard`，P2）。同时保留四项防膨胀 P2 软预警，并在配置工具链时执行 32 位 Clang `-fsyntax-only` 语法检查（自动挂载 `-I cpp/ext`）。
- **自动挂载零宏头文件路径（`builder.py`）**：编译用户脚本 `script.o` 时自动附加 `-I cpp/ext`，并将 `cpp/ext` 纳入哈希指纹键，头文件变更即自动触发增量重编。
- **预制空场地存档（`data/saves/`）**：预置六个不绑定用户名的高轮次空场地存档（`{DE,NE,PE,FE,RE,ME}_2022f_empty.dat`，2,022 旗、8,000 阳光），由帧内原生布阵并默认在首轮清空残留卡槽冷却。
- **滚动存档与续档复现（`workspace.py`）**：支持 `checkpoint_mode`（`on_loss`/`always`/`off`）、`checkpoint_window`（默认 `5`，`0` 关闭）与 `--resume-save <path>`；运行结束时校验快照文件名与遥测事件一致性，归档至 `checkpoints/` 并生成 `manifest.json` 与可直接复制的复现命令。

### 语义诊断层（`diagnostics`）

解析帧内双点观测产出的 JSONL 事件流，以 32 位带代次 ID 与 13 元组防具拆分还原实体变更，执行空间优先的血量块（`HpChunk`）聚类、排除法则、贴脸安全阀与濒死排头识别：

- **异常短波检测**：依据 `wave_refresh` 事件与名义波长（缺省时对比普通波中位数及 `601 cs`、旗前波 `1346 cs` 理论下界）识别异常偏短波次，并在战报顶部汇总。
- **事故前 3 帧轨迹**：核心损失与受损事件发生前，按「同类型同行→同类型→同行」优先级提取关键僵尸最多 3 个历史坐标帧，辅助回溯漏防路线。
- **两段式行号守恒索引**：战报先生成逐检查点明细并记录起止行号，再回填摘要偏移量并断言每条索引严格指向 `### ` 标题行，确保 `battle_report.md` 中的 `hp_chunks.md Lx-Ly` 跳转零偏差。

纯标准库 `bmp2png.py` 负责将异步抓拍的 24 位无压缩 BMP 转为无损 PNG；专题细节见 [HP Chunk 血量块与跨层诊断算法详解](algorithms/hp-chunk-diagnostics.md)。

### 智能体适配层（`agent`）

定位为低上下文离线查询与原子投影计算层，暴露五个命令行子命令供人类与智能体按需取数，避免整篇读取知识文档：

- `brief`：返回无尽核心机制摘要、检索路由与主题索引。
- `help`：提供总览、`pvzt` 语法与 `rhythm` 节奏速查。
- `ref`：按实体、字段、主题（`--topic`/`--topics`）或公开文档章节行号（`--doc`）执行批量查询。
- `calc`：复用 `compiler.physics` 同一套解析包络，提供 `hp-chunk` 位置残血推算与 `cob` 发炮/生效时刻换算。
- `avz`：检索 `AvZ2` C++20 API 签名、高频陷阱与策略模板（`help`/`template`/`api`）。

命令用法与示例见 [CLI 离线查询手册](cli-query-guide.md)。

### 单一数据源（`data`）

包内目录 `src/agents_vs_zombies/data/` 维护 5 张结构化 JSON 真相表，所有条目附带可核查来源字段，由 `compiler` 与 `agent` 同源只读加载：

| 文件名 | 条目规模 | 主要内容 |
| :--- | :--- | :--- |
| `plants.json` | 33 项 | 植物阳光、冷却、血量、伤害、间隔与生效提前量 |
| `zombies.json` | 24 项 | 僵尸本体血量、防具、移速与 `AvZ2` 枚举名 |
| `mechanics.json` | 60 项 | 波长、炮飞行、冰控窗口、投鬼与矿工等通用机制及公式 |
| `topics.json` | 9 组 | 分主题查表索引与推荐查询命令 |
| `avz_reference.json` | 32 条 API、7 份模板 | `AvZ2` 与 `avz_auto` 接口签名、避坑说明与参考模板 |

## 脚手架与零宏原语双轨

仓库 `cpp/` 目录仅维护附着于官方 `AvZ2` 的增量头文件与脚手架，不拷贝上游框架全集。两条扩展轨道职责分离、互不耦合（目录说明见 [cpp/README.md](../cpp/README.md)）。

### 帧内遥测与三段式脚手架

`cpp/harness/` 编译为 `libagent_harness.a`，与预编译 `libavz.a` 及按次编译的 `script.o` 经 `-Wl,--whole-archive` 静态链接为 `run_session.dll`。运行期提供以下非侵入能力：

- `BeforeTick<-10000>` 与 `AfterTick<10000>` 双点观测，记录操作前后实体快照。
- `BeforeScript<-10000>` 接管 `AvZ2` 内部警告与错误日志，转写 JSONL 避免弹窗阻塞。
- 紫卡本体（`40..47`）核心损坏早停（Fail-Fast），支持按坐标增删，触发后延迟 1 帧收齐 `post_zombies` 再退回主界面。
- `BeforeScript<-10000>` 按需布阵，供 `ACobManager` 建表。`EnterFight<-10000>` 依次补齐布阵、处理本轮炮冷却、记录 `round_start`、调用 `telemetry::Start()` 建立基线。
- `cob_init.h` 将重铺与炮冷却分开决策。普通首轮仅清零预备态炮的正倒计时，由引擎同步装填和待机动画。后续轮两个开关默认关闭，仅重铺时保留新炮原生冷却。配置无效时两项均跳过。详见[跨轮决策表](../cpp/README.md#玉米炮装填与跨轮继承)。
- `checkpoints.h` 维护跨轮存活的滚动存档队列。

### 零宏策略原语库

`cpp/ext/avz_auto/` 以纯头文件形式提供 5 个零宏原语，经聚合入口 `<avz_auto/all.hpp>` 暴露给用户策略脚本，且与 `libagent_harness.a` 零耦合：

- `threat_query.hpp`：单帧只读场地与威胁查询。
- `smart_cleanup.hpp`：基于解析爆心几何的收尾补炮清理。
- `safe_plant.hpp`：前置载体与阳光检查的种植及定向铲除。
- `smart_fodder.hpp`：按植物实例 ID 计时的自动垫材调度。
- `auto_repair.hpp`：带安全门控的南瓜修补与可中断补炮。

原语接口与协同规范见 [avz_auto 零宏原语使用指南](avz-auto-guide.md)。

## 滚动存档与复现闭环

为支持跨轮压测中的精准现场复现，运行时通过 `cpp/harness/checkpoints.h` 与 `runtime/workspace.py` 实现跨轮滚动存档与 `--resume-save` 续档保护。

![跨轮滚动存档与复现闭环](assets/checkpoint-resume-loop.svg)

`SaveWaveCheckpoint` 仅在新快照写入成功且文件字节数非空后才将新文件入队并淘汰队首；删除旧文件失败时保留队首并于下一波重试。续档全会话禁止重铺与炮冷却重置。首轮还跳过初始阳光注入、清卡槽冷却和注怪。第 2 轮起恢复按配置注怪。

## 后续演进方向

- 面向动态分支（按出怪切换有红/无红、动态补冰与半血换炮）的受控骨架扩展模板。
- 基于首次偏离点摘要与 `hp_chunks.md` 行号索引的受控迭代验证。
- 跨出怪种子的自动化批量回归基准集。

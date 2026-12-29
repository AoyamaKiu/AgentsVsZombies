# 系统架构设计

本文档描述 `AgentsVsZombies`（Python 包名 `agents_vs_zombies`）的分层职责、数据流转边界与核心设计定位。算法细节、数值口径与路线取舍依据见 [算法设计与核心模型说明](design-and-algorithms.md)。

## 设计目标

植物大战僵尸生存无尽兼具强时空约束与高维组合空间。将 LLM 直接暴露于长篇攻略或逐帧内存日志，极易引发数值幻觉、长程归因失效与局部修补循环。本架构通过职责切分解决上述问题：

- **确定性下沉**：数值查表、盲区审计、轨道守恒、脚本红线检查、血量块聚类与首次偏离点定位由确定性程序执行。
- **人工主导与智能体辅助**：当前阶段聚焦人工设计策略与 AI 辅助编码校验，暂未实现 AI 自迭代布阵或自动解阵。
- **来源可核查**：所有结构化常量与判定规则均溯源至公开技术资料或上游开源源码。

> [!NOTE]
> `docs/knowledge/` 内的战术与机制文档尚未经过全场景绝对验证，关键边界以真机观测和实测回归结果为准。

## 分层职责

```mermaid
flowchart TD
    Src["原始公开资料与开源源码核对"] --> Parser["parser（阵型解析层）"]
    Parser --> ParserOut["data/ 静态存档与阵型结构化网格"]
    Parser --> Analyzer["analyzer（静态体检层）"]
    Analyzer --> AnalyzerOut["静态空间盲区体检报告与单怪自然输出评估"]
    Analyzer --> Compiler["compiler（声明式推理层）"]
    Compiler --> CompilerOut["轻量棋盘推理 IR（.pvzt/JSON、check-plan、推演态血量块）与原生 AvZ2 骨架生成（gen-script）"]
    Compiler --> Runtime["runtime（真机执行层）"]
    Runtime --> RuntimeOut["静态红线检查（check-script）与三段式 AvZ2 静态脚手架执行"]
    Runtime --> Diag["diagnostics（语义诊断层）"]
    Diag --> DiagOut["血量块（HpChunk）聚类、排除法则、事故抓拍与中文战报"]
    Diag --> Agent["agent（智能体适配层）"]
    Agent --> AgentOut["CLI / MCP 工具封装"]
```

### 阵型解析层（`parser`）

负责社区通用阵型码（RFC 1437 v1.0.4 与旧版明文）的无损编解码与网格渲染。所有转换器均配备条目数或往返一致性断言。

### 静态体检层（`analyzer`）

在未启动游戏的前提下，对 6×9 或 5×9 阵型布局执行确定性体检，输出五档蹦极覆盖、陆路小鬼与矿工暴露、`NE` w20 墓碑覆写概率、单怪自然输出及基于精确砸击周期的红眼灰冰矩阵。

### 声明式推理层（`compiler`）

定义面向人类与智能体的轻量棋盘推理 IR（`WavePlan`），参考 [BlueRoseMike/pvztools](https://github.com/BlueRoseMike/pvztools) 轨道风格独立实现紧凑 `.pvzt` 语法与 JSON 双向无损转换（`plan convert`），并扩展了效果轴强制、波前负时刻、`len_min`/`len_max` 与 `temp_ice`。`check-plan` 按「先大后小」原则输出默认中文摘要、分波推演态血量块（`--chunks` / `--waves`）及完整坐标明细，支持五档压力情景（`--pressure`）双端波长复验、分段二分双边安全窗 `[t_min, t_max]`、微延迟抖动探测（`--jitter-cs`）、跨轮回卷分离（`COB_CD_WRAP`）、存冰现种预留调度与收尾自然输出校准；`gen-script` 将通过门禁的计划单向降级为带三层代码分区的纯净原生 `AvZ2` C++20 骨架脚本。

### 真机执行层（`runtime`）

使用纯 Python 编排脚本检查、编译、注入、存档暂存、超时守护与运行归档，不依赖平台相关批处理脚本：

- **静态红线与防膨胀检查（`check-script`）**：离线拦截选卡越界、多模仿者、AvZ1 旧版 API、`ARemovePlant` 重载陷阱、脚手架越权调用及水路睡莲漏检；另提供四项非阻塞 P2 软预警（重复扫怪、过多协程、多处等炮协程、脚本行数膨胀）；配置工具链时自动追加 32 位 Clang `-fsyntax-only` 语法检查。
- **预制空场地存档（`data/saves/`）**：预置六个不绑定用户名的高轮次空场地存档（`{DE,NE,PE,FE,RE,ME}_2022f_empty.dat`）。进关后由帧内原生布阵，首轮默认注入 `initial_sun = 8000` 并清空存档残留卡槽冷却（`reset_card_cds_on_start = true`），规避直接改写存档引发的 `reanim` 段崩溃与存档脏状态。
- **三段式静态脚手架与核心损坏早停（`cpp/`）**：预编译 `libavz.a` 与 `libagent_harness.a`，运行时仅重编并链接策略脚本 `script.o`。内置主菜单入关定期重试与紫卡本体（`40..47`）核心损坏早停（Fail-Fast，支持按坐标增删，延迟 1 帧收齐终止 `post_zombies` 后自动退回主界面并保留单张事故截图）。
- **统一运行配置与工作区归档（`config/run.example.toml`、`workspaces/`）**：支持 `--run-config <toml|json>` 与 `workspace.toml` 扩展（优先级：CLI > `--run-config` > `workspace.toml` > 默认值）；每次实跑自动归档 `run_config.json`、`telemetry.jsonl`、中文战报 `battle_report.md`、逐检查点 `hp_chunks.md` 与可选 PNG 事故截图。

### 语义诊断层（`diagnostics`）

解析帧内双点观测产出的 JSONL 事件流，以 32 位带代次 ID 与 13 元组防具拆分还原实体变化，完成空间优先的血量块（`HpChunk`）聚类、黑名单与火力区炮灰排除、贴脸安全阀保护、濒死排头识别、气球警报及 50 cs 受损折叠。纯标准库 `bmp2png.py` 负责将异步抓拍的 24 位无压缩 BMP 转为无损 PNG。

### 智能体适配层（`agent`）

将离线体检、计划检查、脚本校验、真机压测与诊断战报封装为统一 CLI 与 MCP（模型上下文协议）接口，降低模型直接操作底层内存细节的负担。

## 后续演进

- 面向复杂动态分支（如按出怪切换有红/无红、动态补冰与半血换炮）的受控骨架扩展模板。
- 基于首次偏离点摘要与诊断回流的受控迭代验证。
- 跨出怪种子的批量回归基准集。

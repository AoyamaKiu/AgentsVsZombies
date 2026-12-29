# AgentsVsZombies

面向植物大战僵尸生存无尽（PvZ Survival Endless）阵解的轻量工程工具链。项目名 `AgentsVsZombies` 致敬开源键控框架 [AsmVsZombies](https://github.com/vector-wlc/AsmVsZombies)，与之无官方隶属关系。

## 项目定位

本项目并非庞大复杂的黑盒程序，核心由以下三部分构成：

- **算法与可解释模型**：涵盖静态阵型体检、棋盘推演与血量块诊断。
- **结构化知识库**：汇总实体数值、刷新机制、轨道理论与战术手册。
- **轻量真机闭环工具链**：提供脚本红线校验、工作区归档、遥测采集与中文战报。

> [!IMPORTANT]
> 当前暂未实现 AI 自迭代布阵或解阵。工具与知识侧仅支持在用户给出明确阵解思路后，由 AI 辅助编写、检查与实测 `AvZ2` 脚本。

## 核心工具一览

| 阶段 | 命令入口 | 核心能力 |
| :--- | :--- | :--- |
| 阵型解析与体检 | `avz-agent lineup` / `analyze` | RFC 1437 阵型码无损编解码、后场/蹦极/小鬼/矿工几何审计与单怪自然输出评估 |
| 离线计划推演 | `avz-agent check-plan` / `plan convert` | 兼容扩展版 `.pvzt` 与 JSON 往返转换；支持双端波长压力情景（`--pressure`）、操作双边安全窗、微延迟抖动探测（`--jitter-cs`）与推演态血量块 |
| 骨架生成与防膨胀检查 | `avz-agent gen-script` / `check-script` | 单向生成三层结构纯净 `AvZ2` C++20 骨架；离线拦截语法/API 红线、P2 代码膨胀预警及可选 32 位 Clang 语法预检 |
| 真机闭环与早停诊断 | `avz-agent run` / `diagnose` | 支持统一配置 `--run-config`（`.toml`/`.json`）、首轮阳光与卡冷注入、紫卡核心损坏早停（Fail-Fast）、跨轮滚动波次存档窗口（`--checkpoint-mode` / `--checkpoint-window`）、中途快照复现（`--resume-save`）、帧内血量块聚类与中文战报归档 |

## 零基础快速上手

离线模块仅依赖 Python 3.11+ 标准库。无需安装游戏本体，即可体验全部静态分析与脚本校验功能。

1. **准备运行环境**：离线使用仅需安装 Python 3.11+；若需真机运行，请自行准备 PvZ `1.0.0.1051 EN` 英文原版与 32 位 `llvm-mingw` 工具链。

2. **安装命令行工具**：在仓库根目录执行以下命令，安装完成后终端全局可用 `avz-agent`（别名 `agents-vs-zombies`）。

   ```powershell
   pip install --no-build-isolation --no-deps -e .
   ```

3. **体验离线检查**：依次执行阵型体检、`.pvzt` 计划推演、骨架生成与脚本红线检查，确认工具链正常。

   ```powershell
   $code = avz-agent lineup encode "0,2c 2 3 1 0 0,2a 3 7 1 0 0,10 3 7 0 0 0"
   avz-agent analyze $code
   avz-agent check-plan examples/pe10.pvzt --pressure auto --jitter-cs 2
   avz-agent check-plan examples/pe10.pvzt --waves 9,19,20
   avz-agent gen-script examples/pe10.pvzt --output demo_pe10.cpp
   avz-agent check-script demo_pe10.cpp --no-compile
   ```

4. **接入 AI 与真机跑局**（可选）：在 IDE 中加载 [skills/avz2-copilot/](skills/avz2-copilot/SKILL.md) 技能，按需同步依赖、填写本机路径并启动工作区运行（亦可直接通过 `--run-config` 传入 [config/run.example.toml](config/run.example.toml) 格式配置文件）。

   ```powershell
   avz-agent deps sync --profile runtime
   Copy-Item config/local.example.toml config/local.toml
   # 编辑 config/local.toml，填入游戏与 llvm-mingw 路径后执行自检
   avz-agent doctor
   avz-agent init-workspace demo --lineup $code
   # 在 workspaces/demo/script.cpp 补全策略代码后执行真机跑局（默认开启紫卡核心损坏早停，战败时自动归档近 5 波快照）
   avz-agent run --workspace workspaces/demo --capture-incidents
   # 若第 14 波战败，改完脚本后可直接从归档快照复现并继续向后验证
   avz-agent run --workspace workspaces/demo --resume-save workspaces/demo/runs/<run>/checkpoints/r1_w13.dat
   ```

> [!WARNING]
> `docs/knowledge/` 中的知识库整理自社区资料与上游源码，尚未经过绝对、穷尽的真机验证，可能存在边界疏漏，请结合实测核验。

## 文档索引

深入原理、参数规格与模块说明已拆分至对应子文档，可按需查阅：

| 文档路径 | 内容范围 |
| :--- | :--- |
| [docs/design-and-algorithms.md](docs/design-and-algorithms.md) | 静态体检、棋盘推演与血量块诊断的核心模型与算法总览 |
| [docs/algorithms/static-analysis.md](docs/algorithms/static-analysis.md) | 阵型码编解码、几何审计、最坏初相自然输出、近似假设与盲区清单 |
| [docs/algorithms/ir-and-envelope.md](docs/algorithms/ir-and-envelope.md) | 计划中间表示（IR）、闭式解析包络公式、近似假设与盲区清单 |
| [docs/algorithms/hp-chunk-diagnostics.md](docs/algorithms/hp-chunk-diagnostics.md) | 血量块聚类与折叠算法、经验诊断阈值及已知盲区清单 |
| [docs/architecture.md](docs/architecture.md) | 六层 Python 包架构、目录职责与接口边界 |
| [docs/pvzt-guide.md](docs/pvzt-guide.md) | `.pvzt` 紧凑轨道编写指南、常用节奏模板与易错项速查 |
| [docs/check-plan.md](docs/check-plan.md) | `check-plan` 离线计划推演、格式转换与原生骨架代码生成规范 |
| [docs/knowledge/00-glossary.md](docs/knowledge/00-glossary.md) | 中英术语、`.pvzt`/IR 词法与 `AvZ2` 符号四向对照词典 |
| [docs/knowledge/README.md](docs/knowledge/README.md) | 生存无尽知识手册总索引与经典阵型剖析入口 |
| [workspaces/README.md](workspaces/README.md) | 策略工作区目录结构、采样规则与复盘流程 |
| [cpp/README.md](cpp/README.md) | 增量测试脚手架、注入器与底层内存接口说明 |
| [scripts/README.md](scripts/README.md) | 演示用纯净 `AvZ2` C++20 策略脚本说明 |
| [data/README.md](data/README.md) | 预制高轮次空场地存档用途与使用约束 |
| [skills/README.md](skills/README.md) | 跨 IDE 的 `avz2-copilot` 技能安装与触发方式 |

## 许可与致谢

- 版权所有 (C) 2026 AgentsVsZombies contributors。本程序依据 GNU 通用公共许可证第 3 版分发，许可全文见 [LICENSE](LICENSE)，SPDX（软件包数据交换）标识为 `GPL-3.0-only`。
- 本项目与 [AsmVsZombies](https://github.com/vector-wlc/AsmVsZombies) 无官方隶属关系；`.pvzt` 紧凑轨道语法设计参考自 [BlueRoseMike/pvztools](https://github.com/BlueRoseMike/pvztools)（MIT 许可，独立实现并扩展）。链接或引用第三方组件时适用各自原始许可，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- 仓库不包含商业游戏本体及任何第三方可执行二进制文件。

# AgentsVsZombies

本项目为基于[AsmVsZombies](https://github.com/vector-wlc/AsmVsZombies)键控框架的脚本写作与编译运行，实现让LLM参与植物大战僵尸生存无尽的工具链与知识库提示词工程。项目名仅致敬，无官方隶属关系。目前还是半成品，欢迎体验并给出建议，暂不建议直接拿来做实际产出。
> [!IMPORTANT]
> - 本项目基本只有根目录README是人类写作，难以避免内容存在漏洞。
> - 目前仅靠本项目无法实现让 AI 自主布置并自迭代做出可无人值守无尽运行的 AvZ 脚本，仅推荐协助代码写作。
> - 项目内知识库整理自社区资料与上游源码，尚未经过绝对、穷尽的真机验证，可能存在边界疏漏，请结合实测核验。
> - ~~这个仓库目前只有一个人开发，所以直接以第一人称介绍。躯什么都不会，躯只会瞎设计再叫AI生成代码。不要骂躯。。。~~

## 项目定位

### 立项背景和动机

随着 LLM 在数学分析、编程上性能的飞跃，本人曾设想能向 LLM 许愿生成精美的阵解，但事实是 LLM 既没有足够的理论知识，也没有充分的游戏理解。与此同时 AvZ 脚本写作本身也不是简单的事，需要反复查参数、查变量、算位置，检测代码也考验编程能力，所以无论是人类自己编写，还是 LLM 介入辅助，都很耗费时间和精力。于是乎本人开始着手开发本项目，建立辅助技术和推理的工具链并完善 LLM 的知识库提示词工程，以充分发挥 LLM 的推理能力。

### 设计理念

LLM 意思是大语言模型，所以它主要适合的是文字推理。基于轨道理论确实可以把 PvZ 的无尽生成模式当成结构化的分析任务，然而目前人类理解游戏的主要途径还是游戏运行渲染的画面流，并且整个游戏还涉及到时间、空间、实体数值以及游戏机制这四个维度的考量，纯靠现成语料无法让 LLM 对游戏有深刻的理解。并且一轮无尽的时间相当长，把录像全部塞给 LLM 会占用大量视觉 token 分散注意力并制造幻觉，昂贵且低效；并且推理的延迟亦表明当前阶段不可能通过操控电脑完成，必须是走「先想清楚再执行」这样的模式。所以本人的实现路径主要是套用 AvZ 的轮子并自行设计了一些辅助的分析工具和抽象模型，设计内容如下：

- 将场地内行进的僵尸抽象为血量块（HP Chunk），用于日志分析算法，精简日志同时可以异常自解释。
- 程序静态分析阵型，评估盲区、车抗、橄抗、IO等级等，代替复杂的空间分离与机制联系。
- 离线IR推理，在实际运行前做轻量推理阵型局面，省去复杂运算。
- 设置知识库检索/查询，和上述几点共同避免了海量的输入 token 挤占上下文和分散模型注意力的问题。
- Harness 工具本质都是让 LLM 写命令行去操作，所以本项目设置了一个集成以上功能的 CLI。另外也借用了 PvZ Toolkit 的部分代码做内存修改，帮助一键初始化游戏，免去了一切操作游戏的麻烦。
- 现有脚本一般不具备无人值守运行的能力，补充少量零宏头文件原语库，减少 AI 手写易错协程。

~~现在 AI 发展日新月异，读视频流比人类还快的那一天也指日可待了，不过真到那时候计算工具可能也有用，但是还是不妨期待那时候还有人玩PvZ无尽吧。~~

### 运行架构
基于上述理念设计的架构如图所示：

![全局工作流](docs/assets/overview.svg)
![主要程序架构](docs/assets/architecture-layers.svg)

## 快速上手

本项目依赖**两大核心环境**：一是**本机基础环境**（离线查表与分析仅需 Python 3.11+；真机跑局另需 PvZ `1.0.0.1051 EN` 英文原版、32 位 `llvm-mingw` 工具链以及前置框架 `AsmVsZombies`），二是**现成的编程 Agent 程序**（例如 `Codex`、`Claude Code`、`Antigravity`、`Cursor` 等，用来加载仓库提供的 Skills 与调用命令行）。暂未确定其他游戏版本的兼容性。~~懒得搞就叫 AI 帮你搞吧，反正这个项目就是用 AI 的~~

1. **准备两大基础环境**：
   - **本机基础环境**：先安装 **Python 3.11 及以上版本**；如需编译与真机跑局，还需下载配置 **32 位 `llvm-mingw` 工具链**（须包含 `bin/i686-w64-mingw32-clang++.exe`，仅 64 位的 MinGW 无法编译 32 位 DLL），将 Python 与 `llvm-mingw` 的 `bin` 目录加入 `PATH`，确认 `python --version` 与 32 位编译器均可正常执行，并自行准备 PvZ `1.0.0.1051 EN` 英文原版（推荐无空格、无中文路径）。
   - **编程 Agent 环境**：准备好顺手的编程 Agent 或 IDE（`Codex`、`Claude Code`、`Antigravity`、`Cursor` 等均可）。

2. **获取仓库**：
   - 在 GitHub 页面上方点击绿色的 `Code` 下拉框，再点击 `Download Zip`，解压到合适的位置（推荐无中文、无空格路径）；
   - 如果安装了 Git，直接用命令行克隆：

   ```powershell
   git clone https://github.com/AoyamaKiu/AgentsVsZombies.git
   ```

3. **安装命令行工具**：在仓库根目录执行以下命令，安装完成后终端全局可用 `avz-agent`（别名 `agents-vs-zombies`）。

   ```powershell
   cd '仓库位置'
   pip install --no-build-isolation --no-deps -e .
   ```

4. **离线快速体验**（可选，无需游戏与 AvZ）：输入以下命令简单体验查表、计算、阵型体检和计划转换功能。

   ```powershell
   # 简单的查询、计算和引导
   avz-agent help
   avz-agent brief
   avz-agent ref giga 玉米炮 曾哥 -f hp avz
   avz-agent calc hp-chunk 红眼 550 --aim 8.2 --ash 1

   # 编解码和转换功能（生成的文件会落在当前终端目录，体验完自行清理即可）
   $code = avz-agent lineup encode "0,2c 2 3 1 0 0,2a 3 7 1 0 0,10 3 7 0 0 0"
   avz-agent analyze $code
   avz-agent check-plan examples/pe10.pvzt --pressure auto --jitter-cs 2
   avz-agent check-plan examples/pe10.pvzt --waves 9,19,20
   avz-agent gen-script examples/pe10.pvzt --output demo_pe10.cpp
   avz-agent check-script demo_pe10.cpp --no-compile
   ```

5. **下载 AvZ2 必要前置并配置真机环境**：本项目编译和跑局直接依赖键控框架 [AsmVsZombies](https://github.com/vector-wlc/AsmVsZombies)（AvZ2）与 [PvZ Toolkit](https://github.com/lmintlcx/pvztoolkit)的内存修改方式。在仓库根目录用内置命令一键浅克隆至 `external/`（若未安装 Git，也可从 GitHub 手动下载源码解压到 `external/AsmVsZombies` 与 `external/pvztoolkit`），再配置 `config/local.toml`：

   ```powershell
   # 1) 一键下载必要前置（AsmVsZombies 与 pvztoolkit）
   avz-agent deps sync --profile runtime

   # 2) 复制本机路径模板（其实就是复制文件删掉文件名里的 example 再打开，不想用命令行也行）
   Copy-Item config/local.example.toml config/local.toml

   # 3) 打开 config/local.toml 填好 game_dir 和 llvm_mingw_dir，然后用这条命令检查是否完备
   avz-agent doctor
   ```

   自检通过后可以先试着自己跑一局 PE 24 炮，未来让 LLM 跑局也是差不多的命令：

   ```powershell
   cd '仓库位置'
   avz-agent run --script scripts/pe24_pure.cpp `
     --lineup "LI43bJyUlNTYBS00RdPXWnxsNHHS3FlXRbJUVHQGQ8pW" `
     --rounds 1 `
     --speed 3 `
     --zombies "0,2,3,4,7,12,14,15,16,17,20,21,22,23,32"
   ```

6. **挂载 Skills 接入编程 Agent**：本仓库没有任何前端设计，为纯后端辅助 LLM 的工具链。在你的编程 Agent（`Codex`、`Claude Code`、`Antigravity`、`Cursor` 等）中按 [skills/README.md](skills/README.md) 挂载仓库提供的三个技能包，按场景自动触发即可开用：
   - **[skills/pvz-endless-theory/](skills/pvz-endless-theory/SKILL.md)**：快速入门无尽游戏理论、低上下文查表、阵型体检与位移/炮飞计算；
   - **[skills/avz2-copilot/](skills/avz2-copilot/SKILL.md)**：编写 `.pvzt` 轨道计划、离线推演、用 `gen-script` 与 `avz_auto` 写纯净 `AvZ2` C++20 脚本及静态检查；
   - **[skills/avz-live-runner/](skills/avz-live-runner/SKILL.md)**：搭建运行环境、初始化工作区、四组合真机压测、`--resume-save` 续档复现与 `battle_report.md` / `hp_chunks.md` 战报复盘。

   目前推荐的用法是在编程 Agent 中让 LLM 基于知识库和推理工具辅助写代码、查数据、跑测试，或者在对话框给出明确的阵型、节奏、特殊处理方法，让它生成能编译（不保证一次过关）的 `.cpp` 脚本再结合战报迭代。

## 文档索引

深入原理、参数规格与模块说明已拆分至对应子文档，可按需查阅：

| 文档路径 | 内容范围 |
| :--- | :--- |
| [docs/design-and-algorithms.md](docs/design-and-algorithms.md) | 静态体检、棋盘推演与血量块诊断的核心模型与算法总览 |
| [docs/algorithms/static-analysis.md](docs/algorithms/static-analysis.md) | 阵型码编解码、几何审计、最坏初相自然输出、近似假设与盲区清单 |
| [docs/algorithms/ir-and-envelope.md](docs/algorithms/ir-and-envelope.md) | 计划中间表示（IR）、闭式解析包络公式、近似假设与盲区清单 |
| [docs/algorithms/hp-chunk-diagnostics.md](docs/algorithms/hp-chunk-diagnostics.md) | 血量块聚类与折叠算法、经验诊断阈值及已知盲区清单 |
| [docs/architecture.md](docs/architecture.md) | 六层 Python 包架构、目录职责与接口边界 |
| [docs/avz-auto-guide.md](docs/avz-auto-guide.md) | `avz_auto` 零宏 C++20 策略原语手册（智能收尾、安全种植、垫材与修补） |
| [docs/cli-query-guide.md](docs/cli-query-guide.md) | Agent 面向的 `brief` / `ref` / `calc` / `avz` 查询与计算命令指南 |
| [docs/pvzt-guide.md](docs/pvzt-guide.md) | `.pvzt` 紧凑轨道编写指南、常用节奏模板与易错项速查 |
| [docs/check-plan.md](docs/check-plan.md) | `check-plan` 离线计划推演、格式转换与原生骨架代码生成规范 |
| [docs/knowledge/00-glossary.md](docs/knowledge/00-glossary.md) | 中英术语、`.pvzt`/IR 词法与 `AvZ2` 符号四向对照词典 |
| [docs/knowledge/README.md](docs/knowledge/README.md) | 生存无尽知识手册总索引与经典阵型剖析入口 |
| [workspaces/README.md](workspaces/README.md) | 策略工作区目录结构、采样规则与复盘流程 |
| [cpp/README.md](cpp/README.md) | 增量测试脚手架、注入器、`avz_auto` 扩展与底层内存接口说明 |
| [scripts/README.md](scripts/README.md) | 演示用纯净 `AvZ2` C++20 策略脚本说明 |
| [data/README.md](data/README.md) | 预制高轮次空场地存档用途与使用约束 |
| [skills/README.md](skills/README.md) | 跨编程智能体的理论入门、脚本写作与真机运行三项技能安装指南 |

## 许可与致谢

- 版权所有 (C) 2026 AgentsVsZombies contributors。本程序依据 GNU 通用公共许可证第 3 版分发，许可全文见 [LICENSE](LICENSE)，SPDX（软件包数据交换）标识为 `GPL-3.0-only`。
- 本仓库的开发直接以[AsmVsZombies](https://github.com/vector-wlc/AsmVsZombies)为底座。部分代码实现借用了[PvZ Toolkit](https://github.com/lmintlcx/pvztoolkit)，另外数值与语料学习参考了[AvZScript](https://github.com/qrmd0/AvZScript)、[PlantsVsZombies-decompilation](https://github.com/ruslan831/PlantsVsZombies-decompilation)、[PVZ 中文 Wiki](https://wiki.pvz1.com/) ，另外`.pvzt` 紧凑轨道语法设计参考自 [BlueRoseMike/pvztools](https://github.com/BlueRoseMike/pvztools)，并未直接引用其代码。在此向先驱贡献者表达敬意与感谢。链接或引用第三方组件时适用各自原始许可，详见[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- 仓库不包含商业游戏本体及任何第三方可执行二进制文件。

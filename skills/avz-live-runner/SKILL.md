---
name: avz-live-runner
description: >-
  Guides setup, workspace initialization, live PvZ Survival Endless test runs,
  rolling wave checkpoints, `--resume-save` replay, and post-mortem battle
  report / HP Chunk diagnostics using AgentsVsZombies (`avz-agent`). Use when
  the user asks to configure `local.toml`, sync `AsmVsZombies`/`pvztoolkit`
  dependencies, run `doctor`, create a workspace, execute `avz-agent run`,
  stress-test 00/0G/G0/GG zombie combinations, resume from a `.dat` checkpoint,
  or diagnose a loss via `battle_report.md` and `hp_chunks.md`.
---

# 真机运行环境配置与战报复盘技能

本技能用于指导编程智能体完成 **AgentsVsZombies** 的本地运行环境搭建、上游依赖拉取、策略工作区管理、真机跑局压测、`--resume-save` 快照续档复现以及基于 `battle_report.md` 与 `hp_chunks.md` 的故障归因。全篇命令默认在仓库根目录使用 PowerShell（`pwsh`）执行。

## 一、本地运行环境搭建与自检

真机运行依赖三项外部环境（Python 3.11+、32 位 `llvm-mingw` 工具链、PvZ `1.0.0.1051 EN` 英文原版）以及两项上游开源仓库（`AsmVsZombies` 与 `pvztoolkit`）。首次配置严格按以下顺序执行：

```powershell
# 1. 以可编辑模式安装 CLI（安装后全局可用 avz-agent）
pip install --no-build-isolation --no-deps -e .

# 2. 拉取必要运行前置：AsmVsZombies（AvZ2 键控框架）与 pvztoolkit
avz-agent deps sync --profile runtime

# 3. 创建本机路径配置文件（已被 Git 忽略）
Copy-Item config/local.example.toml config/local.toml
# 编辑 config/local.toml，至少填写 game_dir（英文原版目录）与 llvm_mingw_dir（32 位工具链根目录）

# 4. 全项环境自检
avz-agent doctor
```

**关键红线与排错口径**：

- `llvm_mingw_dir` 必须指向包含 `bin/i686-w64-mingw32-clang++.exe` 的 32 位 `llvm-mingw` 工具链；仅支持 64 位的 GCC 发行版无法编译 32 位 `AvZ2` DLL。
- `game_dir` 必须为 PvZ `1.0.0.1051 EN` 英文原版目录，且位于仓库外、路径不含空格。
- 若本机无 Git 或网络受限，可手工从 GitHub 下载 `AsmVsZombies` 与 `pvztoolkit` 源码解压至 `external/AsmVsZombies` 与 `external/pvztoolkit` 后执行 `avz-agent deps status` 与 `avz-agent doctor` 核验。
- 严禁将 `config/local.toml`、商业游戏本体或 `.dll`/`.exe`/`.a` 二进制提交进 Git。

## 二、工作区初始化与统一运行配置

开展单阵型多轮调优与压测时，优先使用独立工作区归档产物（详见 `workspaces/README.md`）：

```powershell
# 创建工作区（自动生成 workspace.toml、空 script.cpp 与含静态体检结果的 report.md）
avz-agent init-workspace <name> --lineup <LINEUP_CODE> --rounds 3 --speed 3

# 仅生成 run_config.json 验证配置解析，不编译也不启动游戏
avz-agent run --workspace workspaces/<name> --dry-run

# 启动真机跑局并开启事故截图
avz-agent run --workspace workspaces/<name> --capture-incidents --max-incidents 5
```

推荐使用 `--run-config <PATH>`（兼容 `.toml` 与 `.json`，参考 `config/run.example.toml`）固化压测矩阵，避免反复拼写超长命令行：

- **覆盖优先级**：CLI 显式参数 > `--run-config` 文件 > `workspace.toml` > 内置默认值。
- **跨轮炮冷却**。普通首轮清零预备态炮的正倒计时，等待引擎完成装填。后续轮默认继承，`--reset-cobs-each-round` 与 `--no-reset-cobs-each-round` 可显式覆盖配置。仅开启 `reset_lineup_each_round` 时保留新炮原生冷却。复盘时核对 `round_start` 的 `cobs_reset_executed`、`cobs_reset`、`cobs_reset_skipped` 和 `cobs_reset_reason`，区分未执行与执行后无改动。
- **相对路径解析**：配置文件中的 `script`、`workspace`、`resume_save` 与 `sampling_rules` 相对该配置文件所在目录解析。
- **倍速红线**：真机倍速推荐 **`3` 至 `5`**（最终验收建议 `3.0`）；**禁止使用 `8`**，高倍速易引发帧调度与状态同步抖动。

## 三、四组合出怪压测矩阵

无尽脚本稳定性验收应覆盖四档双巨人组合（以 `--zombies` 传入僵尸类型 ID，配合 `zombie_mode = "average"`）：

| 组合代号 | 含义 | 说明与用途 |
| :--- | :--- | :--- |
| `00` | 无红眼、无白眼 | 检验轻压早刷风险、冰车碾压、舞王/伴舞收尾与防误透支炮表 |
| `0G` | 无红眼、有白眼 | 检验白眼投小鬼窗口、中压炮表复用与冰控衔接 |
| `G0` | 有红眼、无白眼 | 检验高血量红眼 4 灰输出、小鬼拦截与 `w9`/`w19` 存冰收支 |
| `GG` | 有红眼、有白眼 | 检验满压综合承载、跨波残红眼与多轮结转稳定性 |

快速单局独立运行示例（无需先建工作区）：

```powershell
avz-agent run --script scripts/pe24_pure.cpp `
  --lineup "LI43bJyUlNTYBS00RdPXWnxsNHHS3FlXRbJUVHQGQ8pW" `
  --rounds 1 --speed 3 `
  --zombies "0,2,3,4,7,12,14,15,16,17,20,21,22,23,32"
```

> [!NOTE]
> `run` 默认开启**核心损坏早停**（`fail_on_core_loss = true`，自动监控阵型中全部紫卡本体，玉米炮右半格自动归一至左侧炮尾格）与**战败归档滚动快照**（`checkpoint_mode = "on_loss"`，`checkpoint_window = 5`）。

## 四、滚动快照与 `--resume-save` 秒级复现

调试后半程波次（如 `w9`、`w14`、`w18`–`w20`）时，优先利用滚动存档跳过前序波次：

```powershell
# 1. 强制每次都归档最近 5 波快照
avz-agent run --workspace workspaces/<name> --checkpoint-mode always --checkpoint-window 5

# 2. 直接复现战报末尾给出的快照命令，或显式指定 --resume-save
avz-agent run --run-config workspaces/<name>/run_00.toml `
  --resume-save workspaces/<name>/runs/<ts>/checkpoints/r1_w9.dat
```

**续档选点与脚本要求**：

- **复现正时刻操作与收尾**：选用第 `W` 波快照（该波已刷出僵尸分布固定）。
- **复现负时刻预判与跨波衔接**：选用第 `W-1` 或 `W-2` 波快照，确保完整经过第 `W` 波的负时刻窗口。
- **脚本初始化约束**：`AvZ2` 会跳过早于续档波次的时间连接。`aCobManager.AutoSetList()` / `SetList(...)` 与 `aIceFiller.Start(...)` 必须置于 `AScript()` 顶层（或判断 `ANowWave() > 1` 立即启动），不可仅写在 `ATime(1, -599)` 内。
- **续档现场保护**。全会话禁止重铺与重置炮冷却，冲突配置会触发警告，原因码为 `resume_save`。首轮另保留存档的初始阳光、卡槽冷却和出怪，第二轮起恢复按配置注怪。

## 五、战报与血量块（HP Chunk）复盘铁律

每次真机运行结束（胜利、战败或超时）都会在 `runs/<YYYYMMDD_HHMMSS>/` 下归档完整现场：

- `battle_report.md`：中文战报总览（各轮概况、异常短波速览、事故前 3 帧轨迹、最小前线净距与 **`hp_chunks.md` 精确行号索引 `L{start}-L{end}`**）。
- `hp_chunks.md`：逐检查点生效前/后血量块聚簇明细。
- `incidents/*.png`：事故瞬间截图（开启 `--capture-incidents` 时生成）。
- `telemetry.jsonl`：原始事件流，可用 `avz-agent diagnose` 离线重跑过滤规则：
  ```powershell
  avz-agent diagnose runs/<ts>/telemetry.jsonl --lineup <LINEUP_CODE> --chunks --no-filter
  ```

**严禁跳过证据凭感觉改脚本**，复盘必须遵循以下闭环：

1. **先读 `battle_report.md`**：锁定首次受损/战败波次、攻击者、异常短波、前 3 帧轨迹以及标注的 `hp_chunks.md` 行号区间。
2. **按行号区间精读 `hp_chunks.md`**：直接按 `L{start}-L{end}` 读取事故波的生效前/后血量块，核实是漏炸、早刷、落点偏移、炮冷赤字还是收尾拒发；必要时查看 `incidents/*.png`。
3. **区分脚本问题与工具链缺陷**：
   - **脚本策略问题**：按 L0（节奏/炮表守恒）→ L1（时序/落点微调）→ L2（特波分支）→ L3（动态兜底）由低到高归因，交由 **`avz2-copilot`**（`skills/avz2-copilot/SKILL.md`）修改脚本并通过 `check-script` 后重跑验证。
   - **工具链或原语缺陷**（如 `avz_auto`、`diagnose`、底座注入、续档异常）：立即保留当前 `runs/<ts>/` 完整现场与复现命令，暂停继续消耗跑局次数，向用户汇报根因与复现入口。
4. **实验沉淀**：每次关键结论简明记录至工作区 `report.md`，避免重复试错。

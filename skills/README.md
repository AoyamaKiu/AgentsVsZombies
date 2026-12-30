# Agent 技能目录

本目录存放 **AgentsVsZombies** 面向多种编程智能体与 IDE（集成开发环境）的开源技能包。三项技能按职责拆分、按需自动触发，覆盖「理论速通 → 脚本写作 → 真机跑局与复盘」完整闭环：

| 技能目录 | 定位 | 适用场景与核心命令 |
| :--- | :--- | :--- |
| [`pvz-endless-theory/SKILL.md`](pvz-endless-theory/SKILL.md) | 理论速通与机制检索 | 生存无尽机制问答、实体与常量查表、阵型码体检及轨迹/炮飞计算（`brief`、`ref`、`ref --doc`、`calc`、`analyze`） |
| [`avz2-copilot/SKILL.md`](avz2-copilot/SKILL.md) | 脚本写作与静态门禁 | `.pvzt` 轨道计划编排、`check-plan` 离线推演、`gen-script` 与 `avz_auto` 零宏原语编写纯净 `AvZ2` C++20 脚本及 `check-script` 校验 |
| [`avz-live-runner/SKILL.md`](avz-live-runner/SKILL.md) | 运行环境与战报复盘 | `deps sync` / `local.toml` / `doctor` 环境搭建、工作区初始化、四组合真机压测、`--resume-save` 快照续档及 `battle_report.md` / `hp_chunks.md` 诊断归因 |

## 前置准备

在任意编程智能体中启用上述技能前，先在仓库根目录完成基础安装（离线使用仅需第 1 步；真机运行需全部 3 步）：

1. 安装 Python 3.11+，并以可编辑模式安装本项目（完成后全局可用 `avz-agent`，等同 `python -m agents_vs_zombies`）：

   ```powershell
   pip install --no-build-isolation --no-deps -e .
   ```

2. 拉取运行必需的上游开源依赖 `AsmVsZombies`（`AvZ2` 键控框架）与 `pvztoolkit` 至 `external/`：

   ```powershell
   avz-agent deps sync --profile runtime
   ```

3. 从 `config/local.example.toml` 复制生成 `config/local.toml`，按注释填写本机 PvZ `1.0.0.1051 EN` 游戏目录与 32 位 `llvm-mingw` 工具链路径后执行自检：

   ```powershell
   Copy-Item config/local.example.toml config/local.toml
   avz-agent doctor
   ```

## 跨编程智能体接入方式

建议将 `skills/` 下的三个子目录（`pvz-endless-theory`、`avz2-copilot`、`avz-live-runner`）一并复制或符号链接至目标工具的技能发现目录，由智能体按任务描述自动按需加载：

| 编程智能体 / IDE | 接入方式 | 触发说明 |
| :--- | :--- | :--- |
| Antigravity | 将三个技能目录复制或链接至用户级 `~/.gemini/antigravity/skills/` 或工作区 `.agents/skills/` | 按各技能 `description` 在理论查询、脚本编写或真机跑局时自动触发 |
| Codex | 将三个技能目录复制或链接至用户级 `~/.codex/skills/` 或仓库级 `.agents/skills/` | 任务涉及无尽机制、`AvZ2` 脚本或 `avz-agent run` 压测时自动发现并加载 |
| Claude Code | 将三个技能目录复制或链接至用户级 `~/.claude/skills/` 或仓库级 `.claude/skills/` | 通过技能描述自动路由，亦可直接引用对应 `SKILL.md` |
| Cursor | 在 `.cursor/rules/` 下为三项技能分别建立 `.mdc` 规则，或在对话中按需 `@skills/<name>/SKILL.md` | 编辑 `*.pvzt`、`scripts/*.cpp` 或排查 `battle_report.md` 时按需生效 |

> [!NOTE]
> 上述目录均使用相对路径与常见默认约定。具体技能发现路径可能随各编程智能体版本调整，以对应工具官方文档为准。

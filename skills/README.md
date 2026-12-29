# Agent 技能目录

本目录存放 **AgentsVsZombies** 面向多种 IDE（集成开发环境）与编程智能体的开源技能包。当前提供：

- [`avz2-copilot/SKILL.md`](avz2-copilot/SKILL.md)：辅助人类完成 `.pvzt` 轨道计划编排、先大后小推演（摘要与分波血量块）、`gen-script` 原生 `AvZ2` C++20 骨架生成、静态与编译校验及真机跑局，严格遵循「人类主导设计、智能体协同落实」边界与五步协作流。

## 前置准备

在任意 IDE 中启用技能前，先在仓库根目录完成基础环境准备：

1. 安装 Python 3.11+，并以可编辑模式安装本项目（或运行时设置 `PYTHONPATH=src`）：

   ```powershell
   pip install -e .
   ```

2. 若需执行 `check-script` 的 32 位语法检查或 `run` 真机测试，从 `config/local.example.toml` 复制生成 `config/local.toml`，按注释填写本机编译器与游戏路径后自检：

   ```powershell
   python -m agents_vs_zombies doctor
   ```

3. 若需核验 `AvZ2` 头文件签名，执行 `python -m agents_vs_zombies deps sync --profile runtime` 拉取外部上游依赖至 `external/`。

## 跨 IDE 安装方式

| 工具 | 接入方式 | 触发说明 |
| :--- | :--- | :--- |
| Antigravity | 将 `skills/avz2-copilot` 目录复制或链接至用户级技能目录（例如 `~/.gemini/antigravity/skills/avz2-copilot`）或工作区 `.agents/skills/avz2-copilot` | 在本项目内讨论 `AvZ2` 脚本编写、校验或压测时自动按 `description` 触发 |
| Cursor | 在工作区创建规则文件（`.cursor/rules/avz2-copilot.mdc`），引用或粘贴 `skills/avz2-copilot/SKILL.md` 正文，或在对话中直接 `@skills/avz2-copilot/SKILL.md` | 打开本仓库编辑 `scripts/*.cpp` 或 `*.pvzt`/`plan.json` 时生效 |
| Claude Code | 将 `skills/avz2-copilot` 复制或链接至用户级 `~/.claude/skills/avz2-copilot` 或仓库级 `.claude/skills/avz2-copilot` | 通过技能描述自动触发，亦可直接引用 `SKILL.md` |
| Codex | 将 `skills/avz2-copilot` 复制或链接至用户级 `~/.codex/skills/avz2-copilot` 或仓库级 `.agents/skills/avz2-copilot` | 在任务涉及 `AvZ2` 脚本、`check-plan` 或 `check-script` 时自动发现并加载 |

> [!NOTE]
> 上述目录均使用相对路径与常见默认约定。具体技能发现路径可能随各工具版本调整，以对应工具官方文档为准。

# 策略工作区

每个阵型或实验使用一个本地子目录。Git 仅跟踪本说明，忽略各工作区。工作区名称可以包含中文。文本统一使用 UTF-8。

## 目录结构

```text
workspaces/<name>/
├── workspace.toml
├── plan.pvzt
├── script.cpp
├── report.md
└── runs/
    └── YYYYMMDD_HHMMSS/
        ├── run_config.json
        ├── telemetry.jsonl
        ├── battle_report.md
        ├── hp_chunks.md
        └── incidents/
```

| 文件 | 用途 |
| --- | --- |
| `workspace.toml` | `name` 为实验名，`lineup` 为阵型码或明文，`scene` 与阵型一致。默认 `rounds = 3`、`speed = 3.0` |
| `plan.pvzt` / `plan.json` | 可选的[效果轴计划](../docs/pvzt-guide.md)，推荐紧凑 `.pvzt` 格式，可先 `check-plan` 再用 `gen-script` 生成 `script.cpp` 骨架 |
| `script.cpp` | 初始化生成纯 AvZ2 的空 `AScript()`。实跑前补充选卡和策略 |
| `report.md` | 初始内容为 `analyze` 阵型体检结果，供后续记录实验结论。归档时保留人工修改 |
| `runs/*/run_config.json` | 本次实际配置，含命令行覆盖项和采样规则 |
| `runs/*/telemetry.jsonl` | [脚手架原始事件流](../cpp/README.md)，保留异常退出时的末行 |
| `runs/*/battle_report.md` | 中文战报，包含各轮概况、异常、疑似漏炸和最小前线净距 |
| `runs/*/hp_chunks.md` | 逐检查点血量块，旧日志同株连续受损按 50 cs 折叠，保留末次快照 |
| `runs/*/incidents/` | 可选事故截图，优先使用 PNG。转换失败时保留 BMP |

## 操作流程

安装工具后，终端可直接使用 `avz-agent`（等同 `python -m agents_vs_zombies`）。`run` 默认按轮数和倍速估算总时限，按倍速估算静默时限。`--timeout` 和 `--idle-timeout` 分别以秒覆盖这两项，设为 0 可独立关闭。中断后仍归档已接收记录，退出码为 130。

```powershell
$code = avz-agent lineup encode "0,2c 2 3 1 0 0"
avz-agent init-workspace demo --lineup $code
avz-agent run --workspace workspaces/demo --dry-run
# 补全 script.cpp 并配置运行环境后执行
avz-agent run --workspace workspaces/demo --capture-incidents --max-incidents 3
$run = Get-ChildItem workspaces/demo/runs -Directory | Sort-Object LastWriteTime | Select-Object -Last 1
avz-agent diagnose "$run/telemetry.jsonl" --lineup $code --json --output "$run/details.json"
```

初始化拒绝覆盖同名目录。运行时显式传入的 `--script`、`--lineup`、`--rounds` 和 `--speed` 优先。编译、遥测和截图使用纯 ASCII 缓存路径。实跑结束后按本地时间归档，同秒重名时追加序号。胜利、战败、超时和进程退出均生成战报。`--dry-run` 仅生成配置。

## 采样与判读

`--sampling-rules` 读取 JSON 对象，内容直接对应 `run_config.json` 的 `sampling_rules`。命令行截图选项覆盖同名字段。截图目录按会话隔离。`--no-avz-logger` 关闭脚手架对 AvZ 内部日志的接管。

```json
{
  "merge_window_cs": 5,
  "damage_merge_window_cs": 50,
  "extra_probes": [{"wave": 10, "rel_t": 450, "label": "检查落点"}],
  "compound_ops": [{"label": "PD", "round_index": 1, "op_ids": [1, 2]}],
  "diagnostics": {
    "enabled": true,
    "density_threshold": 15,
    "use_default_blacklist": true,
    "extra_blacklist": [],
    "unblacklist": [],
    "auto_rear_blacklist": true,
    "auto_firezone_filter": true,
    "frontline_safety_px": 80
  }
}
```

### 配置项与参数开关

| 项或开关 | 类型 | 必填 | 说明 |
| --- | --- | :---: | --- |
| `merge_window_cs` | 整数 | 否 | 操作生效快照的合并窗口，默认 5 cs |
| `damage_merge_window_cs` | 整数 | 否 | 同株连续受损的折叠窗口，默认 50 cs；回血、移除或轮末立即结算 |
| `extra_probes` | 数组 | 否 | 额外帧内探测点，指定波号、相对时刻与标签 |
| `compound_ops` | 数组 | 否 | 复合操作归并窗口；省略 `round_index` 时逐轮匹配 |
| `diagnostics.enabled` | 布尔 | 否 | 是否启用诊断过滤，默认 `true` |
| `diagnostics.density_threshold` | 整数 | 否 | 默认黑名单启用的存活总数阈值，默认 `15` |
| `diagnostics.use_default_blacklist` | 布尔 | 否 | 是否启用默认杂兵黑名单，默认 `true` |
| `diagnostics.extra_blacklist` | 数组 | 否 | 手动黑名单，支持混用整数 ID 与中文名（如 `[17, "小鬼"]`） |
| `diagnostics.unblacklist` | 数组 | 否 | 手动豁免名单，优先级高于黑名单 |
| `diagnostics.auto_rear_blacklist` | 布尔 | 否 | 结合静态后场审计自动过滤全覆盖后场威胁（需 `--lineup`） |
| `diagnostics.auto_firezone_filter` | 布尔 | 否 | 启用火力区炮灰过滤（需 `--lineup`） |
| `diagnostics.frontline_safety_px` | 整数 | 否 | 贴脸安全阀保护距离，默认 `80` px |
| `--chunks` | 开关 | 否 | 展示逐帧血量块及排除原因；默认读取同目录 `run_config.json` 中的 `sampling_rules.diagnostics` |
| `--filter-config` | 路径/JSON | 否 | 传入 `diagnostics` 对象或 JSON 文件路径，整体覆盖归档配置 |
| `--no-filter` | 开关 | 否 | 禁用全部排除规则，保留所有存活僵尸 |
| `--lineup` | 字符串 | 否 | 启用后场覆盖、火力区估算与核心前沿净距计算 |

### 判读要点

血量块聚类阈值、排除法则、贴脸安全阀、濒死排头门禁及前线警报算法口径，统一参见 [算法设计与核心模型说明](../docs/design-and-algorithms.md)。

- **复合操作窗口**：`diagnose` 自动读取 `compound_ops` 归并同期生效操作，另列首个生效前至最后生效后的净变化（不与单次结果相加，窗口内其他伤害也会计入）。
- **状态去向追踪**：JSON 中的 `transitions` 保留全部原群成员。非负下标为展示块，`-1` 表示该帧排除，`null` 表示已消失。原群净减按完整对象编号核对，缺帧时净减未知。
- **有效血量与前线净距**：有效血量按本体加一类防具统计，二类盾单列。前线净距基于原始未过滤快照，排除矿工、小鬼、蹦极与飞行/爆球气球（落地后恢复）；低空飞行气球单独警报。
- **阳光与刷新提醒**：阳光变化取每轮首末有效样本之差。波前时长不计为异常，后续超时刷新或波长达到 [普通波超时区间下限](../docs/knowledge/02-spawning-refresh-and-board.md) 时提示复查。

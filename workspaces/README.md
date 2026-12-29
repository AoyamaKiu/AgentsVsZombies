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

`run` 默认按轮数和倍速估算总时限，按倍速估算静默时限。`--timeout` 和 `--idle-timeout` 分别以秒覆盖这两项，设为 0 可独立关闭。中断后仍归档已接收记录，退出码为 130。

```powershell
$code = python -m agents_vs_zombies lineup encode "0,2c 2 3 1 0 0"
python -m agents_vs_zombies init-workspace demo --lineup $code
python -m agents_vs_zombies run --workspace workspaces/demo --dry-run
# 补全 script.cpp 并配置运行环境后执行
python -m agents_vs_zombies run --workspace workspaces/demo --capture-incidents --max-incidents 3
$run = Get-ChildItem workspaces/demo/runs -Directory | Sort-Object LastWriteTime | Select-Object -Last 1
python -m agents_vs_zombies diagnose "$run/telemetry.jsonl" --lineup $code --json --output "$run/details.json"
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

`merge_window_cs` 默认 5 cs，仅合并操作生效快照。`damage_merge_window_cs` 默认 50 cs，为非负整数。同株相邻扣血间隔不超过该值时累计伤害，回血、移除或轮末立即结算。

- `diagnose` 自动读取同目录配置中的 `compound_ops`。省略 `round_index` 时逐轮匹配。按轮号和快照号合并同期生效操作，联合快照只记一次。复合窗口另列首个生效前至最后生效后的净变化，不与单次结果相加。窗口内的其他伤害也会计入。
- `diagnose --chunks` 展示逐帧血量块及排除原因。默认读取同目录 `run_config.json` 中的 `sampling_rules.diagnostics`。`--filter-config` 可传入上面的 `diagnostics` 对象或其 JSON 文件路径，整体覆盖归档配置。`--no-filter` 保留所有存活僵尸。
- 默认黑名单在原始存活数达到 15 时排除普通、旗帜、路障、读报和鸭子救生圈。手动名单和自动规则独立于密度。`extra_blacklist` 与 `unblacklist` 支持混用整数 ID 和中文名，如 `[17, "小鬼"]`。豁免优先。提供 `--lineup` 后启用后场覆盖与分段火力估算。啃食者和距离固定核心前沿不超过 80 px 的常规地面僵尸始终保留。
- 同路、同兵种、同出生波先按位置分团再按有效血量分块。1 至 3 只的排头块只有在最高有效血量为正、未超过块内最大有效血量上限的 35%，且自然输出足以收尾时，才视为濒死。IO 为 0 时只计剩余路程的估算伤害。IO 至少为 1 时，对有移速数据的常规地面僵尸，取剩余估算伤害与 `200 × IO` 的较大值作为收尾预算。这些阈值仅用于诊断。
- 濒死排头触发安全阀时单列并标记「濒死排头」。其余濒死排头仅在最高有效血量不超过后方最近主力块（至少 4 只）的最低有效血量时并入该块。
- 有效血量按本体加一类防具统计，二类盾单列。旧快照中的合计护具全部按一类处理。原群净减按完整对象编号核对，消失者按剩余血量归零处理，新生者单列。缺帧时净减未知。高血量小群仅提示疑似漏炸。
- JSON 中的 `transitions` 保留全部原群成员。非负编号对应展示块下标，`-1` 表示该帧被排除，`null` 表示已消失。
- 前线净距使用过滤前的原始快照，以 `--lineup` 的固定核心植物受击矩形右缘为基准，排除矿工、小鬼、蹦极和飞行或爆球中的气球。气球落地后恢复计入。缺阵型、核心或常规僵尸时省略对应净距。仍在飞行且 x < 240 px 的气球单独提示。
- 阳光变化取每轮首末有效样本之差。波前时长不计为异常，后续超时刷新或波长达到 [普通波超时区间下限](../docs/knowledge/02-spawning-refresh-and-board.md) 时提示复查。

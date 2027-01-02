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
        ├── checkpoints/
        │   ├── manifest.json
        │   └── r1_w14.dat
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
| `runs/*/checkpoints/` | 按轮、波排序的存档与清单。清单记录文件名、轮次、波号、游戏时钟、阳光、炮数与字节数 |

## 操作流程

安装工具后，终端可直接使用 `avz-agent`（等同 `python -m agents_vs_zombies`）。`run` 默认按轮数和倍速估算总时限，按倍速估算静默时限。`--timeout` 和 `--idle-timeout` 分别以秒覆盖这两项，设为 0 可独立关闭。中断后仍归档已接收记录，退出码为 130。

```powershell
$code = avz-agent lineup encode "0,2c 2 3 1 0 0"
avz-agent init-workspace demo --lineup $code
avz-agent run --workspace workspaces/demo --dry-run
# 补全 script.cpp 并配置运行环境后执行
avz-agent run --workspace workspaces/demo --capture-incidents --max-incidents 3
# 使用统一运行配置文件避免超长命令行
avz-agent run --run-config config/run.example.toml --dry-run
$run = Get-ChildItem workspaces/demo/runs -Directory | Sort-Object LastWriteTime | Select-Object -Last 1
avz-agent diagnose "$run/telemetry.jsonl" --lineup $code --json --output "$run/details.json"
```

初始化拒绝覆盖同名目录。编译、遥测和截图使用纯 ASCII 缓存路径。实跑结束后按本地时间归档，同秒重名时追加序号。胜利、战败、超时和进程退出均生成战报。`--dry-run` 仅生成配置。

## 统一运行配置

`avz-agent run` 支持 `--run-config <PATH>`（兼容 `.toml` 与 `.json`），同时允许在 `workspace.toml` 中编写同名运行参数。完整模板见 [config/run.example.toml](../config/run.example.toml)。

参数覆盖顺序从高到低为：CLI 显式参数 > `--run-config` 文件 > `workspace.toml` > 内置默认值。配置文件中的 `script`、`workspace` 与字符串形式的 `sampling_rules` 若为相对路径，均相对该配置文件所在目录解析。

| 参数名 | 类型 | 必填 | 说明 |
| --- | --- | :---: | --- |
| `workspace` / `script` / `lineup` | 字符串 | 否 | 工作区目录、纯 `AvZ2` 脚本路径与阵型码（无 `workspace` 时需同时提供 `script` 与 `lineup`） |
| `rounds` / `speed` | 整数 / 数值 | 否 | 轮数（默认 `3`）与倍速（独立运行默认 `5.0`，工作区默认 `3.0`） |
| `zombies` / `zombie_mode` | 数组或字符串 / 字符串 | 否 | 指定出怪编号（`0..32`）及分配模式（`average` 或 `internal`） |
| `initial_sun` / `reset_card_cds_on_start` | 整数 / 布尔 | 否 | 仅首轮注入初始阳光（默认 `8000`，负值或 `null` 保留存档原值）与清空存档残留卡槽冷却（默认 `true`） |
| `unlimited_sun` / `auto_collect` / `background_running` | 布尔 | 否 | 无限阳光、自动收集与后台运行补丁开关 |
| `reset_lineup_each_round` / `reset_cobs_each_round` | 布尔 | 否 | 两项默认均为 `false`，分别控制后续轮重铺全阵与清零玉米炮预备倒计时 |
| `capture_avz_logger` / `stage_save` / `launch_if_needed` | 布尔 | 否 | 日志接管、存档投放与自动启动游戏开关 |
| `checkpoint_mode` | 字符串 | 否 | 默认 `on_loss` 仅战败时归档，`always` 有快照即归档，`off` 关闭 |
| `checkpoint_window` | 非负整数 | 否 | 跨轮保留最近 N 波，默认 5，设为 0 关闭 |
| `resume_save` | 路径 | 否 | 与阵型场景匹配的非空 `.dat` 文件，相对路径从配置文件所在目录解析，需开启 `stage_save` |
| `timeout` / `idle_timeout` | 数值 | 否 | 总时限与静默时限（秒）；`0` 表示关闭 |
| `fail_on_core_loss` | 布尔 | 否 | 核心损坏早停总开关，默认 `true` |
| `fail_fast_add` / `fail_fast_remove` | 数组或字符串 | 否 | 1 起坐标增删列表（如 `["2-3", "6-3"]`、`[[2, 3]]` 或 `"2-3,6-3"`） |
| `capture_incidents` / `max_incidents` | 布尔 / 整数 | 否 | 事故截图开关与单次会话截图上限 |
| `sampling_rules` | 表或路径 | 否 | 采样与诊断过滤规则对象，或外部 JSON 文件路径 |

普通首轮由脚手架布阵并清零玉米炮预备倒计时，随后由引擎完成装填动画。第二轮起默认继承炮冷却。`--reset-cobs-each-round` 开启逐轮初始化，`--no-reset-cobs-each-round` 显式关闭，省略时沿用配置。仅开启 `--reset-lineup-each-round` 时，新炮保留原生冷却。控制台与战报按轮显示执行情况、清零数、跳过数和原因，详见[跨轮决策表](../cpp/README.md#玉米炮装填与跨轮继承)。

## 滚动存档与复现

每波首次观测时保存一次快照。窗口设为 `5` 时，第二轮第 3 波可连续保留首轮第 19、20 波与第二轮第 1 至 3 波。战报的「复现快照」小节提供最近一波的 PowerShell 复现命令；独立运行的快照归档于构建目录的 `session/runs/` 下。

```powershell
avz-agent run --workspace workspaces/demo --checkpoint-mode always --checkpoint-window 5
$run = Get-ChildItem workspaces/demo/runs -Directory | Sort-Object LastWriteTime | Select-Object -Last 1
$latest = (Get-Content "$run/checkpoints/manifest.json" -Raw | ConvertFrom-Json)[-1].file
avz-agent run --workspace workspaces/demo --resume-save "$run/checkpoints/$latest"
```

- **快照选点取舍**：选用第 `W` 波快照时，该波已刷出的僵尸分布固定，适合调试正时刻应急操作；选用第 `W-1` 或 `W-2` 波快照时，可完整经过第 `W` 波的负时刻预判窗口。
- **续档脚本初始化**：使用 `--resume-save` 从 `w2` 或后续波次续档时，AvZ2 会[跳过早于续档起点的连接](https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/src/avz_time_queue.cpp#L51-L59)。不要仅在「第 1 波负时刻」的 `AConnect(ATime(1, -599), ...)` 中调用 `aCobManager.AutoSetList()`、`aCobManager.SetList(...)` 或 `aIceFiller.Start(...)`。可在 `AScript()` 顶层的 `ASelectCards(...)` 之后直接初始化。若存冰器需等待[入场后的卡槽索引](https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/src/avz_smart.cpp#L75-L84)，则在 `ANowWave() > 1` 时立即启动，正常开局时再连接到 `ATime(1, -599)`。
- **续档现场保护**。复现投放前首次覆盖槽位会保留 `.bak.orig` 冷备份。当前轮计入 `rounds`，脚手架保留阵型、阳光、卡槽冷却、玉米炮冷却与当前出怪，不覆写现场；倍速、显式开启的无限阳光、自动收集、早停监控与策略脚本照常运行。全会话禁止重铺与重置炮冷却，任一开关开启时会提示冲突。第二轮起恢复按配置注怪。

## 核心损坏早停

`fail_on_core_loss` 默认开启（依赖 `sampling_rules.enabled = true`）。未显式调整时，监控集合自动收集阵型中全部紫卡本体（`SeedType` `40..47`：机枪射手、双子向日葵、忧郁菇、香蒲、冰瓜、吸金磁、地刺王与玉米炮）的 1 起 `(row, col)` 坐标。南瓜壳、空莲叶、花盆及脚本主动铲种不触发早停。

可通过 `--no-fail-on-core-loss` 关闭早停，或通过 `--fail-fast-add` / `--fail-fast-remove` 按坐标增减监控格。若坐标落到玉米炮右半格（炮头），工具链自动归一到左侧炮尾格。触发早停后，战报与 CLI 摘要统一输出「战败：核心损坏早停（wX / Y cs R-C 植物名 原因）」。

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

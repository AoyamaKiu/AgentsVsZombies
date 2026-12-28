# 外部上游仓库引导说明

本目录用于存放本地按需拉取的第三方 C++ 上游仓库。除 `manifest.json` 与本文件外，目录内全部克隆内容均被根目录 `.gitignore` 忽略，**严禁重分发或提交至公开仓库**。

## 仓库清单

| 仓库目录 | 上游地址 | 分组 | 许可协议 | 用途 |
| :--- | :--- | :--- | :--- | :--- |
| `AsmVsZombies` | <https://github.com/vector-wlc/AsmVsZombies> | `runtime` | GPL-3.0 | AvZ2 运行时本体，提供键控执行与完善内存读取接口 |
| `pvztoolkit` | <https://github.com/lmintlcx/pvztoolkit> | `runtime` | GPL-3.0 | 阵型码编解码、预设阵型库与布阵/内存操作参考实现 |
| `AvZScript` | <https://github.com/qrmd0/AvZScript> | `reference` | 未声明许可（保留所有权利） | 社区成熟阵解脚本集，仅作本地学习与模式参考 |
| `PlantsVsZombies-decompilation` | <https://github.com/ruslan831/PlantsVsZombies-decompilation> | `reference` | 许可效力存疑（上游 MIT 模板未填写权利人） | PvZ 反编译源码，用于核验精确机制数值与底层公式 |

## 拉取方式

在仓库根目录执行以下命令（默认使用 `git clone --depth 1` 浅克隆）：

```powershell
# 查看清单与本地状态
avz-agent deps status

# 仅拉取运行与布阵开发所需仓库（AsmVsZombies + pvztoolkit）
avz-agent deps sync --profile runtime

# 拉取全部四个上游仓库（含本地研究参考仓库）
avz-agent deps sync --profile all

# 按名称拉取单个仓库
avz-agent deps sync --only AsmVsZombies pvztoolkit
```

## 致谢与合规边界

感谢上述开源项目与社区作者在 PvZ 自动化、修改器工程、脚本实践及机制逆向领域的长期贡献。`AvZScript` 与 `PlantsVsZombies-decompilation` 仅作为本地研究与核验参考，不随本仓库重分发；涉及 `AsmVsZombies` 与 `pvztoolkit`（GPL-3.0）的集成须遵守 `GPL-3.0-only` 及各自上游许可要求。

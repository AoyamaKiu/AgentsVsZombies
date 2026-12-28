# 演示策略脚本目录

本目录仅保留 2 个用于测试与演示的纯净 `AvZ2` C++20 策略脚本。脚本遵循纯净策略契约，启动、建阵、多轮重载与遥测采集由外部脚手架负责。

## 脚本清单

| 文件 | 对应阵型 | 来源定位 | 主要用途 |
| :--- | :--- | :--- | :--- |
| [pe24_pure.cpp](pe24_pure.cpp) | `[PE] 二十四炮` | 改编自社区 `AvZScript` 的 PE 二十四炮范例 | 验证多轮自动跑局、炮序循环与脚手架闭环 |
| [pe10_classic_pure.cpp](pe10_classic_pure.cpp) | `[PE] 经典十炮` | 由本项目智能体产出的高保守解法 | 演示稳定自动化运行，不保证与社区主流键控打法一致 |

## 使用方式

1. **离线红线检查**：运行以下命令执行静态规则检查，配置 `llvm-mingw` 时自动追加 32 位 Clang 语法检查。

   ```powershell
   avz-agent check-script scripts/pe24_pure.cpp --no-compile
   avz-agent check-script scripts/pe10_classic_pure.cpp
   ```

2. **真机运行演示**：通过 `avz-agent run` 指定对应脚本与阵型码，或复制至策略工作区的 `script.cpp` 中使用。

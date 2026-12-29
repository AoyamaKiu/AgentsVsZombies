# 第三方内容、许可与致谢声明

本仓库的原创源代码、脚本、测试与文档采用根目录 [LICENSE](LICENSE) 中的 GNU General Public License v3.0（SPDX：`GPL-3.0-only`）分发，与所链接的 **AsmVsZombies（AvZ2）** 及参照的 **PvZ Toolkit** 许可一致。仓库引用、关联或引导获取的第三方内容均适用各自原始许可，不随本仓库重分发。

项目名 `AgentsVsZombies` 致敬开源键控框架 [AsmVsZombies](https://github.com/vector-wlc/AsmVsZombies)，与之无官方隶属关系。

## 知识来源与不重分发声明

本项目的机制速查、无尽轨道理论与战术知识体系学习自 **PVZ 中文 Wiki（<https://wiki.pvz1.com/>）及其社区攻略作者**，并对相关上游开源社区长期积累的工程与理论成果表示感谢。

- **不重分发 Wiki 原文**：公开发布版本不包含、不随仓分发 PVZ 中文 Wiki 原始页面文本，仅保留整理后的结构化知识总结与来源致谢。PVZ 中文 Wiki 原始词条主要适用 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)（个别页面以原站声明为准）。
- **不重分发反编译源码**：反编译研究项目仅作为机制事实与常量核验参考，不随仓库打包或重分发。
- **演示脚本改编致谢**：`scripts/pe24_pure.cpp` 改编自社区 **AvZScript** 的 PE 二十四炮范例，仅用于多轮跑局与脚手架闭环验证；特此向原作者与社区维护者致谢。
- **子目录许可**：`cpp/` 增量脚手架与注入器随整仓采用 `GPL-3.0-only`（与根 [LICENSE](LICENSE) 一致，[cpp/LICENSE](cpp/LICENSE) 为副本），仅包含增量胶水代码，不拷贝上游源码。

## 关键机制借鉴与溯源

运行时工具链与离线分析器涉及内存布局、布阵顺序及底层交互的部分，均溯源至上游开源项目。详细偏移与行号索引见 [cpp/README.md](cpp/README.md)：

| 本项目模块 | 借鉴内容 | 上游来源 |
| :--- | :--- | :--- |
| `src/agents_vs_zombies/parser/lineup.py` | RFC 1437 紧凑阵型码编解码（`^0x54` + zlib）与旧版明文串场地映射 | `PvZ Toolkit`（`inc/lineup.h`、`src/pvz.cpp`） |
| `src/agents_vs_zombies/compiler/` | 屋顶炮飞行时间、准星换算与棋盘几何核验 | `AsmVsZombies`（`avz_click.cpp`、`avz_cob_manager.h/.cpp`）与反编译研究项目（仅核验 `Lawn/` 机制事实） |
| `src/agents_vs_zombies/compiler/codegen.py` | 原生策略骨架的接口、选卡约束与屋顶炮预约时序核验 | `AsmVsZombies`（`inc/avz*.h`、`src/avz_card.cpp`、`src/avz_cob_manager.cpp`、`src/avz_smart.cpp`） |
| `cpp/harness/harness.cpp` | 有序全局钩子（`AOrdered*Hook`）、自动进关（`AEnterGame`）、进程内多轮重载（`AReloadMode`）与对象读取 | `AsmVsZombies`（`inc/avz_state_hook.h`、`src/avz_script.cpp`、`inc/avz_pvz_struct.h`） |
| `cpp/harness/pvz_lineup_ops.cpp` | 首帧内存布阵分层顺序、玉米炮一键就绪（`STATE_COBCANNON_READY=37`）、后台失焦不暂停补丁（`0x0054eba8`）与返回主界面（`0x0044feb0`） | `PvZ Toolkit`（`src/pvz.cpp`、`src/data.cpp`）与 `AsmVsZombies` |
| `cpp/harness/pvz_lineup_ops.cpp` / `harness.cpp` | 冷启动标题加载页完成判定与 `LawnApp::LoadingCompleted`（`0x00452cb0`）自动进入主菜单 | 反编译研究项目（`LawnApp.cpp`、`TitleScreen.cpp`）与 `AsmVsZombies`（`src/avz_asm.cpp`） |
| `cpp/injector/injector.cpp` | `popcapgame1.exe` `1.0.0.1051 EN` 版本特征校验（`0x4140c5`）与 `LawnApp*`/`HWND` 就绪门禁（`0x6a9ec0`、`+0x350`） | `AsmVsZombies`（`tools/injector/src/injector.cpp`、`inc/avz_pvz_struct.h`） |
| `src/agents_vs_zombies/runtime/saves.py` | 六大无尽模式对应存档槽位映射（`DE=11` 至 `RE/ME=15`） | 反编译研究项目（`LawnCommon.cpp`） |

## 轨道格式设计参考

感谢 [BlueRoseMike/pvztools](https://github.com/BlueRoseMike/pvztools)（MIT）。本项目参考其 [轨道格式文档第 4 节](https://github.com/BlueRoseMike/pvztools/blob/main/docs/track-format.md) 的 `.pvzt` 设计，独立实现生效时刻计划的解析与导出，未引入上游代码或运行时依赖。

## 外部依赖与上游项目致谢

以下第三方项目均不随仓打包或重分发，使用者可通过 `external/manifest.json` 与 `avz-agent deps sync` 从上游仓库自行获取。特此向各项目作者与维护者致谢：

| 项目 | 上游仓库 | 许可协议 | 在本项目中的定位 |
| :--- | :--- | :--- | :--- |
| **AsmVsZombies（AvZ2）** | <https://github.com/vector-wlc/AsmVsZombies> | GPL-3.0 | 运行时框架，提供帧级键控、代码注入与内存读取能力 |
| **MinHook**（由 AvZ2 内嵌） | <https://github.com/TsudaKageyu/minhook> | BSD-2-Clause | 随 `AsmVsZombies` 源码树内嵌并静态链接的轻量 Hook 库 |
| **PvZ Toolkit** | <https://github.com/lmintlcx/pvztoolkit> | GPL-3.0 | 阵型码格式、预设阵型库与布阵相关源码参考依据 |
| **AvZScript** | <https://github.com/qrmd0/AvZScript> | 未声明许可（保留所有权利） | 社区阵解脚本范例集，亦为 `scripts/pe24_pure.cpp` 的改编致谢来源 |
| **PlantsVsZombies-decompilation** | <https://github.com/ruslan831/PlantsVsZombies-decompilation> | 许可效力存疑（上游为未填权利人的 MIT 模板且含反编译产物） | 仅核对地址偏移、枚举常量与结构体成员偏移等事实性信息，不重分发 |

此外，真机运行还需用户自行合法获取以下软件与工具链：

- **Plants vs. Zombies PC 英文原版**：商业软件，版权归 PopCap Games / Electronic Arts 所有。
- **LLVM-MinGW / C++ 编译器工具链**：按上游项目各自许可获取与使用。

## 商标与免责声明

本项目与 PopCap Games 及 Electronic Arts 无关联，未获其授权或背书。*Plants vs. Zombies* 及相关名称、游戏资源均为其各自权利人的商标或版权财产。本仓库仅用于自动化工程与智能体架构研究。

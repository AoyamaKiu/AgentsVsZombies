# 语料来源与不重分发声明

本项目的机制速查与战术知识整理自 **PVZ 中文 Wiki（<https://wiki.pvz1.com/>）** 社区词条，特此向原作者与维护者致谢。

## 公开发布边界

- **不重分发原始页面**：公开发布版本不包含、不随仓分发 PVZ 中文 Wiki 原始 DokuWiki 页面文本；本地可选核验语料已写入 `.gitignore` 排除。
- **许可与致谢**：PVZ 中文 Wiki 原始词条主要适用 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)（个别页面以原站声明为准）；外部开源项目致谢与不重分发边界详见根目录 [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)。

## 本地可选校验

若本地按原始目录结构自行准备了校验语料与清单文件，可在仓库根目录执行以下命令做 SHA-256 完整性校验：

```powershell
avz-agent corpus verify
```

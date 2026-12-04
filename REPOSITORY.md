# SFX Desk Personal 仓库归档说明（2026-11-16）

本页说明 2026-11-16 的归档范围：源码、前端、Rust 原生代码、测试、脚本、文档、模型，以及当时使用的 Windows 程序。现行安装和开发入口见 [README](README.md)。

## 拉取和运行

先安装 Git 与 Git LFS，将仓库克隆到非 C 盘：

```powershell
git lfs install
git clone https://github.com/Zhaoshangqi/SFX-Desk-Personal.git
cd SFX-Desk-Personal
git lfs pull
git lfs fsck
.\Run-SFX-Desk.cmd
```

模型和程序文件使用 Git LFS。不要仅下载 GitHub 的源码 ZIP 并把其中的 LFS 指针当成模型或程序。

`Run-SFX-Desk.cmd` 使用仓库内的程序，并将新导入库、索引、缓存及临时数据放到仓库旁的 `local-data/`，不引用原电脑的 F 盘数据库。第一次在新位置运行时，素材库为空，需要自行添加素材目录。Windows 需要 WebView2 Runtime；此备份未新增系统运行库安装。

## 保存范围

- `src/`、`desktop/`、`native/`：后端、前端和原生实现。
- `tests/`、`scripts/`、`docs/`、`reports/`：测试、构建/维护脚本、文档和已有验证报告。
- `models/`：项目模型、分词器、翻译模型、工具和许可说明。
- `distribution/windows-x64/`：从 `F:\SFX-Desk-Personal\app-library-controls-v31` 归档的当时程序、worker 和随包模型。没有重新编译，也不代表已在新电脑验收。
- `distribution/manifest.json`：随包每个文件的大小和 SHA-256，记录复制来源及排除的本机数据库绑定。
- 原有 `Start-SFX-Desk*.cmd` 保留历史机器的 F 盘入口；新电脑使用 `Run-SFX-Desk.cmd`。

## 排除范围

按本次确认，不上传导入库及其缓存（`indexes/`、`personal-data/`、运行时 `data/`、`local-data/`），也不上传 `.cache/`、`.tmp/`、虚拟环境、`node_modules/`、工具链、构建中间文件、旧 `portable/`、93 个历史 `portable-candidates/`、`releases/` 历史副本及崩溃转储。当前程序中的 `data-location.json` 含本机 F 盘数据库位置，未复制到新分发目录。原文件和实际库数据仍保留在本地。

## 开发和许可

构建说明与历史验收边界见原 `README.md`。既有开发环境脚本含 E 盘约束；这是源码现状，未为本次备份修改。查看 `LICENSE_NOTES.md` 和模型内的原始许可文件。本仓库设为私有，保留个人本地复用的许可说明。

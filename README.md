# SFX Desk Personal

本地音效库管理工具。支持文字与以声搜声、组合筛选、对比试听、库健康检查，以及向 DAW 拖放。桌面搜索用已经合并 SFX LoRA 的 LAION CLAP，配套 UCS 分类和本地中译英。

## 安装

- **日常使用：** 到 [0.1.35 发布页](https://github.com/Zhaoshangqi/SFX-Desk-Personal/releases/tag/v0.1.35) 获取完整 Windows x64 GPU 离线安装包。下载同一版本的 Setup EXE 和全部 BIN 分卷，安装到非 C 盘的新本地目录。详见[发布说明](docs/release-v0.1.35.md)。
- **仅复现仓库归档：** 用 Git LFS 拉取 `distribution/windows-x64` 后执行 `Run-SFX-Desk.cmd`。这是旧程序快照，并不是正式版的更新方式。启动脚本在仓库旁使用独立的 `local-data/`。[归档范围与运行说明](REPOSITORY.md)

安装包和源码仓库不含个人音效、目录索引、搜索历史和导入缓存。换机不等于迁移现有素材或索引。

## 开发

- `src/sfx_model_kit/`：Python 后端、模型运行和检索。
- `desktop/`：桌面界面和 Tauri 原生入口。
- `scripts/`、`tests/`：构建、诊断和自动化测试。
- `docs/verification/`、`reports/`：按版本保留的验收记录，不能代替当前构建的验证。

在非 C 盘的开发副本中运行。已有依赖时，可用 `scripts/dev-env.ps1` 设置项目内的工具链和缓存路径；Python 测试用 `.venv\Scripts\python.exe -m pytest`，前端测试用 `npm --prefix desktop run test:run`。桌面候选由 `scripts/build-personal.ps1` 构建，不用固定的旧机器启动脚本覆盖现有程序。

## 模型与许可

模型输入输出、CLI、Python API 和音频预处理参考[原工具包说明](docs/history/model-kit-readme-through-0.1.35.md#已确认的模型接口)。模型兼容边界见[模型报告](reports/MODEL_REPORT.md)，许可见[许可说明](LICENSE_NOTES.md)。UCS 分类器与 `clap-lora-v3` 向量空间绑定，不能仅凭维数相同就替换编码器。

[旧候选时间线和开发实录](docs/history/model-kit-readme-through-0.1.35.md)仅供追溯，不作为当前运行指南。

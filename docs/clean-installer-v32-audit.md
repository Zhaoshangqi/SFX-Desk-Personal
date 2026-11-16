# 2026-09-28 纯净安装版验收

## 交付

- 安装包：`releases/installer-v32-final/SFX-Desk-Personal-0.1.32-win-x64-Setup.exe`
- 大小：3,376,405,095 字节。
- SHA-256：`dccaf29c085b594664774e1e60b7e34d679a638503997c25eeb27513896a1a9f`。
- 载荷：`releases/SFX-Desk-Personal-0.1.32-clean-final`，638 个清单文件加清单本身，共 639 个文件；无个人 data 和机器绑定配置。
- 不交付前一次未通过验收的 `installer-v32` 候选包。

## 本轮修正

1. 移除运行时仅 E 盘/禁止 C 盘的限制，统一校验本地绝对路径；保留网络路径、遍历路径、所有权、源库写保护等约束。
2. 安装验收首次禁用 CUDA 时，复现 ONNX Runtime 的 provider 回退诊断写入 stdout，导致 JSON 通信失败、后台重启及扫描暂停。修正为独立 JSON 输出管道，普通 Python 输出及标准输出描述符转入 stderr；回退诊断仍保留于日志。
3. 新增子进程回归测试覆盖初始化、预热、请求处理和关闭时的 Python/原生诊断输出；先复现失败，再通过修正。
4. 纯净打包支持外置 PyInstaller PKG，固定 WebView2 与模型/运行时清单；安装不依赖当前 F 盘用户配置。

## 自动化证据

- 前端：78 个测试文件，1,411 项通过，`.cache/installer-frontend-final.log`。
- Rust：252 项通过、4 项忽略，`.cache/installer-rust-retest.log`。
- 所有权/备份/纯净打包：63 项通过，`.cache/installer-backup-verbose.log`。
- 路径/GPU组件/库移除/取消回归：29 项通过，`.cache/installer-backend-final.log`。
- 后台协议、并发和诊断隔离：50 项通过，`.cache/installer-worker-protocol-final.log`。
- 实际安装报告：`.cache/clean-installer-qa-53a4984cccb5/report.json`，passed=true。

## 实际安装验证

隔离安装于本机新的 C 盘用户目录。限制 PATH，并设置无效开发环境路径，核对加载模块来自安装目录而非源码工程。安装后全部载荷哈希一致。

首次文件/向量/音效库/组织数据/搜索记录均为空；扫描两条合成音频 WAV、MP3，完成描述和关键词读取、2 条向量、2 条 UCS 分类，失败数 0。隐藏 CUDA 设备，日志确认实际 `CPUExecutionProvider`；无 `connection_failed` 生命周期事件。

翻译、语义检索、外部参考音频上传和预览、双声道波形、选区预览及导出通过；合成源文件哈希未变。重启后显示 2 条素材，选区播放/暂停状态验证通过。两次正常退出剩余测试进程均为 0。卸载删除应用、保留数据库和用户哨兵文件；交付载荷再次纯净校验通过。

## 边界

未进行全新虚拟机、另一台实体电脑或多型号 GPU 实测；本轮没有大素材库速度验收，不以两条合成音频推断性能。不将静音自动化播放状态检查当作人工听音。安装包未代码签名，模型权利说明限定个人本地用途。现有 F 盘 v31 入口和数据保持不变。

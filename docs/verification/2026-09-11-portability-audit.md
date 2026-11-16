# 个人版换机与纯净状态审计

日期：2026-09-11。结论：**当前日常使用包不能直接认定为“纯净电脑、离线解压即用”的交付包。AI 后端已经具备随包运行能力，仍需解除个人路径绑定、补齐界面运行依赖并完成纯净系统验收。**

本轮只审计，并生成隔离测试副本；没有修改正式程序、固定启动入口、个人数据库、原版安装或原始音频，也没有安装任何系统组件。测试控制脚本使用已有开发工具，不代表被测程序需要这些工具。

## 审计对象

- 正式候选：`E:\zhaoshangqi\AI\soundseeker-model-kit\portable-candidates\audition-declick-20260911-v2\SFX Desk Personal`。
- 共 300 个文件，1,309,582,232 字节，约 1.22 GiB。模型 32 个文件、1,107,672,019 字节；worker 265 个文件、189,647,390 字节。
- 主程序 SHA-256：`93aa8a0789c04ed544fbb851914154aa215967561542a857156bc1b650d4003b`。
- worker SHA-256：`27382f3c73b1318036a3259cefcf9ba21c035c45cf1effade73daf2d73ff51c2`。
- 检查了全部 209 个 PE 文件的普通及延迟导入，机器类型均为 AMD64（`0x8664`）。没有发现重解析点。PE 检查并不涵盖所有动态加载路径或所有 Windows 版本。

## 已确认的问题

| 优先级 | 问题与证据 | 换机影响 | 纯净版应采取的措施 |
| --- | --- | --- | --- |
| 必须处理 | EXE 旁 `data-location.json` 指向 `E:\zhaoshangqi\AI\soundseeker-model-kit\personal-data\default` | 新电脑不存在该数据库时，程序按保护逻辑拒绝回退为空库 | 另建全新交付目录，不携带此绑定；保留当前日常使用包的绑定不动 |
| 必须处理 | 包内没有 WebView2 Runtime；隔离运行实际启动 `C:\Program Files (x86)\Microsoft\EdgeWebView\Application\152.0.4191.66\msedgewebview2.exe` | 界面仍借用本机安装的运行时，无法保证没有该组件的电脑能开界面 | 若目标是免安装且不向 C 盘安装，随包携带官方 Fixed Version Runtime 并显式配置加载路径；维护其安全更新 |
| 必须处理 | 主 EXE 的导入表包含 `vcruntime140.dll`、`vcruntime140_1.dll`，EXE 同级没有这些文件 | worker 的 `_internal` 里虽然有 VC DLL，但不能据此保证主程序启动时能够加载它们 | 用允许应用本地部署的运行库放到正确位置，或评估主程序静态 CRT；不能只在有 VC 环境的开发机上验收 |
| 必须处理 | `desktop/src/App.tsx:871` 的原版索引导入参数仍是 `source_models: "D:\\soundseeker\\models"` | 原版安装路径不同会影响“导入原版索引”；不影响本轮验证的新库扫描 | 去除固定原版路径，改为明确选择或从导入来源解析，并保留模型兼容校验；不允许静默跳过校验 |
| 需要收口 | `src/sfx_model_kit/audio.py:19` 优先取 `SFX_FFMPEG` 和系统 PATH 中 FFmpeg，再取随包 FFmpeg | 同一个包可能在不同电脑用到不同解码器版本 | 发行模式优先、明确使用随包 FFmpeg；开发覆盖和发行配置分离 |
| 需要收口 | `desktop/src-tauri/src/worker.rs:193` 存在寻找项目 `.venv` 的开发回退；`SFX_DESK_DATA_ROOT` 可覆盖包内配置 | 缺失 worker 的坏包在项目内可能被开发环境掩盖；遗留环境变量可能改变数据位置 | 发行构建缺组件应明确报错；纯净启动入口清理或显式处理开发环境覆盖 |
| 需要说明 | `desktop/src-tauri/src/portable.rs:91` 默认数据在 EXE 同级 `data`，但禁止数据位于 C 盘 | 直接放 C 盘桌面/下载目录，默认启动不符合当前策略 | 当前应明确要求可写的非 C 盘目录；不要为换机而擅自取消用户的 C 盘保护 |
| 需要清理 | `resources/models/manifest.json` 保留本机 E 盘构建路径、D 盘来源路径；`seed_components.json` 的旧翻译清单仍引用不随当前包交付的 `zh-marian` 文件 | 路径记录不是本轮实际运行依赖，但不够干净，旧清单也不适合充当发行完整性校验 | 生成实际交付文件的相对路径清单、大小和哈希，保留必要来源和许可说明，区分历史来源清单 |

主程序当前未签名（`Get-AuthenticodeSignature` 为 `NotSigned`）。本轮没有验证另一台电脑的安全策略或下载文件信誉检查，不承诺一定无提示。

## 已实测通过的独立能力

被测副本位于项目目录之外，名称含中文和空格；仅复制主程序、resources 和许可说明，未复制个人绑定、素材库、搜索历史、向量库或浏览器缓存。

子进程 PATH 仅保留 Windows 和 System32，未提供开发 Python、Node、Rust、项目 `PYTHONPATH`、个人数据覆盖或系统 FFmpeg 路径；APPDATA、LOCALAPPDATA、HOME、USERPROFILE、TEMP、TMP 指向 E 盘隔离目录。worker 的模型根由启动参数指定为副本内部目录，与桌面端传参方式相同。

后端测试通过：

- 桌面初始化生成的新数据库起始为 0 条音频、0 条向量，无导入库、搜索历史、收藏、标签或保存的搜索。
- 用测试生成的 1 秒 WAV 及随包 FFmpeg 转出的 MP3 新建素材库，成功扫描 2/2，失败 0。
- 新写入 CLAP 向量 2/2、新写入 UCS 分类 2/2，均不是复用现有索引。
- 测试音频没有内嵌描述/关键词，正确报告“无内嵌信息 2”，而非伪称生成了文字描述。
- 本地 Marian 模型把“一个沉重的金属门猛地关上”译为 `A heavy metal door was slammed`。
- 英文语义搜索返回本测试库的 2 条素材且无 warning；这是链路验证，不是相关性准确率评测。
- 成功生成 1 秒、48 kHz、单声道预览文件及波形；文件均在副本的数据目录中。这不等于音频硬件试听通过。
- 实际加载的 Python 3.11、ONNX Runtime、第三方 VC DLL 均在副本 worker 内部，未加载项目目录中的模块。
- 原始测试音频哈希保持不变，测试 worker 已退出。
- 包路径/个人配置保护的现有测试：`27 passed in 6.52s`。

## 验证边界与未完成项

这不是另一台电脑或无运行库的 Windows 虚拟机。宿主 Windows DLL、注册表、显示驱动、系统 WebView2 仍可被访问；没有断开整机网络，也没有做操作系统级全路径访问追踪。

桌面隔离副本确实启动了主程序、随包 worker 和系统 WebView2，并初始化了自身数据目录。但三次 UI 自动化尝试的调试端口未就绪，安全门拒绝连接；没有绕过端口归属检查。因此**本轮没有取得空白桌面截图、界面交互及重启显示验收通过的证据**，不能把后端通过写成整包通过。该现象也不能直接等同于用户手动打不开界面。

所有这三次测试的自有进程均已关闭，`remainingOwnedPids` 为空。正式候选逐文件 SHA-256 前后相同。

## 建议的最终交付方式

另产出“纯净便携版”，不要将整个开发项目打包，也不要改变当前日常使用版。

建议交付内容：主程序、随包 worker/模型/FFmpeg、配置好的 WebView2 Fixed Runtime、正确部署的 VC 依赖、相对路径启动器、许可说明、版本与 SHA-256 清单。第一次运行才在自身目录新建 `data`；不带任何真实音频、已有库映射、搜索记录、收藏、工作区、扫描任务、缓存或日志。

运行库不需要用户在新电脑安装 Python、Node、Rust 或 SoundSeeker。是否可以完全不额外安装系统组件，仍须以上述依赖补齐后的实际验收为准。下载新增运行组件、修改启动策略和正式打包不在本轮已完成范围内。

验收必须使用非开发环境的 Windows x64 机器或虚拟机，记录具体版本并覆盖：

1. 断网、普通用户、可写非 C 盘、无 SoundSeeker、无开发工具，解压后双击启动。
2. 使用全新配置，验证 0 素材/0 历史/0 收藏/0 工作区，而非连接到任何旧库。
3. 新增自己的测试 WAV/MP3，验证元数据读取、向量、UCS、中文/英文搜索、波形、播放暂停和选区导出。
4. 检查子进程和实际 DLL/模型路径，只允许包内组件与必要 Windows/驱动组件；断网下也应完成模型推理。
5. 关闭后移动整个软件目录到另一非 C 盘位置，再打开，验证程序与自身数据路径；音频库地址迁移需单独验证，不能假设绝对音频路径会自动跟着移动。
6. 在缺失系统 WebView2/VC 开发环境的干净镜像验证随包依赖确实生效，检查重复打开、中文/空格路径、只读目录错误提示、版本和文件哈希。

## 证据入口

- 本轮检查脚本：`E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\portability-audit-20260911\audit.py`、`worker_audit.py`。
- 后端通过报告：`E:\zhaoshangqi\AI\sfx-portability-audit-20260911-592aac1dc1db\worker-report.json`。
- 第三次桌面检查报告及实际系统 WebView2 进程路径：`E:\zhaoshangqi\AI\sfx-portability-audit-20260911-8bf72786ff53\report.json`。
- 路径保护测试日志：`E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\portability-audit-20260911\path-tests.log`。

这些目录是带测试数据或诊断信息的 QA 副本，**不是最终纯净发行包**。

## 官方运行时依据

Microsoft 说明 WebView2 应用依赖对应 Runtime，即使 Windows 通常已预装也应覆盖缺失场景；Fixed Version 可随应用一起交付，但不会自动更新，需要自行维护：[Evergreen vs. fixed version](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/evergreen-vs-fixed-version)。Tauri 的 Windows 发布文档也列出固定版本随包部署方式：[Windows Installer](https://v2.tauri.app/distribute/windows-installer/)。当前项目禁用了 Tauri bundler，不能仅假设安装器会自动补齐该依赖。

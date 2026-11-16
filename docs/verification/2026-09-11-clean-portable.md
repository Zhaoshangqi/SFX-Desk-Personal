# 2026-09-11 — 纯净 Windows x64 便携包验收

## 范围

为用户本人在另一台电脑使用准备独立包，不公开发布，不迁移现有素材、索引、收藏、历史或工作区。主动创建的构建、下载和应用测试数据位于 E 盘；不安装系统组件。既有日用包、根启动器、SoundSeeker 和真实素材保持不变。

测试主机：Windows 10 Pro 22H2 x64，build 19045.6093。以下“换机模拟”是同一主机的隔离目录、全新配置及受限环境测试，不是另一台实体电脑或干净系统虚拟机的实测。

## 独立性修复

- 专用 `portable-distribution` 编译功能：数据固定在 EXE 同目录的 `data`，忽略个人 `data-location.json` 和继承的 `SFX_DESK_DATA_ROOT`。
- 缺少打包 worker 或 WebView2 时明确报错，不回退至 `.venv`、源码目录或系统浏览器。个人版不检测原版 SoundSeeker 索引或账户。
- 冻结 Python 只使用随包 FFmpeg；worker 使用显式模型目录，并把工作临时文件放在自身数据目录。
- 主程序需要的 `vcruntime140.dll`、`vcruntime140_1.dll` 放在 EXE 旁；两者签名均有效。主 EXE / worker PE 架构均为 AMD64。
- WebView2 Fixed Version 153.0.4234.32 x64 完整随包。Windows 10 启动时只为验证过的运行库目录添加应用容器读取/执行 ACL；Windows 11 跳过。不安装系统组件、不扩展音频或个人数据权限。
- 运行库环境在创建 Tauri 线程之前设置。Rust 环境修改采用单线程启动阶段的 unsafe 块，不在运行中修改进程环境。

## 打包与来源校验

打包器：`scripts/package-clean-portable.py`。只接受全新 E 盘目标；拒绝源/目标重叠、junction/reparse points、个人状态及未知文件。

模型采用固定文件清单，并按交付文件重新生成索引器必需的 `resources/models/manifest.json`，只含相对路径及实际校验和；worker 文件清单来自本次 PyInstaller `COLLECT-00.toc`。WebView 文件名、大小及 SHA-256 来自已校验的官方 CAB 新鲜解压结果，并在复制前后对比。旧的绝对路径模型清单不会进入交付包。

WebView2 CAB：`Microsoft.WebView2.FixedVersionRuntime.153.0.4234.32.x64.cab`，308,367,262 bytes，SHA-256：

`2cb653a74426f0aa802c2396775c6bc674fd662d5396bd677f47bfa6e12eba9c`

下载入口：[微软 WebView2](https://developer.microsoft.com/en-us/microsoft-edge/webview2/)。运行库 EXE 的 Authenticode 签名为有效 Microsoft Corporation 签名。Windows 10 ACL 与完整目录要求参照[微软分发文档](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)；固定运行库需要随软件维护更新，参照[Evergreen 与 Fixed Version](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/evergreen-vs-fixed-version)。

ZIP 使用已校验的相对清单；每个归档成员再按大小、SHA-256 校验，验证通过才发布 ZIP 与 UTF-8 校验文件。ZIP 不包含 `data`，启动验收在另外的解压副本中进行。

## 已完成构建与回归

- 新冻结 worker 构建成功；补充索引及选区缓存迁移后再次构建成功：`.cache/clean-worker-delivery-build.log`。最终 worker SHA-256：`a3c853808b6a71466e70657635c6897ef07430f420f75264711a0ddef3dc3525`。
- `build-personal.ps1 -SkipWorker -CleanPortable -CandidateName clean-portable-20260911-v1` 成功；TypeScript、Vite 与 Rust release 均成功。
- 新 EXE SHA-256：`b6a357c3538d236a7f35c2014da8096292f004ddf85e5c2d1348fe4b851d1ede`。
- 前端完整回归：72 个测试文件、1346 个测试通过，195.51 秒；jsdom 的原生媒体未实现提示不代表实际音频设备测试。日志 `.cache/clean-portable-frontend-tests.log`。
- Rust 隔离路径目标测试：正常配置 29 通过、便携配置 29 通过；Windows 10 ACL 补充 22 通过，二进制测试目标编译成功。
- 最终 Python 相关回归：433 通过，108.81 秒；日志 `.cache/clean-portable-delivery-regression.log`，覆盖冻结路径、音频/选区及缓存搬迁、内嵌元数据、打包安全与索引路径迁移。

## 交付物

- ZIP：`releases/SFX-Desk-Personal-20260911-win-x64-clean.zip`，1,163,327,508 bytes（约 1.08 GiB）。
- SHA-256：`3ab8a25082d6bf599a6421e8f199fe909125000286f0be3586c126b1cb96d121`；同目录 `.zip.sha256`。
- 解压目录 560 个文件，2,009,360,133 bytes（约 1.87 GiB），不含运行后的索引/缓存。
- PE 检查 251 个：250 个 AMD64，1 个为官方 WebView 完整分发自带的 x86 EmbeddedBrowserWebView 桥接 DLL，不是混用 32 位主程序。
- 旧日用 EXE / worker SHA-256 与审计前一致，根 `Start-SFX-Desk.cmd` 仍指向 `audition-declick-20260911-v2`。

## 原生桌面与归档验收

首轮扫描验收抓到打包器移除旧模型清单却未生成新清单的缺陷：界面/元数据成功，向量/UCS 因缺少清单而失败。新增使用真实 `verify_models()` 消费者的回归测试，红灯复现后补齐相对清单；打包/路径相关 60 个测试通过。

修正清单后的 ZIP 原生首轮测试全部通过，证据：`E:\zhaoshangqi\AI\sfx-clean-portable-qa-20260911-3e99cc3a3b20\first-report.json`。全新数据为空；2 个合成音频完成元数据、向量、UCS；中文本地翻译、语义搜索、双声道波形、选区播放暂停与导出正常，源文件 SHA 未变，所有本次进程退出。

附加的移动目录测试发现旧的向量文件绝对路径未随软件移动。现已补充启动时的应用内索引路径迁移：只处理匹配规范目录结构的活动向量代次，校验当前目录的文件、清单及 ID 映射，再事务更新矩阵/ID 文件路径。不改音频或素材库源路径；缺少/损坏/跳转文件拒绝借用旧副本，普通原路径启动不做额外文件哈希。39 个专项及 20 个邻接测试通过，独立代码审阅未发现严重问题；原生移动后的语义搜索已通过。

进一步的移动后播放验收发现旧试听选区缓存含绝对目录，首次播放会触发失效收据错误。仅将选区缓存键加入当前缓存目录的哈希命名空间，移动/复制后自然生成新缓存，正常同目录仍复用；不放松快照、收据或路径安全校验，不清除用户导出。2 个旧收据失败用例复现后，104 个选区测试通过；最终 ZIP 原生完整复测通过。

脚本 `scripts/verify_clean_portable.py` 使用新进程专属 Windows Job Object、严格 CDP 所有权校验、隐藏窗口、静音预览和退出清理。仅扫描自动生成的合成立体声 WAV / MP3，不读取真实用户音频。

验收工具还修正了目录移动后的路径误报：此机 `psutil.memory_maps()` 仍返回 VC DLL 移动前的映射名，而旧目录已不存在；改用 Windows [EnumProcessModulesEx](https://learn.microsoft.com/en-us/windows/win32/api/psapi/nf-psapi-enumprocessmodulesex) 和 [GetModuleFileNameExW](https://learn.microsoft.com/en-us/windows/win32/api/psapi/nf-psapi-getmodulefilenameexw) 读取加载器模块路径，确认 VC DLL 与 Python DLL 来自当前包。保留原映射及加载器两份证据，不豁免包内依赖检查；诊断复测 `sfx-clean-portable-qa-20260911-55bc646d3898/loader-diagnostic-report.json` 通过，所有测试进程已退出。

另一轮轮询恰好发生在数据库任务完成、最终进度收据仍在落盘之间：当次返回 `state=completed` 但收据尚为 `stage=saving`，随后磁盘收据已完整写成向量 2/2、UCS 2/2。验收改为同时等待任务状态和收据阶段完成，仍严格核对写入数量、失败数量及实际语义结果，不以等待代替功能断言。

模拟条件包括源码树之外的中文及空格路径、全新应用数据、仅 Windows 路径的 PATH，以及故意无效的 Python、模型、FFmpeg、WebView、旧数据库配置。检查实际加载的包内浏览器 / Python / VC DLL，不仅检查 HTTP 或窗口是否存在。

测试工具边界：额外伪造 Windows `USERPROFILE/APPDATA/LOCALAPPDATA` 等变量时调试端口未开启；保持真实 Windows 账户环境、但仍使用全新应用/WebView 数据目录后，同一个交付 EXE 的 CDP 与测试正常。不改注册表、不提权运行软件、不关闭浏览器安全功能，不把模拟目录等同于新 Windows 用户。未使用测试专属 EXE；临时考虑过的 QA 编译功能已移除。

### 最终归档实测结果

命令：`.venv/Scripts/python.exe scripts/verify_clean_portable.py --package "releases/SFX-Desk-Personal-20260911-win-x64-clean/SFX Desk Personal" --archive "releases/SFX-Desk-Personal-20260911-win-x64-clean.zip" --preserve-windows-profile`。

日志：`.cache/clean-portable-native-final-v2.log`，退出码 0；最终报告：`E:\zhaoshangqi\AI\sfx-clean-portable-qa-20260911-1b0045e5567a\report.json`，`passed=true`。

- 交付 ZIP 每个成员及清单校验通过；全新解压，首次文件、向量、导入库、收藏/组织与搜索历史均为空。
- 两个新音频提取描述 2、关键词 1，CLAP 向量写入 2/2、UCS 写入 2/2，失败均为 0。中文翻译包含门的正确英文，语义检索返回两个合成音频且无警告。
- 中间列表显示两个素材；双声道波形、0.2–1.5 秒选区的原生媒体播放/暂停与裁剪导出通过。测试静音，不是主观听感或物理声卡验收；合成源文件哈希未变。
- 关闭后把测试包从 `独立 便携包` 移动为 `移动后的 软件`，不重新扫描，重开仍显示 2 条素材，语义检索与选区播放/暂停继续通过。
- 两轮主程序 VC DLL、worker Python DLL、WebView2 可执行文件均来自对应的当前包目录，没有加载本项目开发组件；两轮所有专属测试进程都已退出，没有超时。
- 交付目录重新校验仍为 560 个文件，未生成 `data` 或 `data-location.json`。最后复核 ZIP SHA-256 与 sidecar 一致；旧日用包 EXE/worker 哈希与启动器绑定保持不变。

可交付：上述 ZIP 是实际验证过的纯净包，不是正在运行的测试副本，也不是早期中间候选包。

## 交付边界

- 需要完整解压到本地可写的非 C 盘目录，建议 NTFS。不是只复制 EXE，也不是网络共享启动包。
- 首次空库是设计行为；添加用户自己的音频目录，完成元数据、CLAP 向量和 UCS 后才有素材可检索。
- 元数据提取不是自动音频描述生成；没有内嵌描述/关键词的音频不保证有对应文字，但仍可以生成音频向量和 UCS 分类。
- 未证明另一台实体电脑、所有声卡、Windows 11、企业安全策略或所有 CPU 的运行情况；程序未做商业代码签名。
- Windows 自身和硬件驱动仍是系统前提。“无本机依赖”指不依赖制作者的目录、开发工具、模型缓存或个人索引，不是完全不依赖操作系统。
- 实际进程映射还出现 Windows 语言包/缓存、显卡缓存、主机安全软件注入以及系统注册的网络提供程序；这些不是软件随包依赖，不复制进交付包。不承诺 Windows/驱动完全不访问 C 盘；没有更改杀毒、防火墙或驱动配置。
- 本包用途为个人换机使用；保留第三方来源与许可，不代表已完成公开再分发的授权审查。

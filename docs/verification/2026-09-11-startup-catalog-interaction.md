# 启动时素材列表被界面交互取消

## 已确认的故障

用户反馈打开个人版仍看不到素材。本轮先只读检查实际数据和启动入口：当前入口指向 `bow-query-20260910-v1`，数据库保留 Boom Library 157,738 条和 Air 36 条，共 157,774 条；当前工作区包含有效的 Boom Library。搜索树节点为零，没有活动历史节点。本轮没有重新导入或扫描。

在真实数据库的独立 SQLite 备份上，后端成功返回 Boom 工作区首批 200 条，既有准入规则下候选总数 141,858；所有库首批也返回 200 条，候选总数 141,894。没有加载 CLAP、翻译或 UCS 模型，没有启动索引任务。因此本次证据不支持“数据库丢了或必须重新扫描”的解释。

进一步复现到前端故障：App 根节点把搜索框点击、草稿编辑等都计入 `userRevision`；首屏浏览捕获旧值，收到非空结果后因该值变化而直接返回。首屏的一次性机会已被消耗，后续状态轮询也不会再补发浏览。仅点击搜索框即可触发，不要求修改查询或提交搜索。大库响应等待期间更容易遇到这个窗口。

普通空历史、无交互的新启动本身可以成功；不能把所有启动空白都归因于空历史。用户现场的具体点击过程尚未获得确认，但相同空白故障已在旧发布包的隔离原生窗口中复现。

## 最小修复

- 首屏素材发布继续验证 API 生命周期、搜索请求序号和活动节点，不再把普通点击或未提交草稿当成新的检索。
- 仍保留草稿条件保护：首屏结果可以显示，但不覆盖用户正在输入的搜索词和已编辑的额外筛选草稿。
- 历史加载较晚时，不用旧活动搜索覆盖新草稿；允许显示当前工作区目录。
- 真正提交主搜索时立即开始新的请求序号，取消旧首屏请求，即使新查询仍在等待工作区加载；保留原有“只执行最后一次提交”的约束。
- 没有修改模型、音频预处理、检索打分、候选准入、数据库结构或原版软件。

## 回归证据

- 新增 `desktop/src/App.startup-catalog.test.tsx`：八种历史/库/工作区/搜索响应顺序，以及点击搜索框、列表加载前输入和加载中输入，共 11 项。修复前 3 失败、8 通过，日志 `.cache/startup-catalog-20260911-red.log`。
- 更新旧测试中“输入草稿就完全不浏览”的断言：不覆盖草稿仍必须成立，但不应继续把空白视为正确行为。
- 首轮相关测试发现提交新查询仍等待工作区时多发一次空查询；修复提交时机后，五个相关测试文件共 103 项通过，日志 `.cache/startup-catalog-20260911-focused-final.log`。
- 原生验收脚本 `--empty-history` 仅作用于已验证的三条合成音频资料库。最后一次重新加载时，暂缓真实首屏响应，实际点击搜索框并输入未提交草稿，再释放同一个响应。没有伪造素材结果或修改检索参数。
- 原生脚本安全自测 42 项通过。
- 旧包原生复现：`.cache/startup-workspace-qa-20260911-9973a117cf/library-progress-ui-6252cbf551764c2fb3ea24c40debdad7/report.json`。后端已返回三条结果，界面仍为零条；`failure.png` 已目视核对。测试进程退出码 0，无遗留自有进程，合成音频哈希不变。
- 更早一轮沙箱运行在连接 WebView 页面阶段超时，不是功能故障证据；只读/隔离测试获提权后页面连接成功，失败报告保留。
- 原始不限定并发的全量测试出现 9 个超时和 1 个元素等待失败；日志 `.cache/startup-catalog-20260911-full.log` 保留。未靠增加超时或修改无关产品代码掩盖失败，后续采用限定并发复核。
- 全量复核使用 `--maxWorkers=2`，67 个文件、1,301 项全部通过，196.58 秒；日志 `.cache/startup-catalog-20260911-full-bounded.log`。未提高单项超时。JSDOM 的媒体方法提示不作为真实播放验收。
- 独立只读审查未发现由本补丁引入的 P1/P2 阻塞项；其覆盖范围为请求生命周期、工作区、草稿、快照及测试等待逻辑，不代替原生包验收。
- 新发布包在同一个隔离原生窗口场景通过：`.cache/startup-workspace-qa-20260911-9973a117cf/library-progress-ui-6698dc17e02d41bbacd9ce3ecb7275e3/report.json`。最后历史删除后仍显示三条素材，重新加载期间点击并输入草稿后也显示全部三条，草稿原样保留。`startupFocusAndUnsubmittedDraftPreserved=true`；截图已目视核对。退出码 0，无遗留自有进程，合成源音频哈希不变。

真实目录的隔离后端证据：`.cache/startup-catalog-20260911-f4707442d0e8/catalog-report.json`。后端首个工作区请求约 3.32 秒，后续请求约 0.27 秒和 0.84 秒，仅为此次隔离样本；不是界面首帧耗时或性能承诺。

## 发布

- 新包：`E:\zhaoshangqi\AI\soundseeker-model-kit\portable-candidates\startup-catalog-20260911-v1\SFX Desk Personal`。旧包保留。
- App SHA-256：`a9760ad593d60e1fbccf8370a99dfedd86a41f57084871fa8781ba365c9a75ed`。
- Worker SHA-256：`747259528590c7c18dcc940d2e830f627fd50165d582a70f32275398eb05e31f`，与原启动包和已冻结构建缓存一致；本轮复用，未修改后端代码或模型。
- 类型检查、Vite 生产构建、离线 Rust release 构建通过；仅有链接器创建库文件的信息性 warning。日志 `.cache/startup-catalog-20260911-build.log`。
- 新包 `data-location.json` 仍绑定原来的 E 盘 `personal-data/default`，没有迁移、重导入、重扫或清空真实历史。
- 原生验收通过后更新根目录 `Start-SFX-Desk.cmd` 指向新包。没有自动关闭或启动用户真实资料库；用户退出旧窗口后通过该入口重开。
- 原生测试覆盖小型合成库的真实交互；真实大库本轮仅做隔离后端读取验证，不承诺所有启动场景或首次读取耗时已经消除。

## 源码位置

- 首屏请求与发布：`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\App.tsx:932`
- 主搜索提交：`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\App.tsx:1065`
- 启动回归：`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\App.startup-catalog.test.tsx:72`
- 历史与草稿约束：`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\App.search-tree.test.tsx:159`
- 原生重现入口：`E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\verify_library_progress_ui.py:1122`

# 历史：SFX CLAP + UCS Model Kit 原 README

此页保留旧候选时间线、验收范围和当时的开发笔记。文中的「当前入口」、候选目录和数据盘符是历史记录，不是现行安装或升级说明。未链接的代码路径按仓库根目录理解。使用入口见[现行 README](../../README.md)。

这是从本机 SoundSeeker 安装目录中独立整理的个人复用工具包。它直接运行已经合并 SFX LoRA 的 CLAP ONNX 编码器，以及配套的 753 类 UCS 分类器和 UCS 原型向量。

## Windows 正式发布

当时归档的发布版本：[SFX Desk Personal 0.1.35](https://github.com/Zhaoshangqi/SFX-Desk-Personal/releases/tag/v0.1.35)。全离线 GPU 安装需把 Setup EXE 和所有同版本 BIN 分卷放到同一目录，再运行 EXE。安装说明与变更见 [0.1.35 发布说明](../release-v0.1.35.md)。

Git 中的 `distribution/windows-x64` 是既有运行时归档，不是当前版的安装入口。安装包不包含个人素材、索引或导入缓存。

## 独立桌面预览版

2026-09-10 播放/历史/启动修复版：当前固定入口 `Start-SFX-Desk.cmd` 指向 `portable-candidates/player-history-startup-20260910-v4/SFX Desk Personal/SFX Desk Personal.exe`，继续绑定 `personal-data/default`，无需重新导入或重扫。请正常退出旧窗口后再打开固定入口；不会强制重启你的软件。

空格只控制播放/暂停，波形有选区时每次从选区起点播放，到末尾停止，勾选循环才重复。修复旧选区结束事件误改播放状态。历史记录保持28px单行、名称/模式/数量直显，右侧独立 `⋯` 提供操作，不再因悬停名称而遮住点击位置。清空历史后的素材显示及重开已经在隔离桌面验证。后台与窗口同时启动，SciPy延后到实际重采样才加载；最终包三条合成素材首屏实测2.718秒，不代表15万条生产库能瞬间就绪。

前端66套1290项通过；最终包真实播放、选区、缩放、历史/四区布局、路径/工作区、扫描进度刷新验证通过。较广后端回归284项通过、1项既有参考音频取消顺序测试失败，本轮未修改该路径。未操作用户剪贴板或REAPER接收；细节、计时边界及完整证据见 `docs/verification/2026-09-10-player-history-startup.md`，包内附 `使用说明.md`。

### 1255历史记录

2026-09-10 界面信息/手感修复版：固定入口 `Start-SFX-Desk.cmd` 使用 `portable-candidates/ui-feedback-20260910-1255/SFX Desk Personal/SFX Desk Personal.exe`，仍绑定 `personal-data/default`、schema8，无需重新导入。若旧窗口仍开着，请先正常退出再从固定入口打开；不强制重启，不自动重扫。

修复检索等待/失败时误报“没有匹配”、拖拽后Enter试听失效、中文输入法提前提交栏名，以及暂停索引仍显示运行进度的问题。结果区支持↑↓及Home/End切换试听，滚动避开固定表头；空格仍播放/暂停。长结果说明和旧已完成任务默认折叠，浮层不挤压波形，扫描刷新不改变当前搜索/选择/试听。本轮不改模型或AI排序。

全前端54套1073项通过；其后复核修正滚动遮挡/无障碍状态后，最终172项集成和实际1255打包界面验证通过。新包/旧包并存，隔离验证确认源文件不变、测试进程全部退出；实际个人库未用于测试。完整证据、首轮测试清理超时记录及未验收范围见 `docs/verification/2026-09-10-ui-feedback-polish.md`，使用方式见包内 `使用说明.md`。

### 1135历史记录

2026-09-10 新增库信息/扫描进度版：固定入口 `Start-SFX-Desk.cmd` 使用 `portable-candidates/library-progress-20260910-1135/SFX Desk Personal/SFX Desk Personal.exe`，继续绑定 `personal-data/default`，schema8不变，无需重新导入，不会自动重扫。

新增库现在读取已有描述、关键词、厂商/库名，分别记录无内嵌信息、不支持和失败；已有有效向量复用，缺少UCS时优先从已有向量补分类。点击右下角“后台索引进度”，在对应库点“补齐信息 / 增量扫描”，即可处理之前添加的库。完成后自动更新分类/库统计，但不重跑当前搜索、不改变选择或试听。

右下角默认只占一行，展开不压缩波形/结果；补齐入口位于长任务历史之前，支持提交防重复、局部错误、暂停/重试、Escape和点击外部关闭。最终包通过3条合成音频的真实CLAP/UCS、文字提取/复用/重启与源文件不变验证，并在隔离桌面完成一次实际补分类和视图保持检查。193项后端专项、前端专项及既有打包回归通过；四组14.16万条库的搜索前50完整结果/分数保持一致。未宣称全量回归、GUI持续帧率、听感或REAPER真实拖放均已验收。

没有内嵌描述/关键词的文件不会自动生成新文字；RF64、Ogg元数据及部分复杂ID3/私有标签尚未完整支持。详见包内 `使用说明.md` 和 `docs/verification/2026-09-10-library-progress.md`。此前1040和1925候选保留。

### 1040历史记录

2026-09-10 10:40 首次使用提速版：固定入口 `Start-SFX-Desk.cmd` 切换到 `portable-candidates/first-use-20260910-1040/SFX Desk Personal/SFX Desk Personal.exe`，继续绑定 `personal-data/default`，schema8不变，无需重新导入；旧1925候选保留。本轮未启动个人桌面或改写实际个人库，重新打开固定入口即可使用新版。

启动后台预热搜索模型和缓存；波形先显示原始多声道峰值，试听转换随后完成，保留选区、缩放、空格播放与原音质裁剪。实际打包Worker在14.16万条隔离库中预热约8.1秒后，首次英文/中文查询约0.71～1.95秒，重复查询约0.27～0.56秒，四组旧/新前50结果及分数完全一致。五条网络音频首次波形约0.07～1.12秒，各声道峰值和试听PCM一致；这不是所有文件即时播放或GUI帧率达标的承诺。长音频一例试听总准备增加94ms，见完整证据 `docs/verification/2026-09-10-first-use-latency.md`。

新增库只读排查：Air36条已有36条语义向量和UCS分类，失败0；描述/关键词等文字字段为空，新扫描流程尚未提取嵌入式文字元数据，完成后UCS筛选项也未自动刷新。此轮未实现元数据补全或重扫库，这两项作为下一阶段处理；尚需核对用户具体未成功的目录。前端高并发测试的6项失败在原文件串行复测均通过，未宣称全量测试单次全绿；新包已通过合成扫描/CLAP/UCS、逐样本裁剪、参考与无模型重启回归。设备听感和REAPER实际拖放未重验。

### 1925历史记录

2026-09-09 19:25 搜索/波形提速版：固定入口 `Start-SFX-Desk.cmd` 已切换到 `portable-candidates/response-latency-20260909-1925/SFX Desk Personal/SFX Desk Personal.exe`，仍连接 `personal-data/default`，无需重新导入。实际个人库升级前后的157774条素材、157554条向量及个人记录数量均保持一致。数据库现为schema8，schema7备份位于 `personal-data/backups/response-latency-20260909-1933/app-schema7.sqlite3`；不要直接用1810旧程序打开新数据库。

本轮消除不必要的全库修订扫描、复用未变化的可搜索集合、加速保持数值一致的中文翻译计算，并对不超过64MiB的网络音频使用本地临时读取。固定14.16万条测试音库的实际新Worker重复搜索约0.46～0.73秒；模型冷启动和首次长句翻译仍需几秒。五条真实网络音频的各声道波形及试听PCM与优化前一致，后端/原生专项回归、安装包查询与裁剪/参考/重启验证通过；不代表GUI帧率、听感或REAPER拖放重新验收。完整证据与剩余限制见 `docs/verification/2026-09-09-response-latency.md`。

### 1045导入与分类历史记录

2026-09-09导入/分类/历史优化候选：`portable-candidates/library-usability-20260909-1045/SFX Desk Personal/SFX Desk Personal.exe`。推荐固定使用项目根目录 `Start-SFX-Desk.cmd`。本包通过 `data-location.json` 绑定 `personal-data/default`，已经保留并接入0445个人库的157738条素材和157518条向量，无需重新导入。旧包和旧数据不覆盖；新版副本为schema7，不要交回旧schema6程序打开。

分类默认简中，可中英切换；搜索历史默认一行、浮层展开，不随记录增长挤压结果；已导入状态独立显示，未变化的索引校验后直接复用。最终15.8万条隔离副本单次首次导入39.19秒、重复检查3.82秒（实际打包Worker3.85秒），不是旧版/新版对比或p95承诺。前端839项、原生209项及对应后端回归通过；后端重启和记录保全已检查，未控制桌面、播放音频或操控DAW。说明见包内 `使用说明.md`，证据见 `docs/verification/2026-09-09-library-usability.md`。完整57项和先前关键词基准证明仍未全部验收。

今后构建用户候选须使用 `scripts/build-personal.ps1 -CandidateName <新名称> -DataRoot E:\zhaoshangqi\AI\soundseeker-model-kit\personal-data\default`，随后更新固定启动入口；不要给用户切回每个候选独立的空data。

### 0445历史记录（以下是当轮状态）

当前预览候选：`portable-candidates/browse-read-20260909-0445/SFX Desk Personal/SFX Desk Personal.exe`。保留底部波形选区、精确裁剪/拖出、外部参考、完整搜索树及独立结果栏，本轮消除空白浏览中候选和排序字段的重复读取。15.8万条自有副本的新旧包交错对照：名称浏览中位636→465ms，时长浏览1459→1200ms，分别约改善27%和18%；首轮完整结果及分数一致，不代表全部AI搜索提速。新包默认独立data，不自动继承旧索引，不覆盖旧包。主库仍为schema6，不要交回旧schema5程序打开。

本轮浏览专项32、既有搜索回归36、基准守卫及完整分页证明81项通过；321次受保护范围矩阵和实际新Worker的归属、CLAP/UCS、精确片段、参考试听及无模型搜索树恢复通过。前端/原生生产源码未变，严格构建通过，其完整测试沿用0400轮证据、未在本轮重跑。没有控制桌面或DAW；真实拖放、设备听感、REAPER接收、完整57项和性能/质量对照仍待验收，不能称所有功能或速度已等同原版。操作见包内 `使用说明.md`，本轮证据见 `docs/verification/2026-09-09-browse-catalog-read.md`，多栏证据见 `docs/verification/2026-09-09-result-columns.md`。0400和0145旧候选仍保留；0325实验候选未晋升。

### 历次增量记录

2026-09-09固定查询复查：59查询及3门控对照、全排名/Top50/第二页证据和2950条未评分听辨行已留存，当前0445包未变。已确认仍需修复结果内关键词语法和父排序、祖先语义上下文、独立包含/排除条件；本地翻译还会把`咔嗒`误译为`I don't know.`并交给CLAP。不能据模型运行成功宣称理解正确或原版效果一致。下一步按这些实际差异修复，证据见 `docs/verification/2026-09-09-search-quality-corpus.md`。

2026-09-09持久搜索树实验包 `portable-candidates/search-tree-reviewed-20260909-01/SFX Desk Personal/SFX Desk Personal.exe` **未晋升，不推荐替换上一候选**。新增完整结果/条件/父范围和视图的保存恢复，三次无模型重启及真实模型/片段/参考试听回归通过；但15.8万条副本空白浏览中位334→1615ms、metal 474→700ms，完整成员身份采集的首屏成本仍需优化。功能验证不能抵消速度回退；旧包保持不变，完整功能和人工门禁仍未完成。证据与限制见 `docs/verification/2026-09-08-persistent-search-tree.md`。

以下保留各轮当时的结果；其中“最新”指对应历史轮次，不是当前候选。

2026-09-08参考输入增量：此前候选 `reference-input-reviewed-20260908-2250` 接入外部音频弹窗、文件选择/拖入、分块传输、后台准备、独立试听和任务关闭/取消/重试状态；后端459、前端551、原生166（3显式忽略）及实际包验证通过。底部裁剪/拖出保留，设备/真实REAPER接收仍未验收。完整历史收据见 `docs/verification/2026-09-08-reference-input-preview.md`。

2026-09-08显式检索筛选增量：最新候选为`portable-candidates/retrieval-reviewed-20260908-2107/SFX Desk Personal/SFX Desk Personal.exe`。接入全部候选、智能筛选（自研）和指定相似度，保存/历史/批量/翻页保留各自执行条件；修复外部参考旧连接回调和异常向量分数提前被裁剪的问题。默认全部候选的24组实库完整排名与改造前一致，58组筛选子集检查通过；自研统计门限不是已知的原版公式或正确率，不宣称完整AI质量/速度达标。最终策略与集成198、向量79、前端390、原生165（3显式忽略）分组通过，新Worker通过真实模型、策略保存恢复、十个自有进程故障恢复及逐样本波形裁剪验证。新包默认独立data，未覆盖旧包；真实REAPER拖放、听感和完整57项仍待验收。详见`docs/verification/2026-09-08-relevance-gating.md`，包内有`使用说明.md`。

2026-09-08历史持久化增量：此前候选为`portable-candidates/history-reviewed-20260908-1946/SFX Desk Personal/SFX Desk Personal.exe`，保留此前裁剪、拖放和检索修正。搜索历史先写独立持久日志，再后台更新主库，显示待写/失败并可重试；异常退出和响应丢失后可恢复，不重跑搜索。15.8万条副本中，主库持写锁300ms时关键词搜索中位504→199ms，结果指纹一致；普通查询p95未改善，不代表完整AI性能达标。最终后端专项63、前端294、原生165（3显式忽略）通过，重新构建的Worker通过故障恢复、真实模型和精确裁剪验收。新候选默认独立新data，不自动继承索引，旧包未覆盖；完整57项和真实REAPER接收仍待完成。详见`docs/verification/2026-09-08-durable-search-history.md`。

2026-09-08数据库与状态增量：上轮候选为`portable-candidates/database-status-20260908-1831/SFX Desk Personal/SFX Desk Personal.exe`，包含此前裁剪、拖放和检索修正。日常读库不再重复迁移；启动状态只查一份，旧响应不会抢回状态，失败的分类统计和初次浏览可以恢复。约15.8万条自有副本测试中，持写锁时的库信息读取中位从323.8ms降到1.8ms，这不是AI搜索总耗时。前端246、原生164（3显式忽略）通过，新包真实模型和精确裁剪验收通过；默认独立新data，不自动带入旧索引，未覆盖旧包。完整功能和REAPER实际接收未验收，详见`docs/verification/2026-09-08-database-hotpath.md`。

2026-09-08请求取消增量：上轮独立候选为`portable-candidates/cancellation-20260908-1745/SFX Desk Personal/SFX Desk Personal.exe`，包含此前外部参考、波形裁剪和拖放修正。前台查询优先于排队的批量查询；搜索、素材波形和批量分别撤销自己的旧任务，预览可停止自建解码进程，运行中的单次ONNX调用仍只在完成后检查取消。修复了新搜索按钮被禁用、旧导入回调抢回界面、背压堵住取消和后台重启误作废请求的问题。前端173、Rust136（三显式忽略）、媒体裁剪100及核心取消99等分组通过；重新构建的Worker在隔离包中通过取消回执、真实CLAP、正常EOF退出与逐样本裁剪验收。未覆盖旧包，新候选默认独立新data，不自动继承旧索引；完整历史异步回执、真实规模性能/质量和REAPER实际接收仍待验收。详见`docs/verification/2026-09-08-request-cancellation.md`，这不是全功能完成声明。

上轮查询分道候选`portable-candidates/multiplex-20260908-1610/SFX Desk Personal/`仍保留，历史证据见`docs/verification/2026-09-08-worker-multiplex.md`。

2026-09-08拖放门禁增量：此前候选为`portable-candidates/intent-20260908-1530/SFX Desk Personal/SFX Desk Personal.exe`，后续候选保留这次修正。拖放先由原生签发短期令牌，已撤销/过期请求不会因为下一次按下而重新有效；取消绑定自己的操作，不误取消其他位置的新拖动。原生结果返回后不再等使用记录写入才允许下次拖动。前端133、Rust79项通过，真实REAPER接收仍待人工验收；细节见`docs/verification/2026-09-08-drag-intent-implementation.md`。本次未覆盖旧包和上轮候选，仍使用独立的新数据目录。

2026-09-08外部参考增量：无需先建库即可选择WAV/MP3/FLAC/AIFF/OGG，在后台准备CLAP参考，完成后明确点击搜索；支持进度、取消、内容缓存和参考查询保存。仅接受最多30MiB、1小时的完整声音，超限拒绝。保存的是带模型身份的声音向量快照，不是源音频；外部文件拖入和参考试听尚未接入。细节、测试范围与解码差异见`docs/verification/2026-09-08-r2-external-reference.md`。

外部参考首次打在独立候选目录`portable-candidates/reference-20260908-1446/SFX Desk Personal/`，后续候选包含它的功能，未覆盖下述原便携包。候选包默认使用自己旁边的新`data/`，不会自动继承旧包索引；不要将空库理解为旧数据被删除。构建可使用`scripts/build-personal.ps1 -CandidateName <新名字>`输出隔离目录，目标正在运行时拒绝覆盖。

2026-09-08增量：搜索节点可返回已有快照、页码和单项选择，同条件/同父范围复用结果，点↻才重查。最近32条节点只存轻量条件；后端仍最多8快照、合计200万行、15分钟，不跨重启保存。批量查询每行一条、最多100条，冻结条件逐条运行；停止仅阻止后续提交，结果不会抢当前视图。相似搜索改变筛选/排序时保留参考，输入新文字或选择文字模式退出参考。

个性化默认中性，常用/冷门仅对相关度排序施加独立`usage-prior-v1`偏好，最多±15%调整RRF分数，不改召回范围或原始CLAP/BM25分数；不是已验证的SoundSeeker原生权重。选项随保存搜索/备份恢复。health计数使用事务修订缓存，双历史表同事务写入；队列和整体轮询仍待优化。验证与未完成边界见`docs/verification/2026-09-08-r2-search-workflow.md`。

可直接运行的个人版位于 `portable/SFX Desk Personal/SFX Desk Personal.exe`，不依赖 REAPER 或其他 DAW。2026-09-07 已接入 SoundSeeker 完成索引的校验迁移、中英文 CLAP/相似音效/RRF 混合搜索、完整描述与 UCS 元数据、库及分类筛选、收藏、后台增量 CLAP/UCS 索引、暂停与恢复、FFmpeg 试听代理与真实波形、文件复制/原生拖放和防覆盖导出。中文经随包本地 Marian 模型翻译，并在结果上方显示译文；翻译不可用时明确提示降级，不假装成功。

“效果与分层”已支持从搜索加入素材、偏移/对齐/裁切/循环、静音/独奏、增益/声像/音高/速度/淡变、可排序效果链、本地预设和参数点自动化。项目在个人数据库中自动保存，撤销/重做保留当前会话的最近编辑。WAV/FLAC/MP3/AAC 后台离线渲染支持混音与单层输出、格式校验、取消和同名文件避让；试听播放的是同一渲染处理链生成的音频，目前不是实时拖动参数即听。

“素材管理”已接入嵌套文件夹、播放列表创建/描述/重命名/移动/删除、同级顺序和列表素材顺序、库收藏、批量标签及收藏备注。列表只保存索引引用，暂时离线的素材保留并显示不可达。搜索工作台可按标签、播放列表、格式、声道和时长筛选，保存执行过的完整查询，并在素材管理中恢复；最近播放、复制和导出记录也在此查看。当前每页 200 个列表素材，箭头与内部拖动调整当前页顺序。

搜索工作台支持相关度、名称、时长和随机顺序，排序作用于整个结果集，不只当前页。翻页使用已执行查询的内存快照，不受尚未提交的输入影响，也不重复运行 CLAP 或重新打乱顺序。“在当前全部结果内搜索”会在上一轮的全部结果中继续检索，支持连续细化和相似音效；取消勾选后重新提交可回到全库。临时范围不写入历史，也暂不支持保存搜索，避免恢复时丢失范围。普通保存搜索继续保留排序与全部筛选，备份格式仍为 v1。

快照最长保留 15 分钟；后台重启、容量淘汰或过期后会明确报错，不会静默扩大全库重搜。最多保留 8 个快照、合计 200 万条紧凑排名记录（数组约 64 MB，不含推理和建集临时内存）。结果过大时需缩小范围。计数是本次结果集的精确条数，不是人工确认的相关声音数。在默认“全部候选”下，语义搜索对范围内有向量的素材全部排序，混合搜索取关键词与语义结果并集；自动或手动策略在完整融合后按原始CLAP相似度筛选，并保留混合搜索的关键词命中。零条不补齐，降低门限不突破父范围；关键词和空查询浏览不应用语义门限。分页保留成员和排名及已执行的筛选统计，但详情/收藏/可用状态读取最新记录；成员被删除时要求重新搜索。名称按 Unicode casefold 排序，时长从短到长、未知时长放最后；每次新搜索的随机顺序可不同。

检索内存缓存与结果快照分开管理：文本编码按完全相同的有序请求缓存，默认容量128条文本行，返回数组不会污染缓存；Python API可用 `ClapRuntime(text_cache_capacity=0)` 关闭。向量行映射最多缓存256代/64MiB，按同事务修订号及矩阵文件身份失效，收藏/目录等仍读取当前筛选状态。单代数组排序、单路RRF和批量快照构造减少重复工作，不通过缩小候选集提速。2026-09-08的服务端大库等价测试及尚未完成的性能/整体验收见 `docs/verification/2026-09-08-r2-cache-implementation.md`。

“素材管理”中的“个人记录备份与恢复”可导出带校验的 `.sfxbackup` 文件。恢复先预览，支持合并或明确替换个人记录；可映射换盘后的素材库根目录，不依赖扫描前后的整数素材 ID。缺失/变化的引用会阻止恢复，已在索引中但暂时离线的素材可以匹配。执行前自动在自有 `data/backups` 保存恢复前备份，恢复使用一笔数据库事务，并拒绝陈旧预览与陈旧集合编辑。范围和操作见便携目录 `快速开始.md`；这不是源音频、模型或向量索引的整库备份。

这仍是向个人本地完整版推进的版本，不能据此宣称完整规格已经实现。实时 DSP、更完整的混响、完整设置、原生交付和恢复验收继续按设计规格推进。当前工作和实测证据见 `docs/verification/2026-09-07-completion-work.md`、`reports/desktop-live-2026-09-07.json`、`reports/studio-ui-2026-09-07.json`、`reports/organization-ui-2026-09-07.json`、`reports/backup-ui-2026-09-07.json`。不同验收报告记录各自测试时的二进制哈希，不将旧报告视作新包的重测。

SoundSeeker 迁移采用一次性只读路径：先等待其首批索引完整生成，再把经过模型空间、向量尺寸和 ID 对齐校验的数据复制到个人版自有索引代次。个人版不会与 SoundSeeker 共享数据库或向量文件的写权限；迁移验证成功后，新增素材由个人版独立增量扫描。

便携版默认将数据库、缓存（包括 WebView 数据）和导出目录放在 exe 旁的 `data/` 中，并从代码层拒绝把数据根设置到 C 盘。项目内 Rust、Cargo、npm、pip、临时目录和构建产物也都通过 `scripts/dev-env.ps1` 固定到 E 盘，不修改系统 PATH。

桌面 AI Worker 由 Windows Job Object 隔离，程序退出或 Worker 单独崩溃时回收其 FFmpeg 子进程。通信请求限制为 1 MiB、响应为 8 MiB，校验 ID/版本/有限数值，异常消息不会无限占用读取队列。失败请求不自动重放，后续新请求可触发重启；一分钟内最多启动三次，防止崩溃重启循环。故障注入验收见 `reports/worker-lifecycle-2026-09-07.json`。中断渲染需要手动重试，尚未完成的临时缓存清理和所有恢复场景仍在后续审计范围内。

同一数据目录现在只允许一个桌面实例及其所属后台使用。重复启动会显示中文说明，不会初始化数据库或将现有任务误判为中断；不同数据目录可以同时打开。进程异常退出后由操作系统释放占用，残留的 `.desktop-owner.lock` / `.worker-owner.lock` 文件不是故障，无需删除。后台会校验本次桌面会话与父进程链，拒绝过期会话；即使桌面已经退出，尚未退出的后台也会阻止第二次恢复。此保护针对本版本的 Windows 进程入口，不会阻止第三方 SQLite 工具或旧版本直接写数据库。

## 已确认的模型接口

| 组件 | 输入 | 输出 |
| --- | --- | --- |
| CLAP 音频编码器 | `float32[1, 480000]`，48 kHz 单声道 10 秒 | `float32[1, 512]` |
| CLAP 文本编码器 | `int64[batch, 77]` token 与 attention mask | `float32[batch, 512]` |
| UCS 分类器 | `float32[batch, 512]` | `float32[batch, 753]` logits |
| UCS 原型池 | 753 个归一化文本向量 | 文本意图与 UCS 分类的余弦相似度 |

LoRA 已合并或折叠进 ONNX 权重。运行时无需原版 LAION-CLAP，也不需要单独加载 LoRA adapter。音频编码器内部包含 STFT、Log-Mel 和 HTSAT，调用方只需提供波形。

## 安装

```powershell
cd E:\zhaoshangqi\AI\soundseeker-model-kit
python -m venv --system-site-packages .venv
.\.venv\Scripts\python.exe -m pip install -e ".[inspect]"
```

提取并校验模型（默认同时复制 FFmpeg 运行依赖，使常见压缩音频解码不再依赖原安装目录）：

```powershell
.\.venv\Scripts\python.exe scripts\extract_models.py
.\.venv\Scripts\python.exe scripts\export_ucs_classifier.py
.\.venv\Scripts\python.exe scripts\inspect_models.py
.\.venv\Scripts\python.exe scripts\verify_artifacts.py --against-source
```

也可不复制模型，设置 `SFX_MODEL_ROOT=D:\soundseeker\models` 直接读取原目录。只需要核心模型且机器已有 FFmpeg 时，可在提取命令后加 `--skip-ffmpeg`。

## 命令行

```powershell
sfx-model-kit info
sfx-model-kit embed-text "A heavy metal door slams shut."
sfx-model-kit match-ucs "A heavy metal door slams shut." --top-k 10
sfx-model-kit classify "E:\audio\impact.wav" --top-k 10
sfx-model-kit classify "E:\audio\impact.wav" --backend numpy --top-k 10
sfx-model-kit embed-audio "E:\audio\impact.wav" --output "E:\audio\impact_embedding.npy"
```

建立独立向量索引：

```powershell
sfx-model-kit index "E:\SFX" ".\indexes\my-sfx"
sfx-model-kit search-text ".\indexes\my-sfx" "A sharp metallic sword impact"
sfx-model-kit search-audio ".\indexes\my-sfx" "E:\reference.wav"
```

CLAP 文本分支使用英文描述；底层 `ClapRuntime` 和以上命令行接口不自动翻译。桌面端由 `LocalTranslator` 将中文转为英文再调用 CLAP，同时保留原文用于关键词通路。翻译 ONNX、tokenizer 和独立哈希清单位于 `models/translation`，由 `scripts/export_translation.py` 从本机已有 safetensors 导出；运行时无需 PyTorch。小型通用翻译模型可能误译音效术语，请查看译文并按需改用英文。UCS 字典同时保留中英文分类、子分类和同义词。

## Python API

```python
from sfx_model_kit import ClapRuntime, UCSModels

runtime = ClapRuntime()
ucs = UCSModels(providers=runtime.providers)

text_embedding = runtime.embed_text("A deep cinematic metal impact")
audio_embedding = runtime.embed_audio(r"E:\audio\impact.wav")

similarity = runtime.cosine_similarity(text_embedding, audio_embedding)[0]
classification = ucs.classify(audio_embedding, top_k=5)[0]
prototype_matches = ucs.match_prototypes(text_embedding, top_k=5)[0]
```

## 音频预处理

- 多声道平均下混为单声道。
- 使用 polyphase 重采样到 48 kHz。
- WAV、FLAC、OGG 等优先使用 libsndfile；不支持的 AAC、M4A、WMA 等格式自动回退到工具包自带 FFmpeg。
- 短于 10 秒时按 LAION-CLAP 常用的 repeat-pad 方式补齐。
- 长于 10 秒时按 10 秒窗口、默认 5 秒步长编码，最后对窗口向量求均值并重新归一化。
- 不做响度或峰值归一化，保留原始相对电平。

## 模型关系

UCS 分类器只适用于 `clap-lora-v3`。不能把它直接接到另一套 CLAP、CLIP 或任意 512 维向量后面。文本编码器、音频编码器、UCS 分类器和 UCS 原型池应作为一整套 embedding space 使用。

`scripts/export_ucs_classifier.py` 会把四层 UCS MLP 完整导出为 `ucs_classifier_weights.npz`。因此 UCS 分类器既能通过 ONNX Runtime 调用，也能仅用 NumPy 计算；测试会逐元素比较两种后端的 logits。

完整拆解结论、复用边界与实测证据见 `reports/MODEL_REPORT.md`；机器可读结构和哈希见 `reports/model_report.json` 与 `models/manifest.json`。

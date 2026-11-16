# 搜索链路重新评估：SoundSeeker 1.1.5 与当前个人版

日期：2026-09-08。状态：**只读源码审计与验收设计；未执行本轮性能、检索质量或 GUI 验收。**

## 1. 结论与边界

1. **当前个人版已经使用 RRF，不是需要“从普通融合改成 RRF”。**实际公式为两个召回列表等权的 `sum(1 / (60 + rank_1based))`。尚未对齐的是查询处理、召回范围、门控、分数解释、个性化和前端工作流，而非算法名字。
2. **相同 CLAP 权重不等于相同检索质量。**原版前端普通搜索请求 `top_k=2000, mode=text/precise, auto_threshold=true, personalization_mode=...`；个人版对筛选范围内的全部向量排序，关键词与语义取并集，没有相似度阈值、自动门控或个性化重排。
3. **全量快照是已经形成的产品契约，不是原版的已证实契约。**个人版的精确总数表示本次快照成员数，不表示“真正相关的声音数量”。原版前端区分返回数组长度与 `total_count`，结果内细化基于该节点已返回的 ID 集合。不能为追求速度静默截断个人版全部成员，也不能把原版 2000 的请求上限误当成分页大小。
4. **流畅度的结构性问题仍在。**首次查询的模型全文件校验、热查询每次重取向量行映射和全量排序、同步历史写入，以及 Rust 单锁 + Python 串行 RPC 的队头阻塞均有源码证据。哪个阶段当前最慢、并发负载下 p95 多高，仍需隔离测量。
5. **原版内部融合细节仍不完整。**二进制能确认 RRF、score-aware、fusion-v2、CLAP gate 等参数名存在，但不能确认默认值、是否启用、顺序或公式。前端源码比官网更接近安装版，但仍不是运行轨迹。

本次只新增本文档。不修改生产代码、测试、模型、缓存资源、原安装或原索引；不启动 SoundSeeker、个人版 GUI、REAPER、浏览器或其他原生应用；不访问剪贴板；不安装；不运行任何实库基准。没有读取 `D:\seekersuoyin` 的实时库状态。只读检查原 EXE 的版本、哈希和少量有界字符串。本文不重复主任务的界面布局、整产品功能规划。

## 2. 证据分级与可复查定位

- **S：当前源码静态事实**。能证明实现路径，不能证明本次运行结果、界面实际呈现或延迟。
- **I：安装版 1.1.5 内嵌资源/字符串事实**。能证明包内内容；条件分支、桥接映射、后端默认值仍需分别确认。
- **H：已有报告**。只描述报告记录的当次环境与样本，不是当前保证。
- **W：当前官网**。只作版本演进参考，不回填 1.1.5 的未知实现。
- **P：待验证假设/建议**。不得写入“已经对齐”结论。

### 2.1 当前源码索引

下文用证据编号和函数名引用这些绝对路径；行号是本次读取时的起始行。

| 编号 | 路径与锚点 |
|---|---|
| S1 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py:24` `fts_query`；`:55` 模型；`:67` 翻译；`:76` health；`:92` filters；`:112` semantic；`:137` page；`:153` search；`:219` RRF；`:240` 历史；`:247` record；`:322` preview；`:439` dispatch |
| S2 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\runtime.py:14` 常量；`:28` ClapRuntime；`:60` 懒加载；`:80` tokenizer；`:93` 文本；`:108` 窗口；`:126` 聚合 |
| S3 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\audio.py:15` 48 kHz/10 s；`:72` 解码；`:91` 重采样；`:110` repeat-pad；`:123` 切窗 |
| S4 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\translation.py:15` 中文判定；`:19` beam_decode；`:62` 初始化；`:83` LRU；`E:\zhaoshangqi\AI\soundseeker-model-kit\models\translation\manifest.json:1` 导出契约 |
| S5 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_store.py:15` 空间；`:24` digest；`:30` DB；`:47` FTS 字段投影；`:66` 校验；`:115` 迁移；`:188` ordered IDs |
| S6 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_indexer.py:17` preprocessing；`:29` jobs；`:79` 扫描；`:108` generation；`:178` 独立模型；`:200` 16 条一批 |
| S7 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_schema.sql:18` FTS；`:21` vector_rows；`:68` 变更失效触发器；`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\db\migrations\0001_initial.sql:35` 基础 FTS |
| S8 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\search_sessions.py:11` 紧凑行；`:23` 容量；`:35` 获取；`:42` 建集 |
| S9 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\organization.py:23` filters；`:46` options；`:235` record_search |
| S10 | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\worker.rs:17` 单 HostState 锁；`:127` 启动；`:207` 读响应超时；`:227` 全请求持锁；`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_worker.py:37` serve 循环 |
| S11 | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\commands.rs:64` spawn_blocking；`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\lib\backend.ts:26` worker_request |
| S12 | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\App.tsx:89` 轮询；`:117` 预览；`:131` 查询；`:480` 计数；`:523` 分页；`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\Studio.tsx:108` 渲染轮询 |
| S13 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\studio.py:265` 后台渲染；`:326` FFmpeg 渲染；`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\index.py:38` 独立 CLI VectorIndex |

### 2.2 安装版证据身份与引用规则

只读确认 `D:\soundseeker\SoundSeeker.exe` 文件版本 **1.1.5**、大小 **80,462,848 bytes**、SHA256 **`4e3a37edb82b64bedf3bdc657f999944c232ee9bfbbba2b2d0f4fe435c4f7839`**。主任务提供并继续维护解包资源；本任务只读使用，没有自行写入或重新解包。以下六个资源的实际文件哈希均与本次更新后的 manifest 条目相符。

资源根：`E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08`。

| 编号 | 绝对路径 | 大小 / SHA256 |
|---|---|---|
| I0 | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\manifest.json:1` | 提供 EXE 身份、resource offsets、hashes、sourceUnchanged |
| I1 | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\index.html:146` | 169427 / `fcbd00bf65d1d9d77e5fa589f5cf580a9e5e100c947f18847e8f13c98c7835c3` |
| I2 | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\app-shell.html:1496` | 335635 / `99d39f25fb4bea97c96afc0c4d41d338bf73906a45882e994eb2fefc703437bf` |
| I3 | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\search.js:1` | 89367 / `d89aad64faf6903a1ce84dcd8f7a3914a14ee4495be1522296556c7796dba862` |
| I4 | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\state.js:1` | 7233 / `dc025375aebd0868c85f140270fe6de7094e185a263e350952e70cc3393ba821` |
| I5 | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\state-core.js:1` | 20188 / `267dba1ba69f5c676c0ceda6851dc9aadea3dcccc4ef426f1144f795a606a897` |
| I6 | `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\sidebar.js:1` | 123018 / `effdede554fa66ed2e06cff299c66c8ed0505db33190e2e6818d6e967ee0084f` |

**根页修正已纳入：**旧 3952-byte `index.html` 是错误 suffix 命中的 hub stub，本文不使用。有效根页的压缩资源 offset 为 **61141066**，title 为 SoundSeeker。`app-shell.html` 是外壳，其 1515 行为音效模块 iframe，不能用它代替音效根页的搜索控件。

I3/I4/I5/I6 是单行压缩源码。下文 `char N` 指解码 UTF-8 后、从 1 开始的 Unicode 字符位置，不是 EXE byte offset，也不是保证等同编辑器 UTF-16 列号；结合函数名查找即可精确复核。资源仅为审计证据，**不得随个人版分发、批量复制代码或用其替换自研界面**。

## 3. 真实安装版的搜索前端契约

### 3.1 模式、请求与结果

| 操作 | 1.1.5 已证实的前端行为（I） | 与个人版的差异（S） |
|---|---|---|
| 普通查询 | I3 `doSearch` char 12771：`POST /api/search`，body 包含 `query`、`top_k:2000`、`mode:"text"` 或 `"precise"`、`auto_threshold:true`、`personalization_mode:"neutral"` 或当前预设；非空时附 filters 数组 | S1 `search` 接受 `hybrid/keyword/semantic/audio`，page limit 默认 200、最大 500；没有 precise、auto_threshold、personalization 参数 |
| 模式选择 | I1 146–152 行 AI/关键词；I3 `setSearchMode`、`_syncSearchModeSeg`：UI 内部为 hybrid/text，需结合 SKU/ready 决定可用模式；I5 保存模式偏好 | “AI”不是前端发 `mode:"semantic"`；个人版三个文字模式不能直接当成原版三个模式 |
| 排名预设 | I1 179–190 行：`boost` 常用浮上、`neutral` 中性（默认）、`demote` 冷门浮上；I3 `setPersonalizationMode` char 5035 持久化并通过 `_forceResearch` 重新发起查询 | 个人版记录播放/收藏，但 S1 排序不读取行为统计；因此仅有历史记录不等于已经个性化 |
| 置信度/“信任”滑杆 | **未在已读有效根页、search.js、state.js/state-core.js、sidebar.js 中发现搜索置信度滑杆及其数值映射。**已确认的是自动阈值请求与三个个性化预设。根页 539/552 行 range 是变速/监听音量，不是搜索排名 | 不能声称原版存在某个 0–100 滑杆、默认阈值或线性映射。该项需额外实际安装版源码证据；官网门槛文案不补足此缺口 |
| 语义结果内精搜 | I3 `_drillIntoCurrentNode` char 20273：`POST /api/search/refine`，`query,file_ids,top_k:2000,auto_threshold:true,parent_query,personalization_mode`，可加 filters；`parent_query` 是祖先到当前节点 query 拼接，file_ids 来自父节点已返回结果 | S1 `within_session` 用完整父快照 ID 交集，文本编码仅用新 query，没有父查询文本上下文。两者均不是“只筛当前 DOM 可见行”，但父集合本身不同 |
| 关键词结果内筛选 | I3 `_drillKeyword` char 25821：在父 `results` 数组上运行 `_filterResultsByKeyword`，不发检索 RPC；保留父顺序并建子节点 | 个人版再次请求 worker，对完整父快照与 SQLite 关键词结果取交集，再按当前排序建新快照；范围、延迟和排序都可能不同 |
| 相同查询返回 | I3 `doSearch` 查找同 query、同 kind、无 parent 的已有节点；filters 相同直接 `selectSearchTab`，不同才重查；`selectSearchTab` char 41705 恢复节点状态 | 个人版相同新查询会重新读 DB、推理和建集；只有用 session_id 翻页才复用排名。原版“再次搜很快”可能是节点复用，不等于热推理速度 |
| 库内筛选 | I6 `_applySearchLibraryFilter` char 70028、`selectLibrary` char 70441：在搜索态用已召回数组按 library key 再过滤，并更新列 | 个人版 libraryId 是召回前的全库 SQL 条件。某个库中的结果可能在原版 surface 集合之外，不能直接比较两个结果数 |
| 批量查询 | I3 `performBatchSearch` char 33259：逐个 await，固定 precise/2000/自动阈值/个性化；本函数 body 未附 activeFilters | 未证明是批量并行推理，亦不能假定继承所有普通查询筛选。个人版没有对应批量端点 |
| 外部参考音频 | I3 `startAudioSearch` char 76581：本地桥接 `search_audio`，`audioBytes,fileName,maxResults:30,minScore:null`；路径入口 `handleAudioSearchDropPaths` char 80549 调 `search_audio_by_path`，`path,maxResults:30,minScore:null` | S1 只接受已有 `reference_id`，无外部路径/字节检索端点；已有向量时直接取向量，否则重新编码文件；排除自身 |
| 外部音频限制 | I3 接受 wav/mp3/flac/aif/aiff/ogg，通用选文件门槛 30 MiB，本地 sidecar 字节入口再限制 10 MiB；路径入口在该前端函数没有同样尺寸检查 | 不能把官网 30 MB 或一分钟限制推为本地所有入口的统一后端限制；路径入口后端限制未知 |
| 场景分层 | I3 `doSceneSearch` char 16990 首先对 sidecar 返回 unsupported；非 sidecar 才走 `/api/agent/scene` SSE | 包里有函数不代表安装个人版可用。不得为了“本地完整对齐”误把服务端功能列成已支持 |

**桥接边界：**I5 `api`（char 7206 附近，唯一函数名）在 sidecar 下调用 `routeEndpoint` 的 personal handler，经 in-process invoke 分发；未声明端点 fail-closed，不退回网络请求。该文件依赖的 `endpoint-routes.js` 此次未读到，所以上表普通查询与精搜字段是 **JS 调用契约**，不是已确认每个字段原样到 Rust 后端的证据。外部音频的直接 invoke 参数则在 I3 内可见。SKU 条件只用于理解可用性，不涉及绕过。

### 3.2 筛选语法、计数与虚拟列表

- I3 `_buildApiFilters` char 55756 生成 `{type,op,value?,values?,min?,max?}` 数组。相邻 `FILTER_DIMENSIONS` 明确包括 keyword_include、keyword_exclude、cls_catshort、duration、sample_rate、channels、format。个人版 S9 是固定字典，支持 libraryId/ucs/extension/tag/playlistId/favorite/channels/minDuration/maxDuration，没有采样率或通用条件运算符。
- I3 `_lexKeywordQuery` char 23114 到 `_keywordAtomMatches` char 25233 为**结果内客户端关键词语法**：逗号/中文逗号/OR、排除减号、括号组、引号短语、尾部星号；普通英文词按 token 匹配，显式星号为前缀，CJK/短语可走 substring；支持 CamelCase 拆词，忽略独立文件格式词。不能据此断言原版后端 FTS 实现完全相同。
- I3 `_KEYWORD_FIELDS` 涵盖 file_name、sm_description、sm_keywords、sm_category/subcategory/designer/recordist，以及 UCS/derived/cls 分类字段。个人版 S5 将元数据投影成 5 个 FTS 列；部分字段只留在 metadata_json 或被 fallback 选择替代，不是逐字段等价搜索。
- I3 `_renderResultCount` char 6580 用 `results.length` 与 `total_count` 分开显示；总数更大时显示 surface/库总数，tooltip 把 total 解释为关键词库匹配数。**这只是前端文字与分支，精搜/AI/audio 的后端 total_count 是否同义未证实。**没有 total_count 的分支只显示返回数组长度。
- I3 普通查询没有 offset/page 参数，结果先完整存入节点 `results` 和 `fileIds`；I4 `makeColumnState` char 1157 有独立 `vscroll` 的 spacerTop/spacerBottom、scrollHandler、rafId、lastRange，列还保存滚动位置、选择、排序和 activeTabId。它描述的是**已返回集合的虚拟呈现状态**，不是个人版每次取 200 条的 server snapshot paging。
- I1 834 行引用 `js/table.js`，此次该渲染模块未读到：不能声称已验证实际 row height、overscan、DOM 节点数量或帧率。主任务可据此追踪渲染，本文不重复实现 UI。
- I3 `_rehydrateCurrentView` char 9744：in-process 元数据补齐最多 2000 IDs、节流 1500 ms，走 `/api/history/snapshot/resolve`；`_mergeHydration` 按 ID 更新波形/索引状态，只填补缺失的物理/分类字段，保留已有排名/成员。非 in-process 的缩略图 prefetch 也是最多 2000。不能拿 hydration 延迟当新搜索延迟。
- I3 为普通搜索提供 250 ms 后出现的 searching hint、过期列/节点响应保护；AI 未 ready 会挂起 pending query。I1 1375 行附近有 ready 后重试逻辑。个人版 S12 也有 sequence/active 标记，但这些只丢弃陈旧显示结果，不能取消已经排队的后端工作。

## 4. 当前模型、向量与检索实现

### 4.1 模型和查询预处理

**文本（S1/S2/S4/S9）：**最多 1024 字符，trim；中文判定范围 `U+3400–U+9FFF`，命中则整个查询送本地中译英，仅用于非 keyword 且非 reference 查询。CLAP tokenizer 固定 77 tokens，pad ID=1；输出 512-D float32 L2-normalized 向量。代码没有添加声学 prompt 模板、同义词扩写、多查询 ensemble 或 query-embedding LRU。长英文会 tokenizer 截断；UTF 扩展汉字、拟声词、品牌名、中英混合和否定语义需单独测试。

**翻译（S4）：**本地 MarianMT `Helsinki-NLP/opus-mt-zh-en`；source 256 tokens、target 96、beam=4；校验四个资源 SHA 后创建两个 CPU ORT session，各设置 intra-op 4。每步重复 encoder memory，并向 decoder 提交完整历史 decoder_ids；源码没有 KV/past cache。beam 包含 mask pad/placeholder、首步禁止 EOS、完成候选长度归一化、满 beam 早停等自有实现。`lru_cache(maxsize=128)` 只缓存译文，首次初始化或新中文描述仍付全部成本；英文直通。参数相似不证明其译文逐句等同原版 Rust Marian 解码。

中文翻译失败时个人版设置 warning：semantic 路径不给原中文假装生成英文语义结果；hybrid 可保留关键词结果并显示 warning。原 EXE offset `0x3cd6ad0`、`0x3cd6b72` 包含 Marian 缺失/失败时中文原样透传的日志文案；这是另一条可能的原版降级路径，但其实际启用条件未运行确认。不要为“复刻”取消个人版的显式告警。

**音频（S2/S3/S6）：**SoundFile 读 float32 多声道后平均成 mono；备用 FFmpeg 解码。重采样到 48 kHz；10 s/480000 samples 窗口、5 s hop、最后补一窗；短音频按整次 repeat 后补零至目标长度，而不是一律纯零填充。逐窗编码/归一化后均值再归一化，preprocessing ID 为 `clap-lora-v3-mean-10s-hop5-v1`。长素材短事件可能被均值稀释是 **P**，需时段标注质量集验证；原版音频聚合方式未由本次 frontend/字符串证明。`aggregation="first"` 当前仍先算全部窗口，不能把改此参数当成首窗快速路径。

**模型校验（S5）：**SPACE=`clap-lora-v3`，ENCODER=`clap-audio-v2-b1fix`。首次 `models()` 会 SHA256 遍历 manifest 的全部文件，而非仅文本查询所需文件。CLAP session 懒加载；provider 在 CUDA 可用时优先 CUDA，否则 CPU，不能把 CUDA 可用或实际使用视作当前已验证事实。索引线程另建 runtime（intra-op 2）与 UCS，和交互搜索不共用模型实例；两者同时工作仍争用 CPU/内存带宽/磁盘。

独立 CLI 的 S13 `VectorIndex` 是 mmap npy + argpartition top-k，没有上述翻译/FTS/历史/快照/RPC 路径。只测该 CLI 不足以验收桌面搜索。

### 4.2 向量内存与 generation 映射

- S5 导入要求 vectors_complete、空间/encoder ID、模型哈希、文件大小、向量归一化、ids 唯一性与 vector_state=1 成员一致；按 ids.txt 顺序映射到本地 file_id，而非依赖 SQL 默认顺序。这是重要已有保护。
- S1 `_semantic` 缓存的是按 generation ID 的 **只读 memmap 对象**，不是完整过滤结果，也不是已读入物理 RAM 的承诺。每次新查询重新 `SELECT row_index,file_id ... ORDER BY row_index`/fetchall，在 Python 构造 relevant，再对整个有命中的 generation 做矩阵点乘，最后筛位置。
- 没有命中的 generation 跳过点乘，但在此之前仍检查、映射并读取其映射表。单一巨大 generation 的窄库/窄父范围仍可能计算整矩阵。每代 stable argsort、跨代 dict 去重+排序，再 RRF dict+排序和 snapshot Python 循环，均不是 ANN 或有限候选 top-k 查询。
- 157,518 × 512 × 4 = **322,596,864 bytes，约 307.7 MiB**，只是向量数据量，不含 OS page cache、映射表、allowed set、Python pairs/dicts、scores、模型和临时空间。2,000,000 条 snapshot 紧凑行 ×32 bytes=64,000,000 bytes；不等于进程内存上限。
- S6 每 16 条成功结果创建一个 active generation，小代不会在该路径合并；旧行被删除后旧 generation 也未在该路径退休。约16万自建向量可形成约一万代，和单代导入的 16 万样本在 SQL 次数、文件句柄和页缓存局部性上完全不同。这是结构推导，**不是测得的运行结果**。
- 不能直接“用 generation ID 永久缓存 row→file 映射”：S7 变更触发器会删同一 active generation 的 vector_rows；S6 提交也会删除旧 file_id 映射，generation ID 没变却 membership 变了。必须有映射修订/失效机制、DB 一致快照和原子发布；新查询看到新代，旧结果 token 保持成员。
- 当前 changed-file 失效已经由 S7 触发器实现，不应误报“扫描发现修改却永不重新编码”。剩余边界：文件 size/mtime 均未变化的内容修改无法从该扫描条件识别；imported modified_ns=0 的首次补齐为特殊分支，需要明确测试而非猜测。
- memmap cache 仅导入后显式 clear，未见容量/LRU 退休处理；搜索时只检查 active 代的 space/dimension/初次映射大小，不重新核对每代 preprocessing/model hashes。存量混合预处理代与文件运行中损坏应进入失败封闭测试，不能通过忽略 manifest 解决。

### 4.3 RRF、候选与分数

个人版执行链（S1）：

`新查询 → 可选翻译 → DB read transaction → fresh allowed IDs → 父快照交集/排除 reference → 中文原文与译文的 FTS 命中合并 → 文本/音频 embedding → 全量 semantic → RRF → 完整排序 → snapshot → 两处历史写入 → 页面详情 → 响应`

关键词 FTS 使用 unicode61、未显式 BM25 列权重。普通空白词被改成带引号的前缀词 AND，最多 32 个词；引号/大写 AND OR NOT/字段语法则原样提交。`metal` 默认也是 prefix，与 I3 结果内英文精确 token 规则不同；逗号 OR、排除 `-word`、CamelCase 的解释不等价。中文原文与译文取同 file_id 的最大 BM25 分，再和 fallback FTS 表的分数合并排序；不同查询/不同表 BM25 的可比性没有校准证据。

两召回列表各按名次给分，原始 cosine/BM25 的幅度没有参与 RRF，只有名次参与。即使 semantic/audio 单一路径，公共 `score` 仍为倒数名次；原始 cosine 在 `semanticScore`。它不是概率、不是“相似度百分比”，不应拿 `score × 100` 伪装置信度。

EXE 有界 ASCII 字符串证据（仅名称，不推断默认值）：

- offset **`0x3d0db88`**：`SOUNDSEEKER_RRF_K`、`SOUNDSEEKER_RRF_SCORE_AWARE`、`SOUNDSEEKER_ZH_SCORE_SCALE_FIX`、`SOUNDSEEKER_FETCH_K_C1/C2`、`SOUNDSEEKER_FETCH_K`。
- offset **`0x3d3890f`**：`SOUNDSEEKER_FUSION_V2_ENABLED`、ALPHA_TRIGGER/HIGH、BM25_TRAP_TEXT/CLAP/PENALTY、CLAP_FLOOR/FLOOR_BONUS、CLAP_GATE_ENABLED/THRESHOLD、REL_GATE_BETA。
- offset **`0x3cd6b47`**：进程内 MarianMT beam4 就绪日志片段。

与这些能力线索相比，个人版只有固定 k=60 的等权 RRF、无门控/score-aware 分支。**不能据参数名反推出原版权重/阈值，更不能未经 A/B 就认为添加 penalty 必然更准。**

## 5. 性能剩余项：事实、历史样本、待测假设

| 优先级 | 证据与影响 | 有界候选改进（P，尚未实施） |
|---|---|---|
| P0 测量契约 | S1 elapsedMs 从 Python search 进入开始，到页面构建前返回；不包含 Rust 等锁、进程启动、IPC 编解码、前端渲染或后续 preview。报告显示 10 ms 翻页不能证明点选到出声顺畅 | 分开记录 submit→Rust enqueue→lock acquired→worker start→translation/model verify/load/embed→SQL IDs/map/dot/sort/fusion/snapshot/history/hydrate→JSON→render→audio-ready |
| P0 队头阻塞 | S10 `WorkerHost.request` 从启动到等待响应持同一个 Mutex；Python serve 收一条、dispatch 完、写回后才读下一条。spawn_blocking 只移出 async executor，不使服务并行 | 先可取消的有界队列、合并低优先级 polls、最新查询优先；再设计搜索/预览独立执行通道。不能只删 Mutex：response ID 对应、service 状态、sessions/translator 并发安全都需重设计 |
| P0 冷预览 | S1 preview 同步 FFmpeg 转整文件，最多等待180 s，再遍历整预览生成最多600峰值；缓存命中可直接返回。快速改选只 active=false，并未取消老请求 | 短预览/渐进峰值、可取消预览任务、按源身份缓存；不要为降低延迟复用错误素材预览 |
| P1 polls/jobs | S12 每轮 jobs→health→listLibraries，完成后3 s再轮询，不会单链无限叠加，但持续占 RPC；health 的 DISTINCT vector count 不一定轻。Studio 开启时还有1 s render_history。索引/渲染本体有后台线程，并非每个 job 都串行做完才返回 | 状态事件或快照缓存、不可见/无活跃任务降频、低优先级请求去重；保留真实索引进度与错误 |
| P1 模型冷启动 | S5 首次全 manifest 哈希；S2/S4 懒加载 session，中文另有 translator hash+两 session。模型 ready 不能仅以 manifest 存在或 health translationAvailable 判断 | 独立 models verified/loaded/warmed 状态；明确的可回滚 warm-up；校验缓存必须有完整性/版本失效规则，不可简单删除校验 |
| P1 热查询 | S1 每次 fresh allowed IDs、每代 mapping fetchall、full dot、多轮全排序/Python对象；相同文本不缓存 CLAP embedding | 先等价优化映射与批量 hydration，再按模型+tokenizer+translation+preprocessing 身份做小型 query cache；不缓存收藏/可用性结果。ANN/截断会改变候选契约，须另行批准 |
| P1 generation 碎片 | S6 16条一代、缺少 compaction/retirement；单代导入报告不能代表从零建库 | 原子合并活跃映射、保持 file IDs/分数/旧 token，安全退休与引用计数/缓存回收；失败保留旧代，不触碰原索引 |
| P1 同步历史 | S1 240/243 及 S9：每次普通有 query 的查询执行两次独立 SQLite写事务，后续还要取页面。S5 connect timeout=30 s；不能把等待写锁算成向量运算慢 | 合并历史事务或独立可靠写队列，定义退出 flush/崩溃丢失容忍；禁止分页重复写历史 |
| P2 内存和生命周期 | 8会话、2m行是紧凑快照限制，但容量校验在召回/排序之后；大 Python 中间结果先分配。memmap 不保证全部驻留，后台模型另占内存 | 大库预先资源预算、映射与快照分别限额；chunked exact score/排序需保护完整成员，不以静默少结果避险 |

**已有优化不要重复做：**09-08 的 eager full-catalog audio_details join 已在当前 S1 移除：先读 IDs，只有依赖详情的 filter 才 join；name/duration 仅针对完整命中集合按500批取排序字段。仍保留 fresh metadata，不是新增“长效目录缓存”。

### 5.1 历史报告的可用范围

H1：`E:\zhaoshangqi\AI\soundseeker-model-kit\reports\search-profile-2026-09-08.json:1`。

- 报告记录 11 组 before/after 全成员与有序分数哈希一致、36项指定回归通过；本任务没有重新执行这些测试。
- 单样本 before→after：关键词 warm-new 1023→393 ms、1344→608 ms；process-cold 867→723 ms；语义 process-cold 4929→4306 ms；warm-new 2076→1501 ms、1696→1885 ms；warm-repeat 1629→2533 ms。语义结果并非一致提速。
- after process-cold semantic 的 cProfile：models≈2170 ms，其中 verify_models≈2169 ms、23次 file_digest≈2159 ms；embed_text≈896 ms；_semantic≈429 ms。warm-new 两例 embed≈401/382 ms、_semantic≈452/424 ms，其中映射 fetchall≈169/170 ms；snapshot put≈102/207 ms。**cumulative 是嵌套时间，不可直接相加当独立阶段。**
- `scripts/profile_search.py:14` 硬编码旧 QA data；`:35` 构造真实 DesktopService，仍会写该 QA 的 schema/job 状态/历史；矩阵可指向 portable 下个人数据的只读文件。这不是“全程无写入脚本”，也不是可随意对任何库运行的通用基准。本次没有运行。
- 所谓 cold 是新进程/service/runtime，不是清空 OS page cache；cProfile 开启、机器负载未受控、一例一修订单次顺序样本。没有中文、Rust排队、并发建库、打包启动或实时播放测量。

H2：`E:\zhaoshangqi\AI\soundseeker-model-kit\reports\search-catalog-2026-09-07.json:1` 记录当次 157738 files/157518 vectors、3065 个 metal door、冷语义4298 ms/语义翻页12 ms。它是旧的隔离副本测试；不用于推断现在原库向量完成状态、当前性能或正确声音比例。

H3：`E:\zhaoshangqi\AI\soundseeker-model-kit\docs\verification\2026-09-08-core-workflows.md:13` 和 `E:\zhaoshangqi\AI\soundseeker-model-kit\reports\search-ui-2026-09-08.json:1` 的 UI验证是451条隔离元数据库的工作流检查，不是检索审美/真实 CLAP 质量证明。

## 6. 现有测试覆盖与缺口

| 文件 / 起始行 | 已有源码断言 | 不足以证明 |
|---|---|---|
| `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_performance.py:29` | 不再 eager detail join；跨500批完整排序；fresh filters；active generation/mapping更新 | 没有严格 p95 计时断言、原版质量oracle或RPC负载基准 |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_sessions.py:18` | 四模式完整排序、稳定随机分页、父全集交集、分页不编码/不写历史、过期fail-closed、容量 | 没有原版2000 surface/阈值/父文本上下文对照；不是实际听感 |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_desktop_service.py:9` | FakeRuntime、3条迁移fixture；有序IDs、过滤、自身排除、中文失败告警、变更失效 | FakeRuntime恒定向量不能评价材质/动作/距离/混响语义 |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_translation.py:42` | 可选真实本地测试检查一句门声译文含metal/door、cache hit；有beam边界单测 | 单句关键字命中不证明动作否定/术语保真、全句相同或原版beam等价；模型不存在会skip |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_runtime.py:18` | embedding shape/norm、UCS prototype/分类和logits一致性 | 合成tone与分类不是SFX检索相关性榜单 |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_desktop_indexer.py:12` | fake runtime增量保留ID/收藏；修改文件重编码；删除后不可见 | 十万文件从零建库、1万碎代、混合预处理版本与长期内存稳定 |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_worker_protocol.py:1`；`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\worker.rs:259` | 协议边界、ID校验、大小限制、重启预算 | 无搜索/预览/health竞态公平性、取消延迟、排队p95证据 |

## 7. 可执行验收矩阵（执行需另行授权）

### 7.1 先冻结目标与数据，不把假设变成通过

分两个发布门：**A=等价性能优化**，必须保持现有全量/排序/失败封闭契约；**B=1.1.5 行为对齐**，明确引入 surface/阈值/个性化后才允许结果变化。两者不可混成一个 before/after “哈希不等但更准”的结论。

数据集需放在独立 `E:\zhaoshangqi\AI\soundseeker-model-kit\acceptance\<run-id>`，本轮不创建：

- F0：可手工穷举的合成向量/元数据fixture，含同分、负分、无向量、离线、重名、重复路径、空查询、布尔词、CJK和多代映射。
- F1：锁定约16万×512的隔离副本，所有 matrix/ids/DB/测试音频均在 fixture root 内，不引用 live portable 数据或 D盘；附模型、预处理、排序规则和文件哈希清单。拒绝仅凭目录名字认定隔离。
- F2：至少120个真实声音设计意图、其中40组成对中英文；覆盖对象/材质/动作、环境/距离/混响、拟声词、否定、宽泛词、库中不存在、长素材短事件；另20条参考音频。由至少两位音效设计师对匿名候选作0–3级判断，分歧复核；冻结 tuning/test 划分，不在test上调阈值。
- 原版oracle：未来单独获准后提供同素材、同原版1.1.5、同query/filters/preset的结果与译文/分数（若可见），先 neutral，再 boost/demote。当前不启动原版取得oracle；只有现有资源不能填出它的榜单。
- 性能环境：记录CPU/RAM/磁盘/电源模式/OS/ORT/provider/线程数/模型hash/代数与分布/后台负载/源码hash。先5次warm-up，再每场景至少100个样本、跨3轮随机AB/BA；cold-process至少30次独立worker，每次首query；OS-cold单列，不为测试擅自清缓存/重启电脑。

指标：新查询端到端 p50/p95/p99；worker处理与queue wait分开；TTFR（提交到可交互首屏）、preview-ready（选中到可播放）、模型verify/load/embed、RSS/handles/读写字节、分代数量；质量用 nDCG@20、P@10、Success@5、标注候选池 Recall@20、原版 top20 overlap/位置一致性。Recall分母必须注明是已标注候选池，不得说全库绝对召回率。

### 7.2 矩阵

下表数值是**待主任务确认的发布目标**，不是当前测量值。既有规格要求关键词热首屏<150 ms、约16万精确余弦<1 s（不含首次加载）；见 `E:\zhaoshangqi\AI\soundseeker-model-kit\docs\superpowers\specs\2026-09-02-sfx-desk-personal-design.md:367`。将它们操作化为p95需要明确计时边界；总交互门槛与纯dot门槛都记录，禁止偷换。

| ID / 数据 | 精确操作与运行入口 | 判定 | 当前状态 |
|---|---|---|---|
| A01 / F0 | 下节pytest选择集，四模式 × relevance/name/duration/random；>1000命中；limit=1/200/500，多页 | A门：成员/排序/分数组完全一致；每页无重复；sort/hash正确；不使用耗时阈值冒充质量 | 有既有测试；本次未运行 |
| A02 / F0 | 父快照第一页外命中；session过期/淘汰/worker重启；reference自己不在结果；筛选未提交后翻页 | 全父成员交集；无扩大全库；旧token不重跑模型/写历史；无scope泄漏 | 多数已有测试，精确定位见第6节 |
| A03 / F0 | search→修改收藏/UCS/时长/available/同代vector_rows→新search→旧token page | 新查询见新状态；旧token成员不变；删除旧成员必须明确失败；cache不得只认generation ID | 当前部分覆盖；任何映射cache上线前补齐 |
| A04 / F1 | 下节driver，keyword金属门/metal door/wind/water，cold、warm-new、warm-repeat、token page | worker热新关键词p95≤150 ms；page≤50 ms；新查询端到端额外开销单列；不能用重复节点或page替代新查询 | driver可运行；F1未准备/未测 |
| A05 / F1 | semantic英文短/长query、hybrid、reference向量查询；分别全库与1%范围；中性 | 热新query worker p95≤1000 ms；端到端TTFR≤1200 ms为建议；单独报告dot、映射、排序、历史 | 未测；旧报告不构成通过 |
| A06 / F1+F2 | 新进程英文→首结果；新进程中文→首结果；同句/不同中文句热查询 | 建议cold英文≤5 s、中文≤8 s；中文热TTFR≤2 s；无可见假成功/错误降级；记录load与translation占比 | 本地中文基线缺失，目标需评审 |
| A07 / F1 | 固定16万向量分别1代/100代/每代16行；加删映射/retire→再查，连续100轮 | A门全排名相同；warm p95相对单代≤1.2倍建议；稳态无单调handle/RSS增长；退休映射可回收 | 需新隔离fixture；不能用导入单代报告代替 |
| A08 / F0/F1 | 先cold preview长音频、20 ms后发search、随后health/jobs；反向顺序再测；后台索引/渲染各测一次 | 使用Rust调用边界的测试driver；建议search排队p95≤100 ms、取消确认≤100 ms；总search≤idle的1.5倍；无错ID响应、无孤儿作业 | 需新headless Rust RPC负载测试；Python直调不覆盖Host锁 |
| A09 / F0 | 快速20次选不同音频再搜索，旧preview失败/超时；重复选择缓存命中；无GUI用RPC复现 | 旧请求可取消或去重、不延迟最新请求；身份不串；建议warm preview-ready≤150 ms；cold≤1 s为建议，长文件另列 | 存在身份测试，无排队时延验收 |
| B01 / F2 | 短/长/中英/拟声词/不存在query × keyword/AI；原版neutral相同参数 | P@10、nDCG@20不低于原版均值0.02以上；配对bootstrap95%下界≥-0.02建议；关键声音类Success@5无漏失；“完全相同”另需逐query ID/顺序/过滤一致 | 缺原版oracle与qrels，不可宣称同等质量 |
| B02 / F0/F2 | 固定权重/tokens/窗口，比较原query→translated text→token IDs→embedding→候选→fusion | 同输入同实现的token必须相同；跨runtime embedding max_abs≤1e-4、cos≥0.99999为预设待校准；near-tie单列，不掩盖高分错位 | 需低层oracle；当前只见模型/前端契约 |
| B03 / F0/F2 | 不存在/宽泛query；切auto门控及各拟定阈值；top-k上限前后；keyword-only候选 | 明确catalogCount/vectorEligible/aboveGate/returned/page各计数；固定分数下升阈值不增成员；空结果不凑数；默认值有实证 | 个人版当前没有此参数；先批准B门变更 |
| B04 / F2 | 完全同一查询的neutral/boost/demote，重置或锁定历史；不同语言同意图 | neutral不受行为偏好影响；另外两模式按批准契约变化且可恢复neutral；不把个性化当CLAP质量 | 原版只确认前端预设，后端规则待证 |
| B05 / F0/F2 | 原版父surface IDs与个人版完整父快照分别精搜；父文本存在/移除A/B；关键词精确/星号/逗号/减号/CamelCase | 两种范围明确标名；不得将当前scopeTotal换成surface而不告知；独立测试语法、排序与父文本的作用 | 决策门；不静默改既有范围契约 |
| B06 / F0/F2 | 已有reference、外部path/bytes、长文件短片段、混合采样率，均仅测试自有音频 | 格式/尺寸/时长限额一致且错误可恢复；原素材不改；同预处理比向量；无模板性假准确 | 外部检索API尚未实现；需批准后补测 |
| W01 / 合成响应 | 2000/10000/160000条响应模型，hydration后排名不变；切列/滚动/陈旧响应 | headless数据模型测试先做；DOM虚拟化与输入到帧延迟须主任务未来另行获准；不得把数组赋值耗时当流畅UI | 本任务不做UI或浏览器测试 |

### 7.3 已存在、可直接运行的合成回归命令（本次未执行）

这些命令会写新的 E盘测试目录，**仅供后续获准的验收使用**；不要在本轮只写文档权限下执行。固定原有解释器，不安装依赖，不引用live数据，不运行任何GUI测试。`--basetemp` 必须是每次新的子目录（pytest可能清理它）。

```powershell
Set-Location -LiteralPath 'E:\zhaoshangqi\AI\soundseeker-model-kit'
$run = Join-Path (Get-Location).Path ('acceptance\synthetic-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path (Join-Path $run 'temp') -Force | Out-Null
$env:TEMP = Join-Path $run 'temp'; $env:TMP = $env:TEMP
$env:PYTHONDONTWRITEBYTECODE = '1'; $env:PYTHONPATH = Join-Path (Get-Location).Path 'src'
$env:OMP_NUM_THREADS = '4'; $env:OPENBLAS_NUM_THREADS = '4'
& '.\.venv\Scripts\python.exe' -B -m pytest -q -p no:cacheprovider tests/test_search_performance.py tests/test_search_sessions.py tests/test_desktop_service.py tests/test_desktop_indexer.py tests/test_worker_protocol.py --basetemp (Join-Path $run 'pytest')
```

真实runtime/translation测试需另行批准模型推理；分别运行 `tests/test_runtime.py`、`tests/test_translation.py`，skip必须报告为未验收，不能计入通过。现有 profile_search.py 仅用于复查旧基准方法，不建议在新验收中复用硬编码旧QA路径。

### 7.4 可运行的新查询/分页/质量采样器（文档内代码，不是新增工具）

这是**独立原创的未来验收入口**，本次仅静态检查语法，不执行。直接将代码块中的 heredoc 交给既有 Python，无需创建脚本文件。前提：审批并准备独立fixture root，含 app.sqlite3、全部自有向量、`ACCEPTANCE_FIXTURE.json`、`queries.jsonl`；不准备时必须失败停止。

fixture manifest 至少 `{"isolated":true,"liveData":false,"fixtureId":"frozen-id"}`，同时另存可审核的来源/哈希清单。queries 每行形如 `{"id":"Q01","params":{"query":"heavy metal door slam","mode":"semantic"},"judgments":{"17":3,"29":0},"referenceTop20":[17,29]}`。IDs应是真实fixture IDs；上例仅说明格式。可省略judgments，但输出质量将为null；未完整标注top20时不把未知项当不相关。真正模型质量需F2人类标注，不用合成向量伪装听感。

设置 `SFX_SEARCH_ACCEPTANCE_ROOT` 为 acceptance 下已审计独立子目录，并采用上节 E盘 TEMP/TMP/PYTHONPATH/线程环境；不要设为旧QA或portable。默认3轮是冒烟而非p95，正式验收设置 `SFX_QA_CYCLES` 至足够样本数。首轮首项是process-cold query（OS缓存未知）；第2轮用作warm-up，不计入正式热统计；正式前再按7.1要求确保至少5次warm-up。

```powershell
$env:SFX_SEARCH_ACCEPTANCE_ROOT = 'E:\zhaoshangqi\AI\soundseeker-model-kit\acceptance\search-fixture-v1'
$env:SFX_QA_CYCLES = '3'
@'
import hashlib, json, math, os, sqlite3, sys, time
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
project = Path(r"E:\zhaoshangqi\AI\soundseeker-model-kit").resolve()
root = Path(os.environ["SFX_SEARCH_ACCEPTANCE_ROOT"]).resolve(strict=True)
boundary = (project / "acceptance").resolve()
if root == boundary or not root.is_relative_to(boundary):
    raise ValueError("An isolated acceptance subdirectory is required")
manifest = json.loads((root / "ACCEPTANCE_FIXTURE.json").read_text("utf-8"))
if manifest.get("isolated") is not True or manifest.get("liveData") is not False:
    raise ValueError("Missing isolation contract")
database = (root / "app.sqlite3").resolve(strict=True)
if not database.is_relative_to(root):
    raise ValueError("Database escapes fixture")
with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as connection:
    matrices = [Path(row[0]).resolve(strict=True) for row in connection.execute(
        "SELECT matrix_path FROM vector_generations WHERE state='active'")]
    if any(not path.is_relative_to(root) for path in matrices):
        raise ValueError("Vector files must be isolated, not live references")
    counts = dict(connection.execute("SELECT 'files',count(*) FROM audio_files"))
    counts["mappedRows"] = connection.execute("SELECT count(*) FROM vector_rows").fetchone()[0]
    counts["activeGenerations"] = len(matrices)
cases = [json.loads(line) for line in (root / "queries.jsonl").read_text("utf-8").splitlines() if line.strip()]
if not cases:
    raise ValueError("Frozen query cases are required")
for case in cases:
    params = case["params"]
    if set(params) - {"query", "mode", "filters", "sort"} or params.get("mode") not in {"keyword", "semantic", "hybrid"}:
        raise ValueError("This driver does not open reference audio or arbitrary RPC methods")
cycles = int(os.environ.get("SFX_QA_CYCLES", "3"))
if not 3 <= cycles <= 1000:
    raise ValueError("cycles must be in 3..1000")
sys.path.insert(0, str(project / "src"))
from sfx_model_kit.desktop_service import DesktopService
setup_start = time.perf_counter()
service = DesktopService(root, project / "models")
print(json.dumps({"kind":"setup", "fixture":manifest["fixtureId"], "counts":counts,
    "serviceSetupMs":(time.perf_counter()-setup_start)*1000,
    "python":sys.version, "sourceSha256":hashlib.sha256((project/"src/sfx_model_kit/desktop_service.py").read_bytes()).hexdigest()}))
def quality(case, ids):
    judgments = case.get("judgments")
    if not judgments or any(str(file_id) not in judgments for file_id in ids[:20]):
        return None
    grades = [float(judgments[str(file_id)]) for file_id in ids[:20]]
    ideal = sorted((float(value) for value in judgments.values()), reverse=True)[:20]
    def dcg(values):
        return sum((2**grade-1)/math.log2(rank+2) for rank, grade in enumerate(values))
    denominator = dcg(ideal)
    return {"ndcg20":dcg(grades)/denominator if denominator else None,
        "precision10":sum(grade>=2 for grade in grades[:10])/10,
        "success5":any(grade>=2 for grade in grades[:5]),
        "referenceTop20Exact":ids[:20]==case["referenceTop20"][:20] if "referenceTop20" in case else None}
try:
    for cycle in range(cycles):
        for case in cases:
            started = time.perf_counter()
            result = service.search(**case["params"], limit=200)
            wall_ms = (time.perf_counter()-started)*1000
            snapshot = service.search_sessions.get(result["sessionId"])
            ids = [int(value) for value in snapshot.rows["id"]]
            page_start = time.perf_counter()
            page = service.search(session_id=result["sessionId"], offset=200, limit=200)
            page_ms = (time.perf_counter()-page_start)*1000
            assert page["total"] == result["total"] == len(ids)
            assert [row["id"] for row in page["results"]] == ids[200:400]
            print(json.dumps({"kind":"sample", "cycle":cycle, "case":case["id"],
                "wallMs":wall_ms, "workerMs":result["elapsedMs"], "pageMs":page_ms,
                "total":result["total"], "warning":result["warning"],
                "translatedQuery":result.get("translatedQuery"),
                "orderedSnapshotSha256":hashlib.sha256(snapshot.rows.tobytes()).hexdigest(),
                "top20":ids[:20], "quality":quality(case,ids)}, ensure_ascii=True))
finally:
    service.close()
'@ | & '.\.venv\Scripts\python.exe' -B -
```

该driver覆盖Python search/page，**不覆盖Rust等待、worker启动、GUI帧率或预览**；同一进程内不并发调用 DesktopService。不得把它的wallMs标成桌面端到端。正式F1规模分布比较应分别准备相同向量不同generation分组，正式F2需人工标注与原版oracle。随机sort不宜用跨新查询字节哈希要求一致，应验证同token稳定。

A08/A09的新负载测试应在后续获准的 **headless Rust测试宿主** 中调用实际 WorkerHost；使用自有合成慢preview fixture并发提交 search/jobs/health，保留请求ID/入队/获锁/完成时间。现有单串行stdin不能凭两个连续envelope制造Rust锁竞争。当前测试入口尚不存在，明确列为实施前置，而不是提供一个虚构可运行命令。

## 8. 有界实施建议与验收顺序（不实施）

1. **冻结行为基准**：主任务先决定AI默认走原版surface还是保留完整快照作为显式高级模式；确认原版rank slider缺口、endpoint-routes映射、total_count语义。以I3参数/节点模型为事实基础，不复制资源，不先改UI。
2. **只加可测性和隔离fixture**：补queue/verify/translation/map/dot/fusion/history计时；输出原始样本与模型/代数身份。没有这一步，不把任何优化写成“已解决流畅度”。
3. **A门等价优化**：候选IDs查询、批量hydrate、可靠历史事务整理、小型文本embedding cache；再做带membership revision的映射cache及generation合并/退休。每项单独比全成员/排序/分数，old-token/new-query行为不能退化。
4. **拆调度，不盲目并发推理**：先合并polls/取消过期preview/排队请求，明确所有请求的deadline从提交而非获锁后计算；确有证据再拆搜索与预览通道，保留单writer/ownership/响应关联/失败不重放。
5. **B门质量对齐**：以安装版oracle和设计师qrels决定query normalization/父文本、FTS语法、候选/门控、score-aware与个性化；每次只改变一个因素。禁止从环境变量名猜常数，禁止以热门词扩写掩盖CLAP失败。
6. **回归与回滚**：A门保留旧实现开关/旧有效代直到验收完成；B门版本化search contract与保存搜索参数，不悄悄改变历史/全父范围。任何质量/延迟失败回退到已验证版本，不覆盖原索引/原素材。

“与SoundSeeker相同”必须写明层次：模型文件相同、token/embedding近似相同、排名/计数/筛选相同、真实声音设计相关性不劣、端到端流畅度达标，是五道不同验收门。当前证据尚不能同时通过这五道门。

## 9. 官网与旧记忆的使用限制

当前[官网首页](https://soundseeker.cn/)含v3.0展示及相似度门槛/不凑固定数量的描述；[官方FAQ](https://soundseeker.cn/guide/07-troubleshooting-support-faq/)描述整文件相似、外部音频限制和未来片段功能。这里只用于提醒产品已演进，**实际1.1.5前端参数、个性化预设、入口尺寸差异以上述安装版资源为准**。本次不据官网认定滑杆、后端算法、速度或片段索引已经在安装版生效。

历史团队/个人记忆只用于定位既有报告与排除“自带模型=向量已完成”的误解。09-07的95 tests、4298 ms及原索引未完成状态均未当成本次事实；当前复核结论依据上列源码、文件身份和逐项历史报告。

## 10. 本轮交付核查

- 仅写本文档；未运行测试、模型、worker、GUI、原程序或实库基准；未修改原D盘文件、生产代码或测试。
- 已核对有效根页替换后的manifest/六份资源哈希，以及EXE的1.1.5文件版本与SHA256；没有使用错误hub stub。
- 当前source参考指纹：desktop_service.py `8b41aec28d734f38490524db81342d03252a6ae653e257f5eacb3919484a98c5`；desktop_indexer.py `3fa8eb4a5abcb74db2b49fa38b11bff9b94f7caa329cb76ab97c7751d3712169`；runtime.py `0878173ba9966bf105b65a61d928306acd0c4337055e0cba78a2afe4c27168ad`；translation.py `22d7ed8238652f597a5e7a6a5f358ab96805e78cda8889c4ef220c718c132aea`；worker.rs `92d31d7b58ad1644822a70e72d83ccfdf54c23bc0dbfbe3260355345608b293f`。后续代码变化需重新绑定证据，不能把本报告永久套用。
- 验收命令与采样器仅为后续授权提供可执行入口；需要新fixture/标注/oracle/headless RPC宿主的项目明确写为缺口，绝不填假成绩。

## 11. R2A 路由参数补充（2026-09-08，有界源码复核）

本节补完第2节“桥接边界”的未决项，并优先于将调用方 body 当作实际 invoke 参数的解释。只读提取资源及已有调用点；未执行资源代码、RPC、GUI、模型、测试或二进制扫描，只追加本文。旧实现指纹和历史成绩仍是当时快照，不代表正在推进的 R2。

### 11.1 证据身份与分派条件

- 资源目录为 `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08`；以下三份文件的 SHA256、字节数均逐一匹配该目录 manifest。manifest 记录原 EXE SHA256 `4e3a37edb82b64bedf3bdc657f999944c232ee9bfbbba2b2d0f4fe435c4f7839`、`sourceUnchanged:true`；本次没有重新读取/哈希 EXE。
- E（路由）：`E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\endpoint-routes.js:1`，18988 bytes，SHA256 `cce231228dada55230dce55a594a541303e63bcb58ec3bca3af62dd883e6b6f5`。
- C（模式选择）：`E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\tauri-config.js:1`，20061 bytes，SHA256 `c9b4599892cdb640911c4d64ecf9f9bb89d1506b7d9417800376bf4de6ff56c3`。
- T（表格）：`E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\table.js:1`，71141 bytes，SHA256 `4db8da31c43a4b49abf743081301b6c4a92839c4b341704354e611872327eb02`。
- 文件均为压缩单行 JS；下文 col 为原文一基 UTF-16 字符列，配合唯一函数/处理器名定位，不是 EXE 字节 offset。资源仅作行为证据，禁止随个人应用发布或整段复制。
- C `init`（col1092）：Tauri 环境、没有已保存 server URL、sidecar 且可取得 invoke 时查询 `get_local_sku`；返回 `personal/free` 才在此分支设置 `isInprocessMode` 与 `__SOUNDSEEKER_INPROCESS__`。其余分支进入服务器配置逻辑；不能仅凭“桌面版”断定运行分支。
- `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\state-core.js:1:7195` 的 `api`：sidecar 分支调用 `routeEndpoint(method, endpoint)`，把原 body 交给 personal handler；未声明、不可用、处理器返回 null/抛错均不转 HTTP。非 sidecar 分支才把 body JSON 发往 `S.baseUrl + endpoint`。E `routeEndpoint`（col18221）去除查询串和末尾斜线后匹配路由/声明的方法。
- 同文件 `_personalInprocess`（col6570）检查当前/父/top 窗口标志并取得 invoke；标志未就绪时最多等待8000ms、每100ms检查一次。这是桥接标志等待，不是 CLAP 加载耗时或搜索超时承诺。

### 11.2 普通搜索与精搜：body → invoke

| 项目 | 普通搜索 | 二次精搜 |
|---|---|---|
| 路由与处理器 | `POST /api/search` → E `_h.search`（col658） | `POST /api/search/refine` → E `_h.refine`（col1167） |
| 实际命令名 | `search_inprocess` | 同为 `search_inprocess`，没有另调 refine 命令 |
| query | 原样 `body.query` | parent_query 为真值时拼接 `parent_query + 空格 + query`，否则仅 query；不在处理器中 trim |
| mode | 原样 `body.mode`，处理器无默认值 | 原样 `body.mode`，处理器无默认值 |
| filters | 原样 `body.filters`，先检查类型白名单 | 同左；处理器未把 file_ids 转换成过滤条件 |
| personalizationMode | `body.personalization_mode || null` | invoke 对象完全没有该字段 |
| 其他参数 | invoke 对象不含 `top_k`、`auto_threshold` | 不含 `file_ids`、`top_k`、`auto_threshold`、`parent_query` 独立字段、`personalization_mode` |

- 调用方交叉核对：`E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\reference-soundseeker-2026-09-08\js\search.js:1:12771` 的 doSearch 确实生成 `top_k:2000`、`auto_threshold:true`、`mode:text/precise`、当前 personalization_mode 或 neutral。前两项在 personal handler 被丢弃，后两项才按上表转发。
- 同文件 `_drillIntoCurrentNode`（col20273）生成 query、父节点 file_ids、top_k、auto_threshold、祖先文本 parent_query、personalization_mode，以及非空 filters，**没有 mode 字段**。因此其处理器传给 invoke 的 JS 对象中 mode 值为 undefined；不把它解释成 precise/text/任何已知 Rust 默认值，实际序列化及原生缺参行为未验证。
- 精搜的父集合 IDs 未进入此 invoke 参数对象，返回 results 在该调用点直接存入子节点，没有再与父 IDs 求交。本证据只能否定“body 的父成员限制已被原样下传”；不能证明原生端另有会话限制，也不能据此宣布它与本项目严格 within_session 契约等价。未知原生实现继续标未知，不建议复制该参数遗漏。
- E 类型白名单（col1）精确为 `keyword_include, keyword_exclude, cls_catshort, cls_mood, cls_temporal, cls_recording, duration, sample_rate, channels, format`。两处理器遇到任一未知 type 直接返回 null；不是忽略单个过滤器，也不是退回 HTTP。这里只验证 type 集合，不推定原生 value/op 的验证与含义。
- E `_freeSkuClapGate`（col287）用于 refine/similar/audio：SKU 缺失按 free、free 或 device_yielded===true 时返回402描述（returnError=false 则 null）。普通 `_h.search` 未调用这个 gate；不据此推断原生授权行为或绕过方式。

### 11.3 相邻已验证请求、默认值与计数

| endpoint → invoke | 路由层精确字段/默认行为 |
|---|---|
| `POST /api/search/similar` → `search_similar`（E col5274） | 要求 body.file_id 为真值；`fileId=body.file_id`，`topK=body.top_k || 20`，`excludeSelf=(body.exclude_self !== false)`；source_name 只用于历史显示 |
| `POST /api/search/audio` → `search_audio`（E col5859） | 要求 audio_bytes 为数组；`audioBytes=audio_bytes`，`fileName=file_name || "unknown.wav"`，`maxResults=max_results || 20`，`minScore=(min_score != null ? min_score : null)`；min_score=0 被保留，而 top_k/max_results=0 会走20 |
| `/api/browse` → `browse`（E col1767） | 数值 page/per_page/random_seed 缺失→null，否则 Number，目标键 page/perPage/randomSeed；字符串 sort/order/category/subcategory/search_name/path_filter/library/vendor 用真值或null，目标键 sort/order/category/subcategory/searchName/pathFilter/libraryName/vendor |
| browse 的特殊过滤字段 | ixml_vendor/ixml_library 缺失→null、存在但空→空串，目标键 ixmlVendor/ixmlLibrary；unclassified 只看查询键是否存在，存在→ixmlUnclassified=true，否则null，不解析其字符串真假 |
| `/api/ready` → `search_engine_status`（E col6715） | status 缺失或调用失败映射 loading/未就绪；只有 status===ready 才 sfx_ready=true。此状态不能代替冷/暖模型和端到端基准 |

- 以上20等值是**该 JS 路由补入的值**，不是后端缺参默认值。browse 没有在此补 page/perPage 的数值默认值；普通 search_inprocess 没有在此补 topK/阈值。外部音频表格仅描述该 endpoint handler，不能覆盖 search.js 中另一条直接 invoke 入口。
- 普通搜索/精搜成功后，不等待 `add_history` 完成：字段为 query、resultCount、resultFileIds、resultType="text"。resultCount 使用返回 results.length；resultFileIds 是前50条的 file_id 或 id，经真值过滤后 JSON 字符串，无有效 ID 则 null。similar/audio 历史最多取前200条，resultType 分别 similar_internal/similar_external；内部相似另带 sourceFileId。50/200是历史快照截断，不是搜索返回上限。
- 两个文本处理器原样返回原生响应，不构造 total_count、不重排结果；调用方保存 total_count 并使用 results。原生候选上限、total_count 是否阈值前/后、RRF常数/权重、自动阈值、个性化算法、缺省 mode 仍未由本次资源证实。
- T 在 col10891 声明 VS_ROW_HEIGHT=28、VS_OVERSCAN=15、VS_THRESHOLD=200；renderTable 的 `s.length > VS_THRESHOLD` 分支建立虚拟滚动（条件在col31009）。这里只确认源码常量与超过200条的分支，未测实际行高、可见DOM数、帧率或后端分页；200不是检索 top_k。

### 11.4 R2A 交接

查询基线必须区分三层：调用方 body、personal invoke 参数、尚未知的原生有效配置。普通/精搜的2000和auto_threshold=true目前只能登记在第一层；父文本拼接、普通 personalizationMode 和音频路由默认值可登记在第二层。下一步由父任务以独立 fixtures 固化这些可见契约与本项目明确的严格范围语义，不拿参数名或历史耗时冒充原版后端质量/延迟保证。本补充到此停止，不扩展 UI、模型基线或二进制调查。

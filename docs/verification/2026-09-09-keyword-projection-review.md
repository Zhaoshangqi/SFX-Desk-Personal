# Keyword projection cache：独立静态代码审查

日期：2026-09-09（Asia/Shanghai）。最新结论：**未发现有具体证据的 P1；累计发现 5 个 P2，其中 KP-01、KP-03 已按新源码 hash 完成静态修复复核并关闭；KP-02、KB-01、KB-02 尚未在本报告关闭。** KP-02 父任务正在修复。第 10 节记录本次闭环依据；这不是整体功能、性能或发布验收通过证明。

## 1. 授权、方法和证据边界

- 先读授权 plan `E:\zhaoshangqi\AI\soundseeker-model-kit\docs\superpowers\plans\2026-09-09-keyword-projection-cache.md:1`，再读 design-audit `E:\zhaoshangqi\AI\soundseeker-model-kit\docs\verification\2026-09-09-keyword-cache-design-audit.md:1`，按其中的固定快照、精确投影、独立 token、原子迁移及生命周期要求审查。
- 项目按用户声明为非 Git 目录处理；**未执行任何 Git 命令**。仅静态读取代码、文档、虚拟环境版本配置和计算文件 SHA-256；唯一项目写入为本报告。没有修改实现、测试、benchmark、plan 或其他报告。
- **未运行项目模块、SQLite 查询/迁移、测试、probe、benchmark、build、安装或打包；未启动/控制桌面、browser、GUI、DAW、OLE、clipboard 或原软件；未访问 D 盘原软件、索引或源/参考音频。** 按会话指引只读查询过团队记忆索引；为核实字典容量公式，用网页检索工具读取 CPython 官方版本源码，未控制浏览器。
- 用户提供的 cache 32 tests、schema Python 107 / Rust 41 pass 仅记为**外部报告，未在本审查复跑或绑定执行日志**。父任务 integration suite 正在进行，本审查不等待、不读取其运行状态，也不把未结束的测试计为通过。
- 后续用户补充：cache/identity/service **92 passed**；实际 synthetic 100-path `_scan_batch`、16-record `_commit_vectors`、same-ID reimport、personal_restore 及 benchmark 小 fixture 相关 **4 passed**；schema Python **107** / Rust **41** 日志由父任务确认。这里继续按**父任务提供的验证现状**记录，不宣称本审查独立核验运行日志。父 focused suite 仍在进行，不等待其结果；新增授权仅扩展静态读取 benchmark/guard/proof 依赖，写入仍限本报告。
- 下述反例均为**源码路径推导 / 建议后续验证场景，未执行复现**。源码绑定见第 7 节；不是原软件/索引/模型/音频 hash，也不是安装包 manifest。

## 2. 需要修复的发现

本节保留初审问题和原版行号，其源码版本为第 7 节的初审 hash。**KP-01 / KP-03 的当前状态已更新为关闭，新版位置和证据见第 10 节**；不要把原版问题描述理解为它们在新版本仍然存在。

### KP-01 — [P2] 字典扩容预留不是安全上界，可能突破 max_bytes

**位置：** `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\keyword_projection_cache.py:216`，关键 admission 判断在 217–224 行；`retained_bytes` 在 105–107 行。

**证据与触发条件：** 新 ID 的容器预留仅为 `2 * sys.getsizeof(self._entries) + 256`；判断通过后直接插入，没有校验扩容后的实际容器大小。整数键字典跨越索引槽宽度边界时，容量字节增长会超过这个估计。项目 `.venv/pyvenv.cfg` 声明 Python 3.11.9；按普通 64 位 CPython 3.11.9 布局静态推导，连续保留 21,845 个 ID 时 dict 大小为 589,912 字节，第 21,846 个新 ID 将其扩至 1,310,800 字节，而这里仅预留 1,180,080 字节。原因是槽数从 32,768 到 65,536 时，索引宽度同时由 2 字节变为 4 字节。[CPython 3.11.9 dict 分配与 sizeof 实现](https://raw.githubusercontent.com/python/cpython/v3.11.9/Objects/dictobject.c)，[键表布局](https://raw.githubusercontent.com/python/cpython/v3.11.9/Include/internal/pycore_dict.h)。数字是基于该布局的推导，不是本机测量。

令本次加入后的累计 entry charge 为 P，配置 `max_bytes = P + 1,180,080`，且文本较短、`max_rows >= 21,846`，此前条目可以正常到达这个边界。本次判断仍通过，但返回后的 `retained_bytes = P + 1,310,800`，超预算 **130,720 字节**。这在允许的容量配置范围内，并不是单条巨大 JSON 导致的“不承诺总 RSS”问题；违反的是明确承诺的**保留缓存字节上限**。之后的 admission 拒绝不会自动消除这次超额。

**必要修复：** 对支持运行时的容器扩容采用可证明的保守上界，或在发布前确定实际需保留的容器容量；保持原有稳定子集和 CAS，不以持续 LRU 淘汰、每批复制整张字典或截断文本规避。仅删除刚加入的元素也不能作为字典存储已缩回的保证。

**后续补测（本审查未执行）：** 覆盖 21,845→21,846 整数键扩容边界及其预算上下沿、跨 500 行批次的同一完整父范围两次扫描，逐批断言 `retained_bytes <= max_bytes` 和完整结果相等。现有 `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_keyword_projection_cache.py:290` 最大构造到 ID 419，不能覆盖该边界。

### KP-02 — [P2] Python 启动校验遗漏 v1 基础对象，损坏 v6 会被写升级

**位置：** `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_store.py:104`，基础校验在 104–114 行；canonical DDL 循环在 115–128 行，但输入 migrations 只含版本 2–7（46–50 行）。

**证据与触发条件：** Python 仅检查列举的 v1 表是否存在，以及 `audio_files` 的列名/类型/主键序列；不验证 v1 的三个 `audio_files_after_*` FTS 维护触发器，也没有 Rust 对初始 DDL / FTS backing tables 的同等校验。一个历史仍完整为 1–6、只缺少 `audio_files_after_insert` 的目录会通过 Python 两次启动校验，随后创建 v7 对象、backfill 并提交历史 7；最终校验也看不到这个缺口。

该触发器的原始职责见 `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\db\migrations\0001_initial.sql:43`。对于后续由原生扫描等路径插入、没有 `audio_details` 的文件，缺少它意味着根关键词查询所用的 `audio_files_fts` 无法正常收到新条目；当前根查询确实对缺 details 的文件走该 FTS 分支，见 `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py:333`。同一损坏目录的 Rust `open_database` 则在写迁移前拒绝，因为 `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\db\mod.rs:148` 从 INITIAL_MIGRATION 起检查所有 canonical 对象，168–174 行拒绝缺少的已应用对象。

**影响和分级：** 这是已损坏/未知基础 schema 的拒绝边界缺口，不是声称正常 canonical v6 升级会丢数据。Python 会把本应拒绝的目录标成已升级，并继续容忍根搜索损坏；Python/native 的启动接受集合不一致。正常 canonical schema 对比通过的测试不能证明两者拒绝集合一致。

**必要修复：** 为 Python 启动验证补齐随 worker 可用的 canonical v1 基础对象规范和必要 FTS backing 校验，与 Rust 对齐；在只读预检及 IMMEDIATE 事务内复检都使用它。不要依赖 worker 包中不存在的仓库 Rust 路径，也不要通过静默补造触发器“修好”未知目录；不需要增加全目录内容扫描。

**后续补测（未执行）：** 在真实 v6、v7 fixture 中分别缺失/替换 v1 FTS 触发器、修改 v1 表约束、损坏 FTS backing table，断言 Python/native 均拒绝，DB/WAL 字节及旧版本记录不被改动。现有 `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_keyword_projection_schema.py:260` 覆盖坏 history、v5/v6 revision 及 shared-schema 对象，但没有这个 v1 触发器场景。

### KP-03 — [P2] close 只是可逆 clear，晚到 scope 可使缓存重新保留数据

**位置：** `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py:713`（725 行调用 `clear()`）；`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\keyword_projection_cache.py:120`、126–151 行。

**静态并发时序：**

1. 请求 A 已进入 `scope`，在 133 行计算 schema proof 后、135 行取得 cache lock 前暂停；此时尚未捕获供 admission 使用的 epoch。
2. 另一线程执行 `DesktopService.close()`；`clear()` 清空数据、递增 epoch、把 proof 设为 None，然后 close 返回。
3. A 继续取得锁。没有 `_closed`/retired 状态可检查，`proof != self._proof` 分支重新建立 proof；A 得到的是 **close 之后的新 epoch**。
4. A 构建并在 211 行通过 epoch 检查，223 行重新保留条目。顺序地在 close 后开启新 scope 也能重新填充。

当前 epoch/CAS 正确阻止的是“已捕获旧 epoch 的 builder 在 clear 后发布”，不能替代永久退役。另一个清理失败路径是 `studio.close()` 在 721 行抛错时，725 行根本不会执行；仓库已有其他清理失败的测试模式，见 `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_search_history_integration.py:115`。

**分级边界：** 正常 packaged worker EOF 路径先 `scheduler.finish()` join 请求 lane，再 `service.close()`，见 `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_worker.py:107` 及 `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\request_scheduler.py:313`，因此不能据此声称正常 EOF 已发生错误。问题是 service/cache 自身没有落实 plan 的“close 时退役”保证，尤其是直接 service 并发调用和异常清理；也不能把现有 close 当成安全热替换数据库的证明。

**必要修复：** 区分可重用 `clear()` 与不可逆 cache `close/retire`；在同一锁下设置永久 retired 标记、递增 epoch、释放条目，并在 scope 接纳与 admission 处检查。即使其他 cleanup 失败也必须执行这一步。已持有的旧快照请求可按既定策略取消或返回正确的 detached 文本，但不得重新保留。新服务必须使用新缓存实例。

**后续补测（未执行）：** 在 proof 返回后/epoch 捕获前插入确定性 barrier；close 返回后放行 A，断言 retained rows/bytes 持续为零；同时覆盖已有 scope 的 build 中 close、close 后新 scope、cleanup 抛错和新服务正常工作。现有 `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_keyword_refinement_service.py:284` 只验证无竞争 close 后立即为空；cache 的 build 中 clear 测试在 epoch 捕获之后，不能覆盖上述窗口。

## 3. 重点正确性路径：本次未发现新增阻断项

以下仅表示源码结构和控制流吻合，不是执行验收。

| 审查点 | 静态结论与源码证据 |
|---|---|
| pinned snapshot | S2 的 `_refine_keywords` 在 S8 的 `catalog_read` 中工作；S8 先 BEGIN，再实际读取 schema 固定快照，连接为 `mode=ro` + `query_only=ON`。identity、eligible ID/token、miss 重读正文都使用该连接，没有取另一个连接的最新 token 给旧文本改标签。 |
| missing / invalid token | S2:190 使用 LEFT JOIN；无信任时选 NULL revision；S1:168 拒绝非 bytes/非 16 字节 token 命中，仍将 ID 放进 missing；180 行用 LEFT JOIN details 读取原始投影输入。缺 token 不会成为 INNER JOIN 丢行条件；missing details 仍保留 live filename。 |
| untrusted schema | S1:41 检查 main 的 canonical v7 表/六触发器、完整 1–7 history、源列形状、TEMP shadow 和 schema cookie；失败后不调用 initialize、不写修复，走 uncached 读取。源字段本身损坏时允许按原语义失败，不假造空文本。KP-02 单独指出启动端 v1 校验缺口。 |
| 精确原语义 | S1:194 用原 `json.loads`，195 行调用未改动的 `keyword_text`；S7 的 imported key-presence / native fallback、原字段顺序/空格、camel splitting、substring、phrase、prefix 逻辑仍在原函数中。没有缓存 lowercase/token set、query 结果或 eligibility，也没有扩大 FTS 字段。 |
| blank / no-positive | S2:184 不创建 projection scope；203 行保持 no-positive 空结果且计 eligibleCount，212 行 blank 直接继承；不会因为 cache 而读取/解析无须消费的坏 JSON。 |
| 分批及继承 | S2:186 先验证完整父成员签名；194 行每批最多 500 个父 ID；207 行按父位置恢复顺序；225–226 行切片复制原 rows/signatures，未重算/舍入父 score。scopeTotal、eligibleCount、matchedCount 和 scoreOrigin 保留。 |
| 排序与实时过滤 | S2:178 只在显式 name/duration 排序时读对应列；过滤 SQL 的 details/personal joins 仍在。cache 仅保留 text，不缓存 favorite/tag/playlist、available、duration/channels/UCS 过滤结果。 |
| CAS / clear / rollback | S1:173 在 build 前捕获 previous entry；211–215 行检查 epoch 和对象身份。已开始构建的旧请求不能覆盖中间已发布的新 entry；旧快照可返回自己的 detached 文本。事务内 random token 的提交/回滚与正文相连，未把 token 当递增数字。KP-03 是 epoch 捕获前的 close 窗口，不否定这一已有 fence。 |
| cancellation / errors | S1 在 SQL/逐行 projection/整批 admission 前后 checkpoint；整批 projection 完成前不发布 pending。已有成功批次可保留，坏 JSON/取消不会缓存成空值。S2 在 prepare 后离开读取事务，再经过 request commit 才 publish child；保持原有发布边界。SQL 和 JSON 工作不在 cache lock 中。 |
| 容量及 scan thrash | S1 保留单个 ID 的一个 immutable entry；容量不足 bypass，而非截断结果/文本。已满时不逐行 LRU 淘汰；同父范围仍与稳定保留子集相交，避免纯扫描自我淘汰；完全不相交的新父范围可在 scope 起点 reset。部分重叠但命中很少的范围不会自动重新平衡，是该稳定子集策略的局限，不是结果错误。字节预算缺陷见 KP-01。 |

**不扩大两条既有快照承诺：** S2 的 `_filters` 仍在 pin 前另行解析 pathPrefix/library root；匹配完成后 `_search_page` 仍开启新的快照取当前显示详情。因此本次只认可“匹配/成员选择中的 metadata/token/filter SQL 同快照”，不是“整个显示页面所有字段都来自同一历史时刻”。本增量无需为性能改变这两条既定语义。

## 4. 实际 writer 与 token 覆盖

已在项目 Python / Rust 生产源码内查找 `audio_files`、`audio_details` 的 INSERT/UPDATE/DELETE 和 `put_details` 调用，并追踪以下入口；未执行任何 writer。

| writer / 变化 | 与 shared v7 对照 |
|---|---|
| S5:265 同 ID 导入/重导入，按 path upsert live filename/size；274 行 `put_details` | S4:211 的广义 file UPDATE 覆盖 filename；S4:228 覆盖 details 的五个投影值和 file_id。size/mtime 由原 identity 机制处理，未把描述更新扩大成 identity recapture。 |
| S9:79 `_scan_batch`，162 行每 100 paths flush | 新文件触发 file INSERT；既有文件只改 size/mtime/available 时不误转 keyword token；101 行 put_details 若只改 duration/sample rate/channels，不改变文本 token，过滤和排序仍实时读。 |
| S9:108 `_commit_vectors`，200 行每 16 records flush | 138–142 行修改 category/subcategory 和 metadata_json，由同一事务里的 details trigger 覆盖；vector/job/component 写入不是 keyword 全局失效开关。 |
| S10:115 原生 scan upsert | live filename 改动转该 ID token；available-only 更新不转，下一次仍重新执行 available filter。 |
| S4:204–235 六触发器 | INSERT upsert fresh random token；DELETE 移除/轮换；broad UPDATE 不使用 UPDATE OF，因此可观察 id/file_id 的 rowid 别名更新。details 移动同时转 old/new 两个仍存在文件的 token；IS NOT 保留 null/no-op 区分。 |
| REPLACE、FK cascade、rollback | file INSERT 的 upsert 不复用旧 token；token FK 为 ON DELETE/UPDATE CASCADE；details DELETE 只为仍存在的文件生成 token，不复活被删除文件。基础 details 等外键不支持的 ID 重绑仍应报错，而非为了缓存强行改变原关系约束。支持 writer 使用 FK=ON；未承诺 FK 禁用后手工改派生 token 表的正确性。 |
| S11 的 personal restore / S2 annotate 等 | 备份 allowlist 不含 audio_details、keyword token 或缓存内容；restore 改 personal tables，因此保留 text 是正确的。下一次 refinement 必须重新读取 eligibility，这一点 S2 保持。 |

未发现正常 canonical schema + 已支持 writer 设置下遗漏的实际投影输入变化。metadata_json 整值更新的保守失效有额外 writer/reader 成本，但不应擅自改成 trigger 内解析 JSON 或只比较部分字段。

## 5. 迁移、兼容和旧状态恢复

- **Python 原子性：** S5:51 先用只读连接检查；需要升级时，58 行 BEGIN IMMEDIATE 后再次校验；用 `sqlite3.complete_statement` 逐条 execute，不在该事务内使用会提前提交的 executescript。migration7 DDL、backfill、history、coverage/final validation 都在 writable connection 的事务上下文里；异常走 rollback。只读 reader 保持到 writer 退出，head7 在只读校验后直接返回，不执行 backfill。
- **Rust 原子性：** S6:18 先预检，23 行 IMMEDIATE 事务内复检后仅执行尚未应用的 block；coverage 检查及 final validation 在 commit 前。head7 不执行 backfill；`open_existing_database` 不迁移、不扫描全量 keyword token。拒绝打开期间先设置 NO_CKPT_ON_CLOSE，成功后才恢复 checkpoint；不是在失败前启用 WAL 或写版本记录。
- **shared schema：** S4 的 v7 是追加 block；检查到的 v5 count 和 v6 identity 定义仍保留独立意义。backfill 的 SQL 本身位于 v7 block，但两个生产初始化路径均按版本跳过已应用 block，不能把全文件重复 executescript 当作新的初始化约定。
- **版本拒绝：** S5/S6 检查有序连续 history、非空 timestamp，并多读一个超出 head 的记录；future8、缺中间版本、空 timestamp 被拒绝。正常 v1–6 的显式升级与 Rust fresh bootstrap 路径可从源码追踪。Python 不是从不存在的空 DB bootstrap，而是延续原生初始化后的 schema 扩展职责。KP-02 指出 history 正确但 v1 对象损坏仍漏拒绝，不能把本段泛化成“所有坏 schema 均拒绝”。
- **identity 6/7：** S3:38 使用 LIMIT 8，仅接受长度 6 或 7 且从 1 连续的 history；仍校验原 v6 canonical identity DDL、列约束、16 字节 singleton 和 schema cookie。canonical probe 只截取 v6 block，没有顺带执行 v7/未来迁移；metadata-only 不改 identity token。S2 的 genuine v6 query fallback 不调用 migrator；现有 service fallback 测试源码实际删除全部 v7 对象后验证这一点。
- **旧缓存/备份恢复：** text cache 不持久化，constructor 建新 owner；正确的关闭、完整还原自有 DB、重建服务流程不会继承旧内存缓存。旧 revision 随一致的旧 metadata 一起恢复是合法状态，不应按 token 数值大小拒绝。仅还原 token 表、把旧缓存配到新 metadata、或跨 WAL 的 live 文件替换不在支持范围。旧 schema6 可执行程序不能据此打开 schema7 数据；回滚发布仍须保留原包和升级前一致自有数据副本。
- **仍开放的生命周期限制：** S2 close 只设置 indexer stop，不 join 索引线程；正常 query lane drain 也不等于所有后台 writer 已关闭。此项是 design-audit 已明确保留的完整恢复/热替换边界，不在本报告另行要求扩展 backup 产品功能。KP-03 的 cache retire 修复也不会自动实现热替换。

## 6. 父任务后续验证清单（不等待、不执行）

1. 优先补 KP-01、KP-02、KP-03 的最小确定性用例，并在修复后重新绑定生产源码 hash；不得以改变 keyword projection/matcher/parent membership 语义使测试通过。
2. 确认父 integration 覆盖：完整 >500 父范围、全部 rows/score/signature/provenance 字节；100-path/16-record 实际 writer 的 sparse miss ID；missing details/token、reimport、filename-only、rollback/savepoint，以及轻读与重读间 WAL commit。
3. 确认新服务打开一致旧 backup 后能正确重建投影，personal restore 只改变实时过滤；真 v6 fallback 与 v6/v7 identity warm reuse 分别有证据。不要用只删除 history7、仍保留 v7 对象的 fixture 作为所有 genuine v6 兼容性的唯一依据。
4. 性能另行在隔离、获授权的自有 clone 上验：cold/warm/sparse/over-capacity、实际 SQL/JSON/projection 次数、writer/WAL 成本和至少 20 warm samples 的 p95。保留 bytes 计费不等于总 RSS；当前 `peakProjectedBuildBytes` 仅为投影相关累加估算，不含整批 raw JSON/解析树/所有并发 detached 引用；单个大 JSON 和正则调用仍不可中途抢占。本报告没有性能测量、改善百分比或 GUI/听感结论。
5. 本次不关闭 all57、R2–R9、App+Worker 包、旧包/升级前快照、GUI/DAW/manual/full-quality 等门禁；父 integration 的通过也不能替代性能和打包边界验证。

## 7. 源码绑定（SHA-256，原始文件字节）

六个主审文件在首次完整读取和 2026-09-09 09:39:18 +08:00 复核时 hash 一致；其他支撑文件在该复核点取 hash。下列是本报告对应的版本，若父任务随后修改，须重新审查相应结论，不覆盖其修改。

| ID | 源码锚点 | SHA-256 |
|---|---|---|
| S1 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\keyword_projection_cache.py:1` | `b2149f0d5d60a2e4866ebc654608b25aff044c7319df5581ca1708113f1a6794` |
| S2 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py:175` | `2fc60faf84ebe99078892e4954463fd91a40af54d99c03ac6c93ef0a7bdf04ee` |
| S3 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\search_identity.py:31` | `95d711980a21dcd46fbd868d48d65c4dfe3622ddafbff886864c2a25ce67fc6b` |
| S4 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_schema.sql:200` | `1c34db31b25b6f16563f05933624cacf8144b6789ade1d7e7a4fdbf9680d9432` |
| S5 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_store.py:42` | `9c568ac1bb641cc5205333ef75759c094f5c45fabfe2d166c57c7d16d6721ddb` |
| S6 | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\db\mod.rs:9` | `6dd976465184e24b8d255d3578a5827921ffb6b9d6c55eea964d32192e6088d0` |
| S7 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\keyword_refinement.py:173` | `38befdc01761da11ae9901a992137d068e8d4fa7b0ee6ab0ee9537955323b8c3` |
| S8 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\search_tree.py:86` | `374451ee4db9163f29b981b240d2e612b08b93f8ff7b5b348c4e265ed88f2a5c` |
| S9 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_indexer.py:79` | `3fa8eb4a5abcb74db2b49fa38b11bff9b94f7caa329cb76ab97c7751d3712169` |
| S10 | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\library\mod.rs:115` | `acdf2493fa00a82964c0a679c1aca7a43975d6b950b3e0d7d4136bd74bad6f83` |
| S11 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\personal_backup.py:417` | `efb0cad33fad5677e148b5af8e45b4ef012949b6b30c400cfb1d6ffddcef2c6a` |
| S12 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_worker.py:107` | `ca3ad5efdcb5927f7b3e27f8246a689949c130d7e1a972e5e18eb4a8e9aae58b` |
| S13 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\request_scheduler.py:313` | `6f85ab20565896437a9c1ed17c1c67753c5adbee2c97839ca1dbe722320090be` |
| S14 | `E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src-tauri\src\db\migrations\0001_initial.sql:43` | `75d2b20eb5d4cca016924e16fd971302c3839f00ad8554488aa7ef0612257778` |
| A1 | `E:\zhaoshangqi\AI\soundseeker-model-kit\docs\superpowers\plans\2026-09-09-keyword-projection-cache.md:1` | `7c3463bd77b7a4d0d9cc878f1ca0a33883e4c0520fc84d5044fa521c8a52855a` |
| A2 | `E:\zhaoshangqi\AI\soundseeker-model-kit\docs\verification\2026-09-09-keyword-cache-design-audit.md:1` | `fa071b28b56787aab73307a1a48deca3b0a2da6ef5e0aebf00d492fa1cb37677` |

S7 的当前 hash 也与 design-audit 记录的纯投影/匹配模块 hash 相同。其余“原语义保持”的判断来自本次控制流/字段审查，不伪称在非 Git 环境取得了完整历史 diff。

## 8. 追加：benchmark guard / timing / full-workload proofs

### KB-01 — [P2] 全量 admission 只与当前 clone 自洽，未锁定 157,518 工作量

**位置：** `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\benchmark_keyword_refinement.py:207`（207–211 行），其 `verify_semantic_parent` 在 38–48 行。

**已有正确部分：** 没有发现新代码用 Top-K 或小 fixture 替换真实 parent。semantic search 的 `limit=50` 只是页大小；admission 读取完整 active + available vector IDs，并检查完整 parent 的 ID 集合、finite semantic scores、all-mode/无阈值、candidate/accepted count。之后每个 refinement 仍传 `within_session=parent.token`；expected oracle 枚举全部 `parent_rows`，不是页面的 50 条。`parent_ids[:16]` 只选 mutation 的行，不限制该次 search 的父范围；`max_rows=1000` / 1 MiB 只限制 cache retention，over-capacity 两次 search 同样使用完整 parent。

**缺口与反例：** `eligible_ids`、`inputs_before.counts.activeVectorFiles` 都从本次复制的同一数据库现算；`verify_semantic_parent` 只要求 expected 非空，没有与获批的 **157,518** 比较。若固定 QA 目录在开始本轮前已被缩量，例如只有 32/1,000/10,000 个 available active-vector 文件，本轮 sourceBefore/sourceAfter、clone before/after、完整 ID 自洽校验仍可全部通过，并据较小 workload 给出 p95 budget 判断。保留 source hash 能让人工事后发现差异，但不是代码中的拒绝门禁。

当 parent 小于缓存上限且短文本能全部放下时，137–140 行的 over-capacity 断言也会通过：第二次 hits=N、projectedRows=0。现有 `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_keyword_projection_writers.py:80` 明确使用 32 行 fixture，89 行断言 hits 等于全部父成员；它可以证明 helper/恢复链路可执行，却**不能证明已经发生 over-capacity**。不应把小 fixture pass 当作全 157,518 压力证据。

**必要修复：** 在真实规模 `run/main` 的测量前，绑定预期 157,518 count，并尽可能绑定已认可的完整 eligible ID digest/输入 receipt；不一致立即拒绝性能验收。保留通用小 fixture helper，但报告必须明确 fixture-only，不能进入 full-workload/p95 acceptance。真实 over-capacity 门禁还应确认 `len(parent) > bounded.max_rows`、有有用保留项且仍有未保留项/第二次实际 miss，并同时报告执行的完整 parent count。

**后续补测（未执行）：** “现有输入已缩量但前后不再变化”的 fixture 应被 full-scale admission 拒绝；32 行 helper 可以单独通过但不得标记 full-scale / over-capacity 证据成立。这是 benchmark 门禁缺失，不是指控这次真实 QA 数据已缩量；本审查没有打开它确认当前 count。

### KB-02 — [P2] 完整 rows proof 没有覆盖独立保存的成员签名

**位置：** `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\benchmark_keyword_refinement.py:65`（65–68 行）；主循环 240–242 行，sparse/restore/over-capacity 调用点 113、124、136 行。

**证据：** `verify_subset_rows` 只接收 NumPy rows，比对 dtype、shape 和 rows bytes。rows 只有 id/score/keyword/semantic；`member_signatures` 是 `SearchSnapshot` 中独立的 bytes 字段，见 `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\search_sessions.py:13`、23 行。`result_evidence` 也只验证 rows、Top50 与相关 hash，见 `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:139`，整个 benchmark 没有比较或输出完整 member signatures 的继承证明。

**漏拦场景：** 保持完整 child rows 和 provenance 不变，仅破坏第 51 条之后某个成员的 32-byte signature，rows proof 和 diagnostics 全部仍通过。当前 `_search_page` 只验证正在 hydration 的 `offset/limit` 片段，因此 `limit=50` 不会帮 benchmark 检出后页签名损坏；随后用户用该 child 再 refine/save/restore 才可能失败。生产当前切片实现静态上正确，本条是**独立审查要求的全签名证据缺失**，不是已复现生产签名错误。

**必要修复：** 从完整父签名按 expected positions 生成期待的 child signatures，并在每次 ordinary warm/cold、sparse、restored、over-capacity 结果中比较全部 signature bytes/长度，记录 hash；同时校验 parent binding 和必要 executed options。保持 proof 在计时区间之外，不以取后续页面代替完整签名比较。另保留 parent 签名的有效性/完整性证据，避免父子共享同一错误而自洽。

**后续补测（未执行）：** rows 不变但 off-page signature 损坏、签名片段交换、长度错误，均须被 proof helper 拒绝；空 child 应仍通过。不能只增加 Top50 校验或把 signature 混同 `fullRowsSha256`。

### Guard 和计时：未发现此次追加引入的其他具体 P1/P2

| 检查项 | 静态核对结果及保留边界 |
|---|---|
| source → clone | B1:160 先通过 B3 的只读 Win32 sharing capture 复制固定自有 QA DB/存在 sidecars，目标是随机新 scratch 下的 data。源只做字节 capture，不对源执行 SQLite migration；只在 clone quick_check。plain_path 拒绝 link/reparse/hardlink。没有指向 D 盘原始软件/索引的新增路径。 |
| clone-only migration7 | B1:188 初始化 clone；71 行 receipt 限 history 6/7→7，保留旧 timestamp 并比较 catalog/count/vector 内容；193–198 行验证每个文件有合法 token、canonical trust 和 identity token 未变。随后以升级后的 inputs 作全轮前后不变基线，避免把有意的新 schema 混成测量漂移。pre-migration 的 history 存入 ownedMigration；整轮无破坏的源仍由 sourceBefore/sourceAfter hash 约束。 |
| SQLite guard | B2:62 统一 guard.connect 并禁止 ATTACH/DETACH；75 行仅放行精确 clone DB / history DB 与私有 `:memory:`，URI 只允许 canonical ro/rw。新 canonical v7 probe 使用内存 DB，不需要放开其它磁盘路径或 load_extension。`:memory:` 放行不是逐条 SQL allowlist，但连接仍装 authorizer，不能借此 ATTACH 任意源库。 |
| 文件/进程/音频边界 | B2 限 Python 写路径在 scratch，拒绝 link、外部 rename、进程/网络/扩展；B1 patch `file_path` / embed_audio，并在真实 semantic parent 后禁用 service.models/translate。整个新增 mutation 只改 clone 的 metadata_json。这是当前代码调用路径和 Python guard 级别证明，**不是 OS/native C-library 沙箱**；setup/postflight 分别位于 guard 安装前/停用后，有明确只读 source/hash 工作，不应宣称全进程所有 native I/O 已拦截。 |
| 正常样本计时 | B1:234–236 只计实际 service.search；cache stats 取值、全结果 proof、输出均在 timer 外，search 内的 pin/trust/过滤/匹配/首屏 hydration 仍计入。每 query 有一次 firstMs，再记录 samples 次（默认 20）；少于 20 的 `withinKeywordBudget` 为 None。它是 Python service 时间，不是 packaged IPC/UI 端到端时间。 |
| cold/warm 解释 | oracle 在计时前读全量 metadata；所有 query 共享同一 service/cache。只有第一条正查询的初次调用是 projection-cache 冷启动，后续 query 的 firstMs 不是新缓存冷启动；OS cache 更不是冷。当前字段叫 firstMs 且 limits 说明共享 cache，没有另行伪造各查询 cold 数据。父汇总不得把这些 firstMs 全称 cold benchmark。 |
| sparse mutation / restore | 只改前 16 个文件，search 仍跑完整父范围；若完整父范围已 retained，要求 heavyRows/projectedRows 仅为 16，并检查 identity token 不变。finally 恢复原 metadata_json；恢复后的 metal rows 与 mutation 前 oracle 比较，末尾 cloneInputsUnchanged 再比较全输入。恢复后 token 重新随机变化是预期，不要求恢复旧 token。sentinel query 的匹配难度不同于 metal，单次 ms 不能当作 metal warm 性能或 sparse p95。 |
| over-capacity / stats | 两个完整 metal scan 使用小缓存，而不是小 parent；要求第二轮 hits 与 retained rows 对应，projected rows 为全 parent 减 retained，检查 rows/bytes cap，finally 还原 service 原缓存。未检查 signatures/固定 full-scale 和必须超容的缺口分别见 KB-02/KB-01；两个样本不够 p95，代码没有给此分支打 p95 pass。 |
| 最终 proof | B1:277 经 B2:249 finalize_checks 合并 source/clone/models/sources 不变；任一检查异常/False 或 finalizationError 会把 collectionComplete 置 False。source_hashes 包含全部 Python 生产模块、shared SQL 和这几个 harness 依赖；model manifest 包含模型目录所有文件，active matrix 有完整 SHA。collectionComplete 表示采集/自检完成，不代表所有 query 在 250 ms 内，更不代表 package/full-quality 验收。 |

**答复完整工作量问题：** 新增 mutation/over-capacity 逻辑没有主动减少父范围；当输入确实为 157,518 时，代码继续匹配并验证全部 157,518 父成员派生的完整 rows，而不是只验证可见 50 条。但在修复 KB-01、KB-02 前，不能单凭该脚本成功退出就宣称“固定全 157,518 workload 且所有成员签名证据完整”。

### 追加源码绑定

2026-09-09 09:46:36 +08:00 复核：S1–S6 六个生产主审文件仍与第 7 节一致；B1、B2、B3、B4 及 benchmark test 与各自首次读取 hash 一致。父 focused suite 结果未等待。

| ID | 文件锚点 | SHA-256 |
|---|---|---|
| B1 | `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\benchmark_keyword_refinement.py:1` | `8c2859299a4ced956eb0999d2de903271724a75982b3a355abcca975cd049caf` |
| B2 | `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\collect_search_quality.py:49` | `aa33ea5693aa08fff4e904c6b1cfda7151ed8599188389fc3006753a82d778cc` |
| B3 | `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\quality_source_snapshot.py:28` | `435d9affea29ffbcd2a6d2399143be03b5076e69294583f0ada4ec7426f49934` |
| B4 | `E:\zhaoshangqi\AI\soundseeker-model-kit\scripts\benchmark_search_scopes.py:223` | `aef3ecc159e544b8e713b2c9131a5c66469271313f02213cd689d8c5d708a701` |
| B5 | `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_keyword_refinement_benchmark.py:33` | `272c62e34e059747d5c633128eb65c83e006d9c15a92fc8f436482387b675744` |
| B6 | `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\search_sessions.py:13` | `ca8da602e727420b580dadf889710dcf9e93262d622bae6efb3c4ceb854734ca` |
| B7 | `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_keyword_projection_writers.py:80` | `74dc8df3489a94dfca6baa71e450e3413f5515f1d716e43360e152c9264b4c13` |

## 9. 父任务拟修复方案的静态反馈（尚未复核新实现）

父任务反馈：KP-02 已委托原 migration slice 补随 Worker 的 canonical v1 / FTS backing 拒绝；KP-01 已添加 21,845→21,846 红测试；KP-03 已添加 proof 返回前、构建中、close 后新 scope 和 studio cleanup 抛错测试。此处只记录反馈，不声称红跑已结束或实现已修好；第 2 / 8 节发现仍绑定原 hash，待新 hash 复核。

**KP-01 拟用 actual-container 上界：在明确限定的同一 CPython 运行时、精确 Python int 键、普通 dict、仅新增/替换、clear 时丢弃整张 dict、无单键删除/tombstone 条件下，未找到具体反例。** 令 c_min 为实现完整 entry charge 的真实下界，N = min(配置 max_rows, 200000, max_bytes // c_min)。任何可接纳状态都不可能超过 N 行；用同运行时同类型字典逐条插入 N 个不同整数键，得到容器大小 C(N)，并在 admission 始终要求 payload_after + C(N) <= max_bytes，即可覆盖较小行数时实际容器所需容量，包括 16-bit→32-bit index 扩容。只缓存 C(N) 这个 int，探针 dict/keys 不作为长期缓存保留。该推理依据已检查的 CPython 3.11.9 分配布局，不推广到任意 Python 实现/不同容器策略。

复核实现时仍需核对：c_min 包括 id/token/text/entry/charge 整数全部计费项；探针按与 cache 一致的只增方式构造而非假定其它预分配 API 等价；N=0/零预算精确 bypass；max_rows/max_bytes 若允许运行时增大，必须重算或禁止改变旧 C(N) 所依据的约束。未来若引入逐键 delete/淘汰而不重建，此证明不再适用。

此方案会为小实际工作集保守预留较大的容器预算，可能降低实际保留行数，但这只影响命中率，不应缩减输出或改投影语义。一次最多 200k-key 探针的临时分配和启动耗时不属于“已保留缓存条目”，仍应在构建/启动成本说明中单列；不能把仅保存 int 结果解读成探针没有临时内存成本。本审查不运行该探针或测试。

**KP-03 拟用永久 `_closed`，clear 不复活，service.close 一进入先退役：方向覆盖已指出的窗口。** 后续检查必须确认 scope 接纳与 entry admission 都在同一锁下观察 retired，proof 在锁外计算后也不能重新打开 retired cache；退役动作不受随后 studio/history/其它 cleanup 异常阻断。尚不据方案描述关闭 KP-03。

## 10. KP-01 / KP-03 修复复核：已关闭这两个发现

复核时间：2026-09-09 09:52:41 +08:00。**只读新源码、测试源码及父任务已产生的 red/green 日志；本审查没有运行测试或 probe。** 两个生产文件在本轮读取前后 hash 一致，绑定见下表。第 7 节原 hash 留作初审历史，不覆盖成新版本。

| 发现 | 当前状态 | 静态闭环依据 |
|---|---|---|
| KP-01 | **关闭：当前 hash 静态修复复核通过** | 新 `_container_reservation`（74–78 行）按包括 int ID、16-byte token、空 text、charge int、slotted entry 在内的最小计费，推算可能保留的最大行数；同运行时 int-key dict comprehension 逐条构造 probe，返回且仅缓存两个 int。constructor（95–97 行）先限制配置到 200k/128 MiB，再取得固定 admission 行数/容器字节上界。234–239 行同时检查固定行数上界与 `payload + container_reservation_bytes`，已删除 `2 * dict_size + 256` 猜测。cache dict 仍只新增/替换、整体重建，没有删除/tombstone；在已声明 CPython 约束下未找到该实现的具体上界反例。 |
| KP-03 | **关闭：当前 hash 静态修复复核通过** | 新 cache.close（135–139 行）在锁下永久 `_closed=True`、清空并推进 epoch。clear（130–133 行）不重置 `_closed`。scope 在锁外完成 proof 后仍在接纳锁内检查 closed（151–156 行）；命中与 admission 分别在持锁区的 186 / 229 行再次检查。service.close 的第一步（714 行）即 cache.close，先于 reference/history/studio 等 cleanup，因此 studio 抛错也不会跳过退役。迟到请求可继续用 uncached 正确文本，但不能恢复缓存保留状态。 |

本轮重新阅读 `_refine_keywords` 175–244 行，完整父范围、同连接 pin/LEFT JOIN fallback、rows/signatures 切片及 commit-before-publication 未因这两项修复改变。容量不足仍只 bypass retention，不减少返回 ID 或裁短文本。KP-01 的 probe 有一次性临时 dict/key 分配、保守预算可能少保留一些实际条目；这些是公开的构造/命中率代价，不改语义，不能据此声称没有启动成本或总 RSS 已硬限额。

### 新增测试源码与现成日志核对

- `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_keyword_projection_cache.py:306`：真实构造 22,000 个 ID，以旧估算的临界 budget 做两次完整 scan；同一 scope 中每 500 行读取后断言预算，每轮比对全部 22,000 个 text，并检查第二轮保留命中。不是仅在前 500 行或较小 fixture 上避开原扩容边界。
- 同文件 328 行的三种 hook 分别在 proof 返回前、projection 构建中、scope 开始前 close，随后再次 clear + project 仍不得保留；覆盖了“clear 不能复活”的要求。这些是确定性函数交错，不是系统线程调度压力测试，不夸大为全并发回归。
- `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_keyword_refinement_service.py:328`：warm 后让 studio cleanup 抛错，检查 retained 为零，并再次 search 确认不重新保留。
- 已实际**读取**父任务日志 `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\keyword-projection-review-red.log:1`：5 failed / 45 deselected / 20.71s。容量项真实断言为 **5,920,306 > 5,789,586**，差额 **130,720**，与初审推导相符；cleanup 项保留了 15 行。三项 retire 红失败是旧实现缺少 close API 的 AttributeError，不伪称日志直接复现了全部线程竞争结果。
- 已实际**读取**父任务日志 `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\keyword-projection-review-green.log:1`：相同五个测试名称全部 PASSED，**5 passed / 45 deselected / 4.73s**；日志平台为 Windows / Python 3.11.9。日志本身没有记录运行时生产源码 hash，因此这里把“日志文件内容已核对”与“本轮源码 hash 已核对”分开陈述，不把它们伪装成自带签名的同一执行收据。

### 当前复核绑定

| 文件 | SHA-256 |
|---|---|
| `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\keyword_projection_cache.py:74` | `af16513ff8ba3e755cac22e264599347ebb0ad449691f3a75e0d35c000a6c3dc` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py:713` | `c01b905fc9acfe483cedc1588791afc3c2dd0295a27cc9aeb1a10eded876e1d5` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_keyword_projection_cache.py:306` | `f33c4b9c5e47b875ad100f2317471eae17bbcc93753844c3b520df61d41829d5` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\tests\test_keyword_refinement_service.py:328` | `e8e612d1f1c7131fdeca7e851a0f9656d5f16b40f28f98bda884576c1e48a387` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\keyword-projection-review-red.log:1` | `54bec9ae4d16e58ff7780665f1aaa5ad8cb75effa9ca1d4c9aefcf900ab2c319` |
| `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\keyword-projection-review-green.log:1` | `3567f0256d65eaf343aece78c090121a2d4aa82bd5569ed8da46b3a3a8b95264` |

关闭范围仅为 KP-01 / KP-03 原始问题；不关闭正在修复的 KP-02、尚未复核修复的两项 benchmark proof 问题，也不关闭全套 integration、性能、GUI/DAW 或发布门禁。未等待父任务其它运行。

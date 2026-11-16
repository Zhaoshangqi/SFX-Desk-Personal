# 数据库日常连接与状态轮询：R2B 增量证据

## 范围和初始证据

本轮只处理已批准完整计划中的普通数据库连接和前端状态生命周期，不替代 R0–R9 / 57 项完整要求。没有控制桌面、启动 DAW、使用剪贴板，未写原 SoundSeeker 安装或索引，也未安装依赖。

实际瓶颈是原生 `db::open_database` 每次连接都执行基础与扩展迁移 SQL。Python 普通 `desktop_store.connect` 已经不执行迁移；原生 `list_libraries` 读取已存储的 file_count/failed_count，并不逐库 COUNT。前端则同时存在三条启动 libraries 查询链和两条 health 查询链，旧轮询在 health/library await 后没有重新校验归属。

## 修改前测量

- 原始数据来自个人 QA 库 `.cache/search-catalog-22a39e643fe8490982f002834d24776d/data/app.sqlite3`，通过 SQLite read-only connection + backup 复制至 `.cache/db-hotpath-d56db3d6ba2a48fc8f81a82962b21a16/app.sqlite3`。测量只写该新副本，不读取音频或向量矩阵。
- 副本实际包含 157738 个可用素材、157518 个活动向量、一座素材库。Rust example 调用真实生产 `open_database` 和 `list_libraries`，debug profile；启动及 COUNT 不在样本内。
- `.cache/db-hotpath-before.json`：20 次普通 open + list，中位 2.4615 ms，p95 3.2767 ms；其中实际 list 中位 0.0489 ms。
- 另 20 次样本先持有 `BEGIN IMMEDIATE` 300 ms：open + list 中位 323.7744 ms，p95 339.0704 ms；20 次全部等到写锁释放才返回。该夹具没有修改素材数据，只持有写事务后 rollback。
- 修改前 benchmark 可执行文件保留在上述副本目录的 `database-hotpath-before.exe`，SHA256 `b2fcdaeffe86ed6dab6dc1711223b9bed2be5c2affff2100a38dab2e07851bde`；它不是桌面应用，只运行上述数据库阶段测量。

这些数字仅证明原生数据库阶段的额外写竞争，不是完整 AI 搜索延迟、用户桌面体验或与原版的性能等价证明。

## 实现与复查

- `db::open_database` 保留为启动入口：已知旧版本升级、两份迁移脚本的原子事务和最终 schema 校验。普通命令与启动后的库目录查询改用 `open_existing_database`；没有 CREATE 标志、建目录、DDL 或 WAL 模式切换。每次读取已提交的版本与结构，不缓存一个永久有效的“已初始化”标志。
- 校验覆盖版本序列、必要表/索引/触发器、FTS backing tables 和计数修订。显式拒绝未来版本、缺项和不兼容结构，而不是默默修复或生成空库。原生 list/search 命令通过阻塞任务池调用可单独测试的数据库函数。
- 前端 `status-controller.ts` 共享一次启动库信息，初次浏览不等 health/facets；状态循环串行，每轮结束 3 秒后再查。显式刷新合并为有界的下一轮，代次与 API 生命周期保护每个 await 后的发布。facets 初次/显式刷新变脏，失败后自动重试，成功后不在每轮重新聚合。
- 复查先复现再修正三处问题：首次分类统计失败后必须不用再次扫库也能恢复；旧启动库信息失败/作废后，初次浏览意图不能永久丢失；只读校验失败时 READ_WRITE 连接的自动关闭 checkpoint 不能改写未来版本库。
- 对最后一项，在 SQL 校验前暂时设置 `NO_CKPT_ON_CLOSE`，仅对完全接受的连接恢复正常 checkpoint 行为。两条拒绝路径均验证 main DB 与 WAL 字节保留；SQLite 仍可能创建 SHM，不宣称整个文件系统绝对无写入。

## 最终数据库阶段测量

`reports/database-hotpath-2026-09-08.json` 收集全部前后样本和原生源文件 hash；最终样本另存 `.cache/db-hotpath-after-final.json`。与修改前相同副本、debug profile 和各 20 个样本：

| 场景 | 修改前中位 / p95 | 修改后中位 / p95 |
|---|---|---|
| 普通 open + list | 2.4615 / 3.2767 ms | 2.0567 / 2.6397 ms |
| 另一连接持写事务 300 ms | 323.7744 / 339.0704 ms | 1.8012 / 1.8980 ms |

修改后 20/20 次读取都在持写事务的连接仍未 rollback 时返回，修改前为 0/20。不是完整 AI 搜索 p95、冷启动、复杂过滤或 DAW 拖放结果；不能将约 300 ms 的夹具等待消除解释为所有搜索加速相同比例。

## 测试与边界

- 前端最终父任务命令：246 passed / 19 files，16.52 秒；TypeScript/Vite 通过。日志 `.cache/db-hotpath-frontend-final.log` 与 `-final-build.log`。独立审查 22 个不修改的对抗用例和 51 个状态用例通过；现有 jsdom media pause 提示不是声卡验证。
- 原生独立复查 6/6 对抗用例通过，包含实际用户行、FTS 检索、旧版升级/失败回滚、WAL 拒绝、持写事务可见性和 VACUUM。实现者最终定向 26/26 通过。父任务最终完整命令 `cargo test --offline --manifest-path desktop/src-tauri/Cargo.toml` exit 0：164 passed / 3 显式 ignored，日志 `.cache/db-hotpath-native-final.log`。忽略项为剪贴板真人门禁和两个受其他测试调用的进程夹具入口，不算通过。
- DDL 校验对语法形式敏感；已验证本项目 v1–v4 升级、当前真实 QA 副本及 VACUUM，但不是所有历史变体兼容或整库完整性扫描。
- 状态 RPC 若未返回，后续状态轮次等待它；没有假装取消不可取消的状态请求。后台扫描实际完成后的分类刷新仍需事件/修订策略，不把此次初始与显式刷新归属修复当成 R4 完成。
- R2 的历史异步持久化回执、全规模并发性能/排序质量与其余 R2–R9 项仍开放；真实窗口、播放设备、剪贴板和 REAPER 接收/项目重开未操作或验收。

## 独立候选和包验证

- 新候选：`portable-candidates/database-status-20260908-1831/SFX Desk Personal/SFX Desk Personal.exe`。构建日志 `.cache/build-database-status-candidate.log`，TS/Vite、Rust release 和复制均 exit 0。没有启动桌面；默认首次运行创建本候选自己的新 `data/`，没有自动继承或迁移旧索引。
- App SHA256：`899d7b229b2120a85786fbc892e478d177bc9f8dc3575d547f188c927434667f`。
- Worker SHA256：`de556276a17721b70dc0546ccb66b9bce4b3875943d93e087c5bc15eb83b48d5`。本轮 Python/SQL 29 个源文件前后 hash 一致，缓存 Worker 与此前已验证的 cancellation 候选一致，因此使用 `-SkipWorker`，不是声称重建了 Python Worker。
- 新包收据：`reports/packaged-worker-2026-09-08-183258.json`，验收命令 exit 0；真实 CLAP/UCS/翻译、取消回执、搜索快照/细化、外部声音参考、组织/备份/恢复与渲染通过。Worker 正常 stdin EOF 后 exit 0，源合成音频 hash 未变。
- 裁剪输出位于 `.cache/acceptance-36320f4d-c31c-4b11-87e1-002e7bba3ce8/data/exports/clips/a2bb1d23-15d0-4620-be80-81d22d491a48/tone__clip.wav`：48kHz 单声道、12000–36000 源帧、0.5 秒，逐样本等于原音频对应片段，退出 Worker 后仍存在。这不证明 OLE 拖放或 REAPER 接收。
- 将该打包 Worker 创建并恢复后的 SQLite 再只读备份到新的自有 QA 目录，运行同一原生 example 的 bootstrap/hot-connection/library 查询，exit 0。桥接收据 `.cache/db-hotpath-packaged-bridge.json` 证明当前 Worker 数据结构与新的原生严格校验兼容；该小型合成夹具（2条可用元数据）的数字不用于性能结论。
- 原 `portable` App `949bb5fb…` 与上轮 cancellation App `fccecb0c…` 完整 SHA256 实测仍与先前收据相同；本轮新建候选，不覆盖用户正在使用的包。

本轮归类 **progress**，本增量已完成实现、独立复查、全量所涉语言测试和新包 headless 验收。R2 仍在进行，R3–R9 和 57 项完整范围不缩小。

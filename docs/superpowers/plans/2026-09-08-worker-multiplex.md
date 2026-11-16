# Worker 多路请求与执行分道实施计划

> For agentic workers: 使用执行计划与TDD，Rust传输和Python接收/调度按不重叠文件分工；不执行git提交或操作用户桌面。

**Goal:** 消除波形、裁剪、导出和统计占住整条AI查询通信通道的问题，保留完整SoundSeeker对齐目标。

**Architecture:** 同一数据目录仍只有一个Worker/一个DesktopService。Rust唯一响应读者按UUID分派，调用者等待不持Host锁；Python接收循环只校验/有界入队，查询、媒体、维护、状态、控制各有单一执行所有者。JSON完整帧串行写出。必须完成能力握手才能启用新传输，不把旧包误认支持并发。

**Tech Stack:** 已有Python threading/queue、Rust std/parking_lot、SQLite WAL；无新增依赖或C盘写入。

本轮分类依据：上一轮源码、测试和候选包收据改变了权威状态，属于progress。总计划R2继续in_progress，R3–R9和57项保留。此计划是R2依赖的R3调度前置，不代替后续优先级、协作取消、历史异步回执、媒体引擎及真实机器验收。

## 协议和所有权

- 请求/响应仍为version1 JSONL。保留1MiB请求、8MiB响应、UTF-8/有限数字/ID/参数校验。
- 新保留方法`worker_capabilities`返回`{"multiplexVersion":1,"maxInFlight":64,"lanes":["query","media","maintenance","status","control"]}`。Rust启动后先校验multiplexVersion=1再公开连接；失败明确拒绝，不静默降级。
- Rust最多64个尚未收据的请求；单请求超时仅撤回等待者，保留有界ID记录供迟到响应排空。未知/重复响应、坏帧、EOF使该连接全部等待者失败；不重放写操作。真正失联后下一次请求可按原有启动预算重启；普通超时不摧毁其它请求、内存快照或后台任务。
- Python同样最多64个接受但未完成响应的请求，总请求字节最多16MiB；单道排队最多32，队满立即显式错误。每条响应编码/输出受单帧限制，业务线程不持队列锁等待输出；唯一写者有界排队，失败唤醒所有执行器并结束接收，不无界堆积结果。
- 查询所有者负责search/translate_zh_en/classify/import_index，避免懒模型与SearchSessions跨线程。媒体所有者负责preview/prepare_clip/export，保持同源partial路径串行。个人备份预览/恢复、组织写入和项目存取由维护所有者串行。health/facets/browse_paths/detail等只读状态由状态所有者执行。已有线程安全后台任务的start/status/control在控制所有者执行；参考懒初始化也只在此道。
- EOF先停止接纳、排空已接纳工作和响应，再service.close。输出失败/协议致命错误不伪称工作已取消；关闭路径不可在仍使用服务时clear模型缓存。
- 本前置不把现有同步历史写入变成fire-and-forget，不谎称运行中的FFmpeg/ONNX已经取消；后续必须连同发布点、排队作废和可观察提交回执一起处理。

## 步骤

### 1. 复现和协议夹具（completed）
- [x] 新建`tests/test_worker_scheduling.py`，可控输入/输出和Event屏障：冻结preview/prepare_clip/export/health时search必须先返回；同query或media道不并行。
- [x] 覆盖逆序ID、同在途ID拒绝、容量/字节预算、有限响应、EOF排空、输出失败停止；用两个不同ID更新旧协议序列化回归，避免把旧串行重复ID当并发合法契约。
- [x] 运行`.venv/Scripts/python.exe -B -m pytest tests/test_worker_scheduling.py tests/test_worker_protocol.py -q --tb=short`记录RED：首次11失败/7通过，屏障下查询确实无法先返回，能力握手缺失，调度模块缺失；扩展容量/EOF用例后另记`.cache/multiplex-python-red-extended.log`。

### 2. 双端实现（completed）
- [x] 新增`src/sfx_model_kit/request_scheduler.py`，接线`desktop_worker.py`；23项协议/分道断言通过。只读复查发现异常退出writer等待、畸形重复ID误回执、无效Unicode ID及真实管道reader退出缺口；6项RED后修复，新增`worker_input.py`可停止原始管道读取，最终相关45项通过。
- [x] 重构`desktop/src-tauri/src/worker.rs`和独立transport模块，保留外部WorkerHost接口/隐藏进程树/所有权lease；实现者定向实际工程24项通过，父独立全量99通过/3显式忽略。逆序、超时迟到、EOF、并发写完整帧和能力不匹配拒绝均有回归；未改拖拽源码。
- [x] AST断言完整dispatch方法lane覆盖。额外发现后台渲染直接调用preview，新增服务级preview发布锁，实际竞态RED后GREEN，不只保护RPC入口；未知方法拒绝，模型/快照仍单一查询所有者。

### 3. 集成、质量与候选验证（completed）
- [x] 隔离真实DesktopService数据库/合成音频，屏障冻结媒体准备，实际关键词查询先完成且结果/快照不变；媒体释放后产物准确。4项通过，含逐样本裁剪和后台预览发布竞争；测试使用10秒观测/30秒屏障证明先后关系，不将其当延迟目标已达标。早次真实磁盘初始化较慢，一次2秒观测超时记录保留。
- [x] Rust实际双请求发送至隔离Python进程/夹具，先提交阻塞媒体再查询，确认查询在媒体返回前收到；不启动Tauri GUI。父全量99通过/3显式忽略，含生产Python配对，日志`.cache/multiplex-rust-full.log`。
- [x] 定向后端兼容回归281通过，1665.48秒，`.cache/multiplex-python-regression.log`。该长任务在最终协议修正前启动，因此修正后又按最终源码运行全部输入/协议/调度/复查/实际服务并发专项49通过，127.15秒，`.cache/multiplex-final-focused.log`；两组存在重叠，不相加成唯一测试数。前端133、Rust99通过/3显式忽略，独立复查限定范围无残留高/中风险。
- [x] 重新PyInstaller构建Worker及隔离候选`multiplex-20260908-1610`，未SkipWorker；TypeScript/Vite及离线Rust release通过，旧使用包未覆盖。日志`.cache/build-multiplex-candidate.log`保留链接器信息级warning。
- [x] 候选隔离协议退出0，`reports/packaged-worker-2026-09-08-161548.json`包含能力握手和四个同时在途请求的ID路由/结果检查，另覆盖真实CLAP/UCS/参考/保存恢复/逐样本裁剪。App `847cbc5f…`，Worker `7192d2d9…`。仅单条合成库功能验收，不外推真实规模p95。

### 4. 独立候选收据（completed）
- [x] 步骤3构建/回归/隔离协议均通过，重核App `847cbc5f…`、Worker `7192d2d9…`匹配报告，旧App `949bb5fb…`和Worker `91df5b53…`未变。补充正常EOF退出码及退出后产物断言后的最终收据`reports/packaged-worker-2026-09-08-163327.json`明确workerExitCode=0、clipSamplesExact/sourceUnchanged=true；退出后新片段仍为96080字节。未修改或重建生产二进制。
- [x] 完整计划、README、57项清单追加记录与专项收据均已更新；明确实际队列隔离证明、未处理的历史锁/CPU竞争/排队作废、未执行GUI/OLE/REAPER，不把合成单条耗时外推真实规模p95。该前置增量完成不等于R2或完整软件完成。

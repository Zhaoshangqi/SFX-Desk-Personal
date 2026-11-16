# Worker多路通信与查询分道验证

## 范围

完整计划仍为R2进行中、R3–R9待完成，57项功能和真实REAPER门禁不缩小。本次处理查询被其他RPC占道的根因，不改变CLAP/BM25/RRF排序公式、不替换索引、不修改原SoundSeeker或用户音频，不操作GUI/剪贴板/OLE。

## 已实现

- Rust Host锁不再覆盖响应等待。唯一响应读者按UUID找到等待者，32个并发部分写入/逆序响应回归确认完整帧与结果不串线。仍只启动一个受DesktopOwner/Windows进程树约束的Worker。
- 启动先握手`worker_capabilities`，验证multiplexVersion1、64在途上限和全部五条执行道；旧Worker明确拒绝，不将新App与旧后台混装成可用。
- Python入站校验与dispatch分离：查询/翻译/分类/导入同一个执行所有者；preview/clip/export同一个媒体所有者；组织/备份/项目存取维护道；只读统计状态道；现有后台任务控制道。AST回归覆盖实际方法表，没有漏掉的方法自动落到未知线程执行。
- 请求数量64、已接纳字节16MiB、每道最多32排队；响应队列8帧、单帧8MiB上限。输入额外只有有界预读帧/缓冲，并非16MiB覆盖全进程内存；模型、查询快照和每道正在构造的结果另有原有资源边界。队满明确报错，不静默抛弃已接纳写入。
- 超时仅结束对应Rust等待者，保留占据有界槽位的ID直到迟到响应被排空；不会重启整个Worker、串给下一请求或重放写入。64个未返回的超时请求会明确耗尽容量，而不是无限增加墓碑。未知/重复响应、坏帧和EOF使连接整体失败并回收其自有进程。
- 原生拖放取消仍独立于AI Worker，本次不更改上一轮意图模块。同步历史写入未偷偷变为后台忽略错误：真实SQLite写锁仍可能延迟查询首屏，须后续引入pending/committed/failed回执再拆出关键路径。

## 复查修正

1. 后台渲染会直接调用`DesktopService.preview`，只把RPC分到媒体队列不足以保护同源`.partial.wav`。真实背景调用与RPC并发测试先检测到重复解码，再加入服务级preview发布锁；两入口共享缓存产物、源音频未变。
2. 执行线程异常终止时，writer原先可能永远等空队列。独立复查及父复跑RED后改为可唤醒读取，异常统一停止，不在仍有执行器使用服务时清空状态。
3. 畸形重复请求原先能用正在写入的ID回一条错误，造成错误确认。现在在其它信封字段校验之前检查在途ID；重复属于连接错误，以null ID报告，不伪装原写入结果。不能UTF-8编码的ID在dispatch前拒绝，错误文字也保持可编码。
4. 普通后台stdin线程会在BufferedReader锁上阻塞，stdout断开后解释器关闭可能死锁。新`worker_input.py`对独占管道使用有界原始读取，Windows检查可读字节后读取并周期观察停止信号；服务退出等待真实管道读者结束。未安装钩子或控制桌面。[Microsoft PeekNamedPipe](https://learn.microsoft.com/en-us/windows/win32/api/namedpipeapi/nf-namedpipeapi-peeknamedpipe)说明其适用命名及匿名管道；此处只对Worker独占的读端使用，不宣称任意共享同步句柄永不阻塞。

## 当前证据

- 初始协议/分道RED：11失败/7通过；扩展容量等后15失败/2通过。修改后初步23通过，日志`.cache/multiplex-python-green.log`。
- 独立复查父复跑：6失败/10通过，日志`.cache/multiplex-review-red.log`；修复后输入/协议/分道/复查用例合计45通过，`.cache/multiplex-review-green.log`。覆盖真实pipe、隐藏Python解释器BrokenPipe/EOF退出、容量/字节/道上限、未flush不释放槽位、编码错误、异常退出和写者唯一性。
- 实际DesktopService+合成48kHz音频：冻结preview、prepare_clip、export的I/O时关键词查询和快照分页先完成；释放后音频产物有效、裁剪逐样本一致。后台preview与RPC共用发布所有者。最终4通过，22.84秒，`.cache/multiplex-service-green.log`。
- 上述实际I/O测试用10秒观测/30秒屏障证明先后关系，不是承诺10秒搜索体验。初次运行有SQLite建表耗时与2秒观测超时；没有将机器文件系统波动伪装成纯队列缺陷或隐藏失败记录。
- Rust生产传输与生产Python服务配对：测试专用preview屏障保持未释放时，实际空库search已返回total0；证明双端接线，不以仅提交请求代替返回证明。另有旧能力拒绝、握手前不公开连接、超时保留同一子进程、迟到响应排空等测试。父全量Rust退出0，99通过/3显式忽略；忽略仍为交互剪贴板和两个进程树夹具入口，不是失败用例临时跳过。
- 前端全量133通过/14文件，13.54秒，`.cache/multiplex-frontend.log`；旧jsdom媒体pause提示仍存在，不列为原生音频设备验收。
- 后端兼容回归281通过，1665.48秒，`.cache/multiplex-python-regression.log`。该长任务在最终管道/异常修正前启动；其间未改搜索/媒体/组织等业务逻辑，最终协议相关源码另完整重跑输入/协议/调度/复查/实际服务并发49项，全部通过，127.15秒，`.cache/multiplex-final-focused.log`。两组有重叠，不将281+49当唯一测试数，也不声称执行了所有Python测试文件。

## 后续门禁

独立复查对最终Python管道/调度/预览锁再次验证45+4项通过，在限定范围未发现残留高/中风险；POSIX只做代码检查，Windows实际管道/隐藏解释器退出已测。父的后端兼容回归及最终态专项均已退出0，构建与隔离包协议完成，不再有本轮未回收的验收进程。

## 新候选包

- 路径：`portable-candidates/multiplex-20260908-1610/SFX Desk Personal/`。重新构建Worker，不是复用旧Python二进制；PyInstaller、TypeScript/Vite、离线Rust release成功。各步骤日志见`.cache/build-multiplex-candidate.log`，保留链接器信息级warning。
- App SHA256：`847cbc5faa98d4ac18d958d1482e93eff0f58d77eb57cb9c882db0d5588fb29e`；Worker SHA256：`7192d2d9d5f46056f22ec9e75839728dd36d6b347e09f5a9ad73a954a23e5d95`。
- 隔离Worker验收退出0，报告`reports/packaged-worker-2026-09-08-161548.json`对应以上哈希。能力握手、四请求同时在途、真实CLAP/UCS、中英文/关键词/快照/细化/外部参考、组织/保存恢复/备份/渲染通过。四请求按health→search→preview→search返回，ID与结果逐项匹配；这些单条合成库的31/109ms观测不是暖查询p95或Tauri UI延迟。
- 48kHz单声道源取12000–36000帧，0.5秒裁剪逐样本一致，源未变。Worker退出后`.cache/acceptance-f938c2f6-067c-4c61-a675-71067dab2478/data/exports/clips/6240a414-c2ac-4b99-ac45-0e6f773361d0/tone__clip.wav`仍存在，96080字节。
- 报告desktopControlled/nativeClipboardTested/dawDropTested均false。未启动桌面应用，未操作SoundSeeker/REAPER或真实拖放。新候选默认独立新data，不自动继承旧索引。旧包App `949bb5fb…` / Worker `91df5b53…`未覆盖。

最终收据核查补上了一个验收缺口：先前脚本等待Worker退出但没有断言退出码。现已在输出报告之前关闭stdin、断言正常EOF退出码0，并再次检查片段存在；同一候选重新隔离验收退出0，最终报告`reports/packaged-worker-2026-09-08-163327.json`。它的App/Worker哈希不变，workerExitCode=0，clipSamplesExact/sourceUnchanged=true；四个同时在途请求按health→search→search→preview返回且ID逐项正确。新片段`.cache/acceptance-89a8eb62-901f-4154-82a4-0ecfaea192dd/data/exports/clips/eeca5806-7e65-4cd1-8925-5152d9ab670a/tone__clip.wav`在Worker退出后仍存在，96080字节。日志`.cache/verify-multiplex-package-exit.log`，没有以强杀兜底作为正常退出通过证据。

分道解决逻辑队头阻塞，不保证磁盘/CPU/ONNX线程池互不争用；仍需批量/前台优先级、排队请求作废、运行中协作检查点、媒体任务合并与预热、历史异步提交回执、真实规模暖/冷p95和R9交互验收。超时不是业务已经取消，FFmpeg/ONNX不被本次传输超时直接抢占。

控制道调用已有后台任务方法，其中部分方法仍可能等待SQLite；不能把分道解释成所有取消按钮都已即时响应。Rust当前业务响应期限从完整帧写入后起算，不覆盖启动/握手或等待写锁的全部时间，端到端截止预算仍待补齐。导入/分类与查询共享查询所有者，避免状态竞态，但长导入仍会占住查询道；完整代次切换的可用性属于R4。

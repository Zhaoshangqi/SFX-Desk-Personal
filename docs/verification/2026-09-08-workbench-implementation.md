# R1 工作台与拖放实现收据

日期：2026-09-08。**阶段性实现，不是全软件完成或真实DAW验收声明。** 完整范围继续由 `../superpowers/plans/2026-09-08-full-fidelity.md` 管理，R2开始。

## 本轮实现

- 从原包1.1.5重新核对布局并独立实现：紧凑顶栏，左侧分类/路径/音效库/列表，中央28px结果行，右侧可收起详情，底部全宽80px波形。保留冷黑薄荷绿。迁移入口放“库与索引”，效果架改为搜索下方展开。旧资源仅审计，未随包分发。
- 左右拖宽/键盘调宽/折叠和导航tab有版本化持久化与宽度边界；分类过滤、目录懒展开、列表/收藏/标签均实际接查询。目录只读取索引，处理Unicode/UNC/大小写/SQL通配符/同名路径边界。保存搜索和备份保留路径范围。
- Ctrl波形横向/纵向/斜向外拖：无选区交付原文件，选区交付对应源身份和边界的持久片段；普通拖动框选，Alt平移，左右柄调整。未就绪、失效、取消和重复开始不会发送旧片段；生成失败有明确重试。
- 原生窗口显式采用HTML拖放模式；自有Unicode CF_HDROP数据对象代替错误的父/子PIDL调用。文件列表、内存归属和独立STGMEDIUM生命周期均有测试。真正进入拖放前两次检查左键，所有传输共用原生单次执行保护。
- 原生响应区分dropped/cancelled/copied/not_started及错误，波形、结果、列表均显示对应状态；只有已确认的复制或接受COPY拖放才记录历史，不把取消算成功。
- 效果架仅展开不会关闭导航或禁用波形；波形/选区与分层渲染开始播放时相互暂停。组件事件测试不等于实机混音/听感测试，实时DSP引擎仍属R3/R7。
- 三项审查反馈已修复：清除路径删除RPC键而非发送空串；切库解除旧路径；普通资源细化保留父快照，只有“全部资源”等明确重置退出范围，错误不退回全库。

## 验证与构建身份

- 前端全套：`npm.cmd run test:run` **98 passed / 10 files**，TypeScript/Vite构建通过。日志含jsdom未实现媒体pause的提示，不声称真实音频播放经过验证。
- Rust全套：`cargo test --offline --locked --manifest-path desktop/src-tauri/Cargo.toml -- --skip native_clipboard_accepts_canonical_paths` **48 passed，2 ignored，1显式过滤剪贴板测试**。所有目标Clippy `-D warnings`通过；测试链接器有创建导入库的信息提示。
- 路径任务最终定向回归：**80 passed**（执行者报告，未用旧失败轮次作通过证据）。父任务更广组合：`pytest tests/test_path_navigation.py tests/test_organization.py tests/test_search_sessions.py tests/test_desktop_service.py tests/test_personal_backup.py -q --tb=short` **128 passed，934.73s**，没有把同时进行的编译/测试期间耗时当成空闲搜索性能。
- `scripts/build-personal.ps1`通过。构建前确认个人版及worker未运行；没有关闭用户进程。包位置：`E:\zhaoshangqi\AI\soundseeker-model-kit\portable\SFX Desk Personal`。自有data未用于本次协议测试。
- App SHA256：`80bc34fe99f44eefa58be2560ddbd48b14b513d6f60043773634310c3e5af16f`。
- Worker SHA256：`0e5a654d708e10007c070a13f0086ac76d2141ff9e546e3089a2319050c25c15`。
- 新包后台协议验收：`reports/packaged-worker-2026-09-08-121006.json`，对应上述hash。空白隔离库完成扫描（一段有效音频、一段故意损坏音频）、CLAP/UCS、中英文搜索、完整分页/细化、组织/备份还原、渲染、目录过滤。0.25–0.75s导出恰为源12000–36000帧，逐样本相等；源hash不变。worker退出后片段仍存在。该单素材用例不是大库性能或检索质量证明。

## 明确保留的验收缺口

- 未启动个人版GUI、原版或REAPER，没有控制桌面、浏览器、鼠标或调用系统剪贴板。所有数据和构建位于E盘。
- 实际WebView指针事件、窗口几何/DPI/滚动、跨进程DAW接收、长路径/网络音频真实读取、项目重开及听感仍需用户晚测。不能据DOM事件或内存数据对象测试勾选T2/T3/T5完整通过。
- 左键状态检查不等于完整手势代次校验；“松开后又按下”的晚到请求仍是R3待处理风险。真实接收成功也不等于DAW工程已保存。
- AI质量/自动门控/精确模式/外部参考/批量/个性化、异步并发、扫描代次/富元数据、文件事务、完整播放器/DSP/叠层/设置等继续按R2–R9实施，未缩小整体目标。

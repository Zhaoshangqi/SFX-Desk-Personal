# R1 工作台：有界源码审查

2026-09-08。只读审查 LibraryNavigator、layout-model、PanelSplitter、App、workbench.css 及现有测试；仅写本文。不运行应用、浏览器或桌面自动化，不访问剪贴板，不修改代码。父任务正在跑测试，本审查未重复启动测试。

## 收尾复查结论

2026-09-08 有界源码复查：原三项反馈（上一版合并为两项未修问题）均已解决。仅核对相关修复和新增测试源码，没有扩大审查或重跑测试。父任务报告测试由失败转绿；本复查不独立认证测试运行结果。

### 1. [已解决，原P1] 资源导航清除路径发送空串

- 原因：导航回调以空串表示清除，但后端只要存在 pathPrefix 就验证非空绝对路径。
- 修复证据：`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\App.tsx:185` 的 browseResources 合并过滤后，在 `:187` 删除空串 pathPrefix，再保存状态、发送 RPC。LibraryNavigator 的清除哨兵不再泄漏到请求，合法目录字符串保持原样。
- 测试源码：`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\Workspace.test.tsx:69` 断言目录精确路径以及“全部资源”请求不含 pathPrefix。

### 2. [已解决，原P2] 顶部切库残留旧路径

- 修复证据：`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\App.tsx:449` 的素材库下拉框复制 extraFilters 并 delete next.pathPrefix；不是保留旧目录，也不是改为空串。
- 测试源码：`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\Workspace.test.tsx:82` 在目录选择后切回全部素材库并提交，断言 filters 中不存在 pathPrefix。

### 3. [已解决，原P2] 导航细化意外退出结果内范围

- 修复证据：`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\App.tsx:185` 的 browseResources 不再调用 saved-search restore；普通导航以 preserveScope=true 调用 runSearch。`:148` 将该参数纳入 refine 判断，`:157` 发送 within_session，`:164` 不再清除普通细化的勾选状态。
- 显式重置：`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\LibraryNavigator.tsx:62` 仅“全部资源”导航传 resetScope=true；App 即使仍捕获到更新前的 withinResults=true，也因 preserveScope=false 且有 options 而不会附带旧范围。
- 无静默降级：`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\App.tsx:151` 对缺失 scope token 先抛错；`:167` 捕获请求错误后只显示错误，不重试全库。此处核对的是客户端行为，未重新执行后端过期快照测试。
- 测试源码：`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\Workspace.test.tsx:69` 覆盖目录细化保留父 token/勾选、显式全部资源移除 token/勾选。`:90` 覆盖打开效果架后导航仍保持效果架可见；App browseResources 本身不关闭 Studio。

## 首轮审查边界与保留说明

- 折叠列保留固定五轨模板；resource/results/detail 分别定位 1/3/5，分隔条 2/4，隐藏侧轨为0。当前源码未见因折叠而将结果或详情自动移到错误网格列的回归。
- PanelSplitter 有 pointer capture/up/cancel/lost-capture 清理、键盘调节；layout-model 对保存宽度/类型/版本设边界。当前原生最小窗宽1024，现有 fitPanels 测试也用1024；不把小于原生最小窗的算例直接报为生产错误。
- 资源树请求具备 effect cleanup 的 active guard，搜索具备 sequence guard；未见旧目录响应覆盖已经切换的根路径。目录树缓存对同根、同fileCount的索引变更没有修订标识，但本轮未建立当前可重现工作流，因此不列为确定回归。
- 搜索提交、导出、加入分层、复制文件、保存/恢复搜索、标签/列表/高级过滤、详情收藏/相似/复制路径/打开目录、库迁移/扫描、后台暂停恢复及播放器入口仍可从JSX追踪到。这里仅证明接线保留，不证明原生操作实测通过。
- CSS小窗、缩放、滚动和真实指针拖动不在jsdom布局能力范围；没有做视觉运行验收。现有 App 测试验证可见性/键盘调宽，不证明实际grid几何、播放器可视高度或鼠标capture行为。

## 关闭状态

本轮三项反馈均按源码证据关闭，没有新增未修发现。效果架打开状态与播放器 active/playback owner 的分离由父任务另行实现，不属于此次关闭结论；“播放器可见”的测试不证明手势可用或播放所有权正确。本次仍仅修改本文档。

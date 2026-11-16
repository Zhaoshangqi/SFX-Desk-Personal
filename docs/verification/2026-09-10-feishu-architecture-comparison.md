# 个人版与飞书音效平台方案对照

核对日期：2026-09-10。方式：授权账号只读获取飞书内容，静态核对当前个人版源码。没有修改应用、模型、素材、原版程序或生产索引；没有进行性能和听感测试。

## 结论

不是完全相同的实现。讨论稿和平台总体规划，与个人版都有“音频向量 + 元数据 + 工作流”的共同方向；但《智能检索 MVP》明确采用元数据文本检索，个人版当前主流程则是 CLAP 音频向量与 BM25 文本分数融合。

最重要的差距不是界面，而是：个人版尚未实现听音频生成描述、按独立搜索概念覆盖度排序、人工复核驱动的元数据体系。反过来，个人版已有音频向量检索，不能把它说成只是在查文件名。

这些文章是调研、产品规划和 MVP 说明，不是原版 SoundSeeker 源码；不能据此认定原版实际采用同样算法，也不能保证照搬后搜索结果或速度更好。

## 阅读覆盖与边界

已读取两个入口、全部枚举出的下级文章，以及模型调研直接引用的拟声词文章，共七篇正文：

| 文章 | 本次读取修订号 | 内容定位 |
| --- | ---: | --- |
| [AI 音频检索讨论总结+新调研](https://lilithgames.feishu.cn/wiki/CCs0wJgVZikOktkkt4hcc107nGc) | 338 | 问题讨论、案例与技术路线建议 |
| [AI 音效资产与智能检索平台设计文档](https://lilithgames.feishu.cn/wiki/G4e6wcGPNivz0lkxsdFcslPunog) | 664 | 团队平台总体规划，不等于全部已实现 |
| [自动打metadata实现调研](https://lilithgames.feishu.cn/wiki/Lt2WwOBOfibC6vkP9E5cdCv7nBb) | 106 | 音频理解标注、相似素材辅助标注 |
| [A2M 模型调研](https://lilithgames.feishu.cn/wiki/K8zfwNM38ihzuIkD9zMcGFWtnIe) | 658 | 多个音频理解模型的试验与比较 |
| [Audio Flamingo 3 优化方案迭代](https://lilithgames.feishu.cn/wiki/KxT8wekhoiJ27ikj7nFc5HAznge) | 652 | 离线生成描述的提示词与稳定性迭代 |
| [智能检索 MVP](https://lilithgames.feishu.cn/wiki/CvFJwvqBsiwBxukHG32cYNadnwe) | 476 | 元数据检索、文本规则 UCS、Concept 排序 |
| [语音拟声词 metadata 测试](https://lilithgames.feishu.cn/wiki/Na4PwNPFEiSBVLkLOpCcGMjdnbf) | 29 | 拟声词音频与描述示例 |

另已读取两份附带的 Metadata Word 规范正文，以及 [AI音效平台BUG单](https://lilithgames.feishu.cn/wiki/HSDawKgqHi9TWuknSNRc2MjenCg) 的全部 26 条记录中的需求、优先级、完成情况、备注字段；其中四条有业务内容，其余为空。

未读取四张内嵌表格的单元格：产品规划、模型比较、UCS 主分类权重、其他分类权重。现有账号授权缺少 `sheets:spreadsheet:read`，提升沙箱权限不能补充 OAuth 授权。没有修改授权或尝试绕过。以下不推测这些表格内的分值。

没有独立播放演示视频、试听示例音频、核验示例 CSV 或重新评测附件中的模型输出；也没有逐项校验 UCS 翻译工作簿。图片自动生成的替代文字不作为模型效果证明。

## 两条实际不同的流程

### 文档 MVP

入库：读取原生文字 → 音频理解模型离线补充 AI 描述 → 根据文件名/描述/关键词/目录匹配 UCS 文本规则。

检索：中文需求 → AI 或词典扩展独立概念 → FTS5 召回文字命中项 → 优先按命中的不同概念数量排序，再结合概念分和 BM25。

此处的 AI 描述来自“听音频后写文字”。总体规划另外提到了 Audio Embedding、公共记忆和 AI 分层设计，不能与这个纯元数据 MVP 混为一谈。

### 个人版当前源码

入库：读取已有内嵌文字 → CLAP 编码音频并保存向量 → UCS 分类器预测 → 保存索引。

检索：中文音效术语映射，未覆盖部分本地翻译 → CLAP 编码搜索文字 → 与音频向量计算相似度；同时全文检索已有文字 → 融合两类分数 → 按配置进行筛选和本地偏好调整。

CLAP 在这里负责把文字和声音变为可比较的数值表示，不会自动输出一段声音描述。已有向量可用于以声搜声。

## 逐项比较

| 项目 | 文档方案 | 当前个人版 | 判断与影响 |
| --- | --- | --- | --- |
| 已有元数据 | 保留原生信息，区分 Description、Keywords、Category | 导入原始字段；扫描读取受支持的内嵌描述/关键词，并记录提取来源 | 方向一致，但字段覆盖不等于所有格式都支持 |
| AI 生成描述 | WAV 输入 Audio Flamingo 3 等模型，生成声音描述 | 未发现音频描述生成模型接入；当前只是提取已有文字 | 关键缺口：无文字素材不会因此自动获得材质、动作、氛围描述 |
| 查询理解 | 按主体/动作/材质、情绪、轻重等组织独立 Concept，扩展同义词 | 音效术语表 + 本地 Marian 翻译 + 静态英文扩展 | 不等同于大语言模型理解、拆解需求 |
| 在线检索 | MVP 仅依靠元数据；概念覆盖优先 | CLAP 音频相似度 + BM25 文本分数融合 | 原理有交集，排序规则明显不同 |
| UCS | 根据文字证据打分；低分不分类、冲突或中等分复核 | 音频向量输入 UCS 分类器，自动索引取第一名；有既有结果复用逻辑 | 用同一分类标准不意味着分类方法或结果相同 |
| 人工与 AI 信息 | AI Metadata 与人工确认的 Public Metadata 分离 | 保留来源与部分独立人工标签，但没有完整描述/UCS 修正审核流程 | 不应把扫描进度“完成”理解为人工确认正确 |
| 使用经验 | 规划团队共享查询选择、分层设计经验 | 本地收藏、历史、使用事件与固定规则偏好调整 | 本地偏好不是模型训练，也不是团队公共记忆 |
| 分层设计 | 规划自然语言拆 Layer、分别找素材、推荐组合 | 已有手动选素材、编辑层和混合渲染 | 手动分层不等于 AI 自动声音设计或源分离 |

## 排序差异的具体证据

MVP 的基础字段权重写在正文：文件名 3.0，描述/关键词 2.5，分类/子分类 2.0，库/设计师 1.0。这不是未获授权的 UCS 规则评分表。

MVP 先比较不同 Concept 的命中数；同义词和翻译词归入同一概念。正文规定一、二、三个概念分别计 20、55、90 分；同概念重复命中的额外分受限。因此同时满足两个需求维度，应优先于仅把一个词反复写很多遍的素材。

个人版主混合流程没有上述 Concept 分组及覆盖优先排序。`fuse_rankings` 按 CLAP 最高分选择融合比例，并调整弱语义/强文字命中的贡献；这是分数融合，不是概念计数。

个人版混合检索的 BM25 有 12 个位置权重。FTS 第一列是未索引的 `file_id`，其位置权重 5 不属于文件名。按实际建表顺序，文件名为 3、关键词为 2.5、`sm_description` 为 1，另有分类和 `search_text` 等字段。不能只看到使用 FTS5/BM25 就认定与 MVP 的字段权重相同；也不能脱离字段投影、重复信息和融合过程单独断言某个权重就是当前差异的唯一根因。

向量检索目前使用已保存矩阵与查询向量的点积及范围筛选，不是文中提议的固定 Top 50–100 粗召回后再交给大模型重排。也未发现这里使用 HNSW/FAISS 近似检索。

## UCS 与标注质量的风险

MVP 正文可确认的规则包括：有效 CatID 前缀直接采用；高分且领先足够才自动确认；中等分或候选接近时复核/冲突；同父类冲突可只保留大类；其他分类最多三个并需要独立文字证据。具体证据来源权重位于未读取表格中。

个人版自动索引保存 UCS 分类器 Top 1，并记录概率和 Top 5 候选，当前保存函数未设置最低置信度或第一/第二名差距门槛。已有向量及导入标签存在复用分支，但不是完整的“人工确认优先、原生次之、AI 兜底”规则体系。分类概率也不能直接当成人工评测正确率。

Audio Flamingo 3 迭代文档给出了多次生成、不同语言和描述重点的提示词方案，同时承认复杂分层音效的材质容易误判。文内关于低错误率、可写入率和小样本表现的记录，不能直接转述为所有音效语义准确率达到 99.9%。BUG 单仍记录提示词导致的错误元数据问题。这轮未独立复现实验。

## 对个人版最值得借鉴的部分

1. 优先补齐离线 AI 描述，而不是替换现有 CLAP。先针对缺描述的新库做小样本试验；生成结果另存，保留原生与人工修正字段。模型耗时、显存和准确度需在本机验证，不放到每次搜索的同步等待路径上。
2. 加入分类复核状态。明确人工确认、有效原生 CatID 和模型建议的来源；低置信度不强行显示为已确认，保留冲突原因与可修改入口。具体阈值需要评测，不能照抄文字规则分数作为分类器概率门槛。
3. 将 Concept 检索作为可对比模式或重排实验，而不是立即覆盖 SoundSeeker 对齐的默认排序。它有助于表达多条件需求，但元数据错误、同义词扩展失控也会影响结果。
4. 用同一素材范围、同一偏好设置、同一结果策略，对比当前混合检索、元数据 Concept 检索及二者结合。选择 30–50 条真实需求，记录前十结果可用性、漏检、耗时和分类错误；不能只凭单条截图认定新方法更好。
5. 个人版暂不必实现团队服务端；先做好本地人工纠正及可追溯保存，未来确实需要团队共享时，再设计 Public Metadata / Public Memory。

以上为分析建议，尚未实施。

## 当前源码证据

- 描述只提取、不生成：`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\embedded_metadata.py:1`
- 提取来源与重扫保护：`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\scan_metadata.py:82`
- 查询术语与本地翻译：`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py:125`
- 混合全文检索：`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py:434`
- 语义检索与分数融合：`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_service.py:474`
- 融合规则：`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\native_rank.py:111`
- 实际 FTS 字段顺序：`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\retrieval_projection.py:7`
- FTS 建表和 BM25 调用：`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\semantic_text_index.py:102`；`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\semantic_text_index.py:185`
- 向量点积：`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\vector_search.py:96`
- 音频编码与分类：`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_indexer.py:352`
- UCS 保存 Top 1：`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\desktop_indexer.py:203`
- UCS 分类器：`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\ucs.py:87`
- 本地固定偏好规则：`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\search_personalization.py:23`
- 手动分层与渲染：`E:\zhaoshangqi\AI\soundseeker-model-kit\desktop\src\Studio.tsx:87`；`E:\zhaoshangqi\AI\soundseeker-model-kit\src\sfx_model_kit\studio.py:381`

飞书原文读取副本保存在 `E:\zhaoshangqi\AI\soundseeker-model-kit\.cache\feishu-architecture-20260910`，仅用于本地核对。结论对应上述修订及本次源码状态，不代表未来版本。

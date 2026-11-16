# SoundSeeker 迁移状态记录

记录时间：2026-09-02 16:04（Asia/Shanghai）

此文为历史快照。2026-09-07 已完成真实索引迁移，最新进度和待办见 `2026-09-07-completion-work.md`。

## 当前实机状态

- SoundSeeker 正在运行并继续写入索引。
- 只读配置位于 `C:\Users\zhaoshangqi\AppData\Roaming\cn.soundpic.soundseeker\index_location.json`，其索引根指向 `D:\seekersuoyin`。
- 检测到 `Boom Library`，库 ID 为 `79af96f49f1c07e2`，已发现并可浏览 157,738 条记录，失败数为 0。
- `embedding_space_id` 为 `clap-lora-v3`，`encoder_version` 为 `clap-audio-v2-b1fix`。
- `vectors_complete=false`、`searchable_count=0`，库目录当前只有 `meta.json` 和持续增长的 `soundseeker.db`，尚无可复用的 `vectors.bin` 与 `ids.txt`。

## 已实现边界

- 个人版会自动读取索引位置和每个库的 `meta.json`，逐库显示元数据规模与向量就绪状态。
- 扫描未完成时不会打开、复制或修改 SoundSeeker 的活动数据库。
- `vectors_complete=false` 时不会读取可能存在的半成品 `vectors.bin` 或 `ids.txt`。
- 只有模型空间、编码器版本、向量字节长度和 ID 行数基础校验均通过时，状态才会标记为可进入只读导入。
- 当前只实现发现和就绪门禁，没有伪造“已导入”按钮或语义检索能力。
- 便携数据根从代码层拒绝 C 盘；当前构建、WebView 缓存和应用数据库均位于 E 盘项目/便携目录。

## 下一道门禁

SoundSeeker 完成向量生成并停止写入后，先确认真实活动代次目录和 manifest 格式，再实现一致性快照、哈希校验、E 盘自有代次激活以及映射盘/UNC 路径重映射。首批 157,738 条真实素材验证成功后，新增素材切换到个人版独立增量扫描。

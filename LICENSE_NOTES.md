# Model usage notes

纯净便携版将以下 `models/` 路径放在 `resources/models/` 下；保留模型和 FFmpeg 的原始许可文件。便携版另外包含从微软官方下载的 WebView2 Fixed Version Runtime，其完整文件及第三方许可查看入口保留在 `resources/webview2/`，使用受微软对应运行库条款约束。该包用于用户本人在另一台电脑本地使用，不代表已经完成公开再分发的授权审查。

本目录用于模型的个人本地复用，不代表获得 SoundSeeker 应用源码、商标或界面素材的授权。

安装包内的 `models/LICENSES/models.txt` 是当前可见的模型许可声明。该文件将 “SoundSeeker CLAP text encoder (LAION-CLAP + SoundSeeker LoRA)” 标为 CC0-1.0，并将 UCS 来源描述为公有领域或免费使用倡议；但它没有单独、明确地列出音频编码器和 UCS 分类器权重的授权范围。

工具包不会绕过登录、订阅、许可证校验或网络服务，只调用本机已存在的标准 ONNX、JSON、NPY 和 tokenizer 文件。若未来对外分发模型文件，应重新核对权利范围并取得必要确认。

为保证本地离线解码独立性，提取脚本同时复制 SoundSeeker 自带的 FFmpeg 可执行文件及其运行 DLL，并保留原始 `models/tools/ffmpeg/FFmpeg-LICENSE.txt`。当前用途仍限定为个人本地使用；对外分发时还需遵守该 FFmpeg 构建对应的许可条款。

`src/sfx_model_kit/query_terms.json` 保存本机 SoundSeeker 可执行文件中只读核对的 211 条检索术语映射，含源文件 SHA-256 与表地址，用于个人版查询行为对照；不包含原版可执行代码，不在运行时读取或调用原版软件。这不构成对外分发该词表的授权。

`models/translation/source-vocab.json` 是 Helsinki-NLP 的 [opus-mt-zh-en vocab.json](https://huggingface.co/Helsinki-NLP/opus-mt-zh-en/blob/cf109095479db38d6df799875e34039d4938aaa6/vocab.json) 的未修改副本，仅文件名改变；版本为 `cf109095479db38d6df799875e34039d4938aaa6`。该模型仓库标注 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。自研代码借此恢复分词片段在同一共享词表中的真实编号，不改模型权重；这不代表与 SoundSeeker 的检索排序一致。

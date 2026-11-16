# SoundSeeker SFX CLAP + UCS 模型拆解报告

## 结论

本工具包已经把个人本地复用所需的模型推理链从 SoundSeeker 安装目录中独立整理出来：音频与文本可进入同一个 `clap-lora-v3`、512 维、L2 归一化语义空间；同一向量既能做音频/文本相似度检索，也能进入 753 类 UCS 分类器或与 753 个 UCS 文本原型比较。

可完整复用的是**当前 SFX LoRA 的最终推理行为**。ONNX 内已经是合并后的有效权重，不需要 LAION-CLAP 原始仓库，也不需要运行时挂载 LoRA。不能从这些合并权重唯一反推出原始 LoRA 的 A/B 矩阵、训练数据、优化器状态和精确训练工程，因此它不是可继续原训练的 LoRA adapter 包。

## 组件与接口

| 组件 | 精确输入 | 精确输出 | 用途 |
| --- | --- | --- | --- |
| CLAP 音频编码器 | `waveform: float32[1,480000]` | `audio_embedding: float32[1,512]` | 音频语义向量 |
| CLAP 文本编码器 | `input_ids/attention_mask: int64[batch,77]` | `text_embedding: float32[batch,512]` | 文本语义向量 |
| UCS 分类器 | `embedding: float32[batch,512]` | `logits: float32[batch,753]` | 闭集 UCS 分类 |
| UCS 原型池 | `753 x 512 float32` | 余弦相似度 | 开放式语义到 UCS 匹配 |

所有下游向量都必须来自这一套 `clap-lora-v3`。维度相同不代表空间相同，不能替换为原版 CLAP、CLIP 或其他 512 维模型。

## SFX LoRA 状态

`pool_meta.json` 保留了训练侧线索：`lora_r=16`、`lora_alpha=32`，原型池所用 checkpoint SHA-256 为 `c0aeb730b59e55b5ded08febb5eceab0403dd90ae768eceabcede39d0681a01d`。

对两个 ONNX 运行图逐节点和 initializer 检查后，没有发现 LoRA 节点或独立 LoRA 参数：

- 音频图：683 节点、303 initializers、opset 20。
- 文本图：792 节点、322 initializers、opset 18。
- 两图的运行时 LoRA 引用均为空，状态为 `merged_or_folded`。

因此实际部署直接使用 ONNX 即可。若记有效权重为 `W'`，常见 LoRA 合并关系是 `W' = W + (alpha/r)BA`；只知道 `W'` 时，`W`、`A`、`B` 有无穷多组分解，无法唯一恢复原 adapter。即使以后找到完全匹配的 base checkpoint，也只能从差分矩阵继续分析或做低秩分解，仍不等于恢复原训练参数命名和状态。

## 音频编码链

1. 用 libsndfile 读取 WAV、FLAC、OGG 等格式；失败时自动调用随工具包提取的 FFmpeg，支持 AAC、M4A、MP3、OPUS、WMA 等常见格式，不再依赖原 SoundSeeker 目录。
2. 多声道按样本均值下混为单声道。
3. 使用 polyphase 重采样到 48 kHz。
4. 每次模型输入固定为 10 秒，即 480,000 个 `float32` 样本。
5. 短音频先重复完整内容，再对最后不足部分补零；长音频采用 10 秒窗、默认 5 秒 hop，并确保包含最后一个完整尾窗。
6. ONNX 图内部执行 STFT、Log-Mel、HTSAT 和投影，不需要调用方自行算频谱。
7. 每窗输出先 L2 归一化；多窗默认求均值后再次 L2 归一化。

工具包不自动做峰值、RMS 或 LUFS 归一化，避免改变模型原本接收的相对电平。

## 文本编码链

- 使用随模型保存的 RoBERTa BPE tokenizer，词表规模 50,265。
- 特殊 token 为 `<s>=0`、`<pad>=1`、`</s>=2`。
- 自动添加特殊 token，并截断或补齐到 77 token。
- ONNX 输出 512 维向量，运行时再次做 L2 归一化。
- 模型主要以英文语义训练，自由文本检索优先使用简洁、具象的英文 SFX 描述。

中文 MarianMT 是 SoundSeeker 的独立前置翻译组件，不属于 CLAP/UCS 必需链。提取脚本可用 `--include-translator` 选择复制，但当前核心包没有强制耦合它。

## UCS 分类器

分类器的结构已从 ONNX initializers 完整导出到 `ucs_classifier_weights.npz`：

```text
x0 = L2Normalize(x)
h1 = LeakyReLU(x0 @ W0.T + b0, alpha=0.1)
h2 = LeakyReLU(h1 @ W1.T + b1, alpha=0.1)
h3 = LeakyReLU(h2 @ W2.T + b2, alpha=0.1)
logits = h3 @ W3.T + b3
```

四层尺寸依次为 `512 -> 512 -> 512 -> 512 -> 753`，前三层使用 LeakyReLU，最后一层不加激活。标签顺序严格由 `ucs_classifier_labels.json` 决定。工具包提供 ONNX Runtime 和纯 NumPy 两种后端；softmax 只用于把 logits 转成便于排序的相对置信度，这些数值不是经过校准的绝对概率。

## UCS 原型池

`pool_vectors.npy` 是 753 个 `float32[512]` 归一化向量，顺序由 `pool_meta.json:catid_order` 决定。每个向量来自 `ucs_dictionary.json` 中相应分类解释文本的 SFX CLAP 编码。

它与 MLP 分类器用途不同：

- **MLP 分类器**更适合给音频做闭集标签预测。
- **原型池**更适合将文本意图或音频向量与 UCS 解释语义直接比较。
- 两路结果可以组合，但当前工具包保持原始分数，不擅自写死融合权重。

## 独立检索索引

`sfx-model-kit index` 会为文件夹中的每个音频保存一个归一化向量：

- `embeddings.npy`：`N x 512 float32`，查询时使用 mmap，不必一次复制整个索引。
- `files.json`：原始绝对路径、文件大小和修改时间。
- `index_meta.json`：空间 ID、维度、文件数和创建时间。
- `failures.json`：无法解码或编码的文件及错误。

文本查询和参考音频查询都执行精确余弦扫描。157,738 条向量本体约为 308 MiB；这是无近似误差的 `O(N x 512)` 实现，后续如需百万级规模可在不重算向量的前提下接 FAISS/HNSW。

这部分复用了模型检索核心，但没有冒充完整复刻 SoundSeeker 的 SQLite FTS5/BM25、中文翻译、元数据融合、RRF/Fusion V2 或界面层。

## 文件哈希

| 文件 | 大小 | SHA-256 |
| --- | ---: | --- |
| `clap_audio_encoder_f32.onnx` | 124,417,796 | `27496699dda78e084b5726f63188a57283c570f67464ce9385d0cbc696a275c6` |
| `clap_text_encoder_f16.onnx` | 255,322,435 | `00c9eb83dc527d9b26c9100bfee7ae9915942b95d49d1b9b32aadb7a9b9ea3c8` |
| `ucs_classifier_f32.onnx` | 4,714,469 | `dad8d237b2b4fcf927e65042cb60e79d13d9a226f32a0566724965bca3cd2df9` |
| `pool_vectors.npy` | 1,542,272 | `cf655623280a81c3ea42fcf38fee60edb86fe057f5a99f3745225aa12355305e` |
| `ucs_dictionary.json` | 644,951 | `3fc4adcc5aaa7caeba6093fa8cdbb9191f5e2af7a7aad3a274f8ba9faf8b9cdd` |

完整清单和来源路径见 `models/manifest.json`。移动或备份后运行：

```powershell
.\.venv\Scripts\python.exe scripts\verify_artifacts.py
```

仍保留原 SoundSeeker 安装目录时，可额外逐文件与来源比对：

```powershell
.\.venv\Scripts\python.exe scripts\verify_artifacts.py --against-source
```

## 已完成验证

验证日期：2026-09-02，ONNX Runtime CPUExecutionProvider。

- Python 编译检查通过。
- 2 个运行测试通过：文本编码/UCS 原型匹配、音频编码/UCS 分类、NumPy/ONNX 分类器一致性。
- 8 组随机输入中，NumPy 与 ONNX logits 最大绝对差 `1.1444092e-05`，平均差 `2.6643654e-06`，top-1 全部一致。
- 英文文本 `A heavy metal door slams shut.` 的 UCS 原型首项为 `DOORDungn`，余弦相似度约 `0.7403`。
- 真实 Doom 攻击 WAV 可生成单位范数向量，并得到 `FIREWhsh`、`DSGNWhsh`、`WHSH`、`FGHTMisc`、`MAGSpel` 等合理候选。
- 7 文件小型索引构建成功，失败数 0；参考音频搜索返回自身 `1.0`，同组两个变体约 `0.8781` 和 `0.8557`。
- 有效 MP3 经 FFmpeg 解码为 48 kHz 单声道，并成功生成形状 `(1,512)`、范数 `1.0` 的向量。

## 复用边界

- **已具备**：离线音频嵌入、英文文本嵌入、音频/文本互搜、UCS MLP 分类、UCS 原型匹配、批量建库、模型提取、哈希校验。
- **无需具备**：SoundSeeker 主程序、账号、在线接口、原 LAION-CLAP Python 工程或独立 LoRA adapter。
- **无法由现有文件恢复**：原始 LoRA A/B 参数、训练数据、损失函数细节、优化器和训练过程。
- **授权范围**：当前按个人本地使用整理；若以后重新发布模型或软件，需要重新核对各权重、UCS 数据及 SoundSeeker 资产的授权。

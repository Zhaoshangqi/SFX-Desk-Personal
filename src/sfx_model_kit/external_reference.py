import math
import re


REFERENCE_FIELDS = {"version", "fileName", "sha256", "modelSha256", "embeddingSpaceId", "preprocessing", "durationSeconds", "embedding"}
PREPROCESSING = "clap-lora-v3-mean-10s-hop5-ffmpeg-v1"
AUDIO_MODEL_PATH = "onnx/quantized/clap_audio_encoder_f32.onnx"


def validate_external_reference(value):
    if not isinstance(value, dict) or set(value) != REFERENCE_FIELDS:
        raise ValueError("外部参考描述字段无效")
    if type(value["version"]) is not int or value["version"] != 1:
        raise ValueError("外部参考版本不兼容，请重新选择音频")
    name = value["fileName"]
    if not isinstance(name, str) or not name.strip() or len(name) > 255 or any(ord(character) < 32 or character in "/\\" for character in name):
        raise ValueError("外部参考文件名无效")
    for field in ("sha256", "modelSha256"):
        if not isinstance(value[field], str) or not re.fullmatch("[0-9a-f]{64}", value[field]):
            raise ValueError("外部参考内容或模型标识无效")
    if value["embeddingSpaceId"] != "clap-lora-v3" or value["preprocessing"] != PREPROCESSING:
        raise ValueError("外部参考向量空间或预处理不兼容，请重新选择音频")
    duration = value["durationSeconds"]
    if type(duration) not in (int, float) or not 0 < duration <= 3600 or not math.isfinite(duration):
        raise ValueError("外部参考时长无效")
    embedding = value["embedding"]
    if not isinstance(embedding, list) or len(embedding) != 512 or any(type(number) not in (int, float) or abs(number) > 1.0001 or not math.isfinite(number) for number in embedding):
        raise ValueError("外部参考必须包含512维有限向量")
    norm = math.sqrt(sum(number * number for number in embedding))
    if not math.isfinite(norm) or abs(norm - 1) > 1e-4:
        raise ValueError("外部参考向量必须已归一化")
    return {**value, "embedding": list(embedding)}

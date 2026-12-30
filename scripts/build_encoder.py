"""把向量模型转换成服务使用的格式（模块设计 semantic.md 5.3）：
uv run --with sentence-transformers --with onnx python scripts/build_encoder.py 目录

模型 BAAI/bge-small-zh-v1.5（MIT 许可）取自本机的 Hugging Face 缓存，没有时联网下载。转换要用 torch，服务运行时不用。
"""
import shutil
import sys
import tempfile
from pathlib import Path

MODEL, REVISION_FILE = "BAAI/bge-small-zh-v1.5", "SOURCE"


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("用法：uv run --with sentence-transformers --with onnx python scripts/build_encoder.py 目录")
    import torch
    from huggingface_hub import snapshot_download
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from transformers import AutoModel, AutoTokenizer

    source = Path(snapshot_download(MODEL, allow_patterns=["*.json", "*.txt", "*.safetensors"]))
    inner = AutoModel.from_pretrained(source, attn_implementation="eager").eval()

    class Encoder(torch.nn.Module):
        """取第一个词元的向量并归一化，与模型说明一致。"""

        def __init__(self):
            super().__init__()
            self.inner = inner

        def forward(self, input_ids, attention_mask):
            out = self.inner(input_ids=input_ids, attention_mask=attention_mask, token_type_ids=torch.zeros_like(input_ids)).last_hidden_state[:, 0]
            return torch.nn.functional.normalize(out, dim=-1)

    sample = AutoTokenizer.from_pretrained(source)(["记录已递交", "截止"], return_tensors="pt", padding=True)
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        full = Path(tmp) / "full.onnx"
        torch.onnx.export(Encoder(), (sample["input_ids"], sample["attention_mask"]), str(full), input_names=["input_ids", "attention_mask"], output_names=["vector"],
                          dynamic_axes={k: {0: "batch", 1: "length"} for k in ("input_ids", "attention_mask")}, opset_version=17, dynamo=False)
        quantize_dynamic(full, folder / "model.onnx", weight_type=QuantType.QInt8)
    shutil.copy(source / "tokenizer.json", folder / "tokenizer.json")
    (folder / REVISION_FILE).write_text(f"{MODEL} {source.name}，int8 量化\n", encoding="utf-8")
    print(f"已写入 {folder}（{(folder / 'model.onnx').stat().st_size / 1e6:.0f} MB）")


if __name__ == "__main__":
    main()

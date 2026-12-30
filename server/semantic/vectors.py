"""向量模型（模块设计 semantic.md 5.3）：把一句话算成向量，在本机运行，不联网、不外发。模型文件由 scripts/build_encoder.py 生成。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Protocol

import numpy as np

QUERY = "为这个句子生成表示以用于检索相关文章："  # bge-small-zh-v1.5 要求只加在查询前面
LONGEST = 512  # 模型能读的词元数


class Encodes(Protocol):
    name: str

    def texts(self, texts: list[str]) -> np.ndarray: ...

    def query(self, text: str) -> np.ndarray: ...


class Encoder:
    def __init__(self, folder: Path):
        import onnxruntime
        from tokenizers import Tokenizer
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        options.enable_cpu_mem_arena = False  # 不预留内存
        self._session = onnxruntime.InferenceSession(str(folder / "model.onnx"), options, providers=["CPUExecutionProvider"])
        self._tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self._tokenizer.enable_truncation(LONGEST)
        self._tokenizer.no_padding()
        self.name = hashlib.sha256((folder / "model.onnx").read_bytes()).hexdigest()[:12]

    @classmethod
    def from_env(cls, env=os.environ) -> Encoder | None:
        """EMBED_MODEL 为模型目录；没有配置时返回 None，只按字面检索。配置了却没有文件时报错，不悄悄变差。"""
        if not env.get("EMBED_MODEL"):
            return None
        folder = Path(env["EMBED_MODEL"])
        if not all((folder / f).is_file() for f in ("model.onnx", "tokenizer.json")):
            raise FileNotFoundError(f"EMBED_MODEL 指向的目录没有模型文件：{folder}（用 scripts/build_encoder.py 生成）")
        return cls(folder)

    def texts(self, texts: list[str]) -> np.ndarray:
        return np.stack([self._one(t) for t in texts])  # 逐条算：长短不一的放在一批，补齐会占用大量内存

    def query(self, text: str) -> np.ndarray:
        return self._one(QUERY + text)

    def _one(self, text: str) -> np.ndarray:
        e = self._tokenizer.encode(text)
        out = self._session.run(None, {"input_ids": np.array([e.ids], dtype=np.int64), "attention_mask": np.array([e.attention_mask], dtype=np.int64)})
        return np.asarray(out[0])[0]


def vectors(encoder: Encodes, texts: list[str], cache: Path | None) -> np.ndarray:
    """这些文字的向量。算过的存在 cache 目录，按模型和文字的哈希取用，只留最近一份。"""
    if cache is None:
        return encoder.texts(texts)
    path = cache / (hashlib.sha256(json.dumps([encoder.name, QUERY, texts], ensure_ascii=False).encode()).hexdigest()[:32] + ".npy")
    if path.is_file():
        return np.load(path)
    out = encoder.texts(texts)
    cache.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(f".{os.getpid()}.tmp")
    with part.open("wb") as f:
        np.save(f, out)
    part.replace(path)
    for old in cache.glob("*.npy"):
        if old != path:
            old.unlink(missing_ok=True)
    return out

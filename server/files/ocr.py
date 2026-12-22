"""OCR 适配（files.md 第 3 节；引擎按样本比较选定 RapidOCR 小模型，Q-239，比较见 lab/ocr-compare/）。

每个文件在单独的子进程中识别，结束即释放内存（引擎按输入尺寸缓存，连续识别时峰值内存会累积）；
执行者一次只跑一个任务，不会并发识别。读不准时返回 None，兜底链转下一步：
- 检测到的文字行高中位数不足 min_text_px 像素（字太小时整行漏检，置信度看不出来；样本中清晰图 29–50，
  低分辨率扫描件 17）。不按页面尺寸判断：只有几行字的宽条图片短边很小，字却清楚；
- 有一行置信度低于 min_score。
配置（环境变量）：OCR_ENGINE=rapidocr 启用；OCR_MIN_TEXT_PX（默认 24）、OCR_MIN_SCORE（默认 0.8）、
OCR_THREADS（默认 2）、OCR_TIMEOUT（秒，默认 120）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any


class RapidOcr:
    def __init__(self, min_text_px: float = 24, min_score: float = 0.8, threads: int = 2, timeout: float = 120):
        self.min_text_px, self.min_score, self.threads, self.timeout = min_text_px, min_score, threads, timeout

    def read(self, data: bytes, content_type: str) -> str | None:
        r = subprocess.run([sys.executable, "-m", "server.files.ocr", str(self.threads)],
                           input=data, capture_output=True, timeout=self.timeout)
        if r.returncode:
            raise RuntimeError(f"OCR 子进程失败：{r.stderr.decode(errors='replace')[-500:]}")
        out = json.loads(r.stdout.decode().strip().splitlines()[-1])
        if out.get("unreliable") or not out["lines"] or out["line_px"] < self.min_text_px:
            return None
        if min(score for _, score in out["lines"]) < self.min_score:
            return None
        return "\n".join(text for text, _ in out["lines"])

    __call__ = read


def from_env() -> RapidOcr | None:
    if os.environ.get("OCR_ENGINE", "").lower() != "rapidocr":
        return None
    return RapidOcr(float(os.environ.get("OCR_MIN_TEXT_PX", 24)), float(os.environ.get("OCR_MIN_SCORE", 0.8)),
                    int(os.environ.get("OCR_THREADS", 2)), float(os.environ.get("OCR_TIMEOUT", 120)))


def _child(threads: int) -> dict:
    import statistics

    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(sys.stdin.buffer.read(), np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return {"unreliable": "undecodable", "lines": []}
    h, w = img.shape[:2]
    from rapidocr import RapidOCR
    engine = RapidOCR(params={"EngineConfig.onnxruntime.intra_op_num_threads": threads,
                              "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                              "Global.text_score": 0.0})  # 不丢低置信度的行：由调用方按 min_score 判断
    r: Any = engine(img)  # 三步都开时返回合并结果
    heights = [float(max(p[1] for p in b) - min(p[1] for p in b)) for b in (r.boxes if r.boxes is not None else ())]
    return {"size": [w, h], "line_px": statistics.median(heights) if heights else 0.0,
            "lines": [[t, float(s)] for t, s in zip(r.txts or (), r.scores or ())]}


if __name__ == "__main__":
    print(json.dumps(_child(int(sys.argv[1])), ensure_ascii=False))

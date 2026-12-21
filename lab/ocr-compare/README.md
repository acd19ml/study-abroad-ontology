# OCR 引擎比较（Q-239）

试验性比较，不是项目的事实源。样本全部虚构（`make_samples.py` 生成；`scan_cn`、`scan_en` 为工单 07 第 3 段的旧样本，612×792 像素，相当于 72 dpi）。调研见 [OCR 引擎选型](../../docs/research/ocr-engine-options.md)。

```
uv run python lab/ocr-compare/make_samples.py
uv run python lab/ocr-compare/compare.py run tesseract        # 另有 rapidocr、rapidocr-2t、rapidocr-all、rapidocr-medium
uv run python lab/ocr-compare/compare.py deepseek             # 计费，结果缓存在 samples/*.deepseek.txt
uv run python lab/ocr-compare/compare.py report
```

## 结果（2026-12-21，Apple Silicon 开发机；没有在 2 核 4G 的 Linux 服务器上测）

| 引擎 | 关键项读对（按出现次数） | 平均字符错误率 | 单页耗时 | 峰值内存（连续 10 页） |
|---|---|---|---|---|
| tesseract 5（中文简体 + 英文） | 45/57 | 23.1% | 0.1–0.3 s | 120 MB |
| RapidOCR 3.10，PP-OCRv6 小模型 | 50/57 | 10.9% | 0.2–0.4 s；限 2 线程 0.3–0.9 s | 1.3 GB（单页 0.44–0.61 GB） |
| RapidOCR，中等模型 | 55/57 | 10.5% | 0.7–1.6 s | 2.3 GB |
| DeepSeek 看图（上限参照） | 57/57 | 0.2% | 2.3–3.8 s | —（约 ¥0.0015 一张） |

逐样本见 `results/report.md`。

- RapidOCR 小模型在约 150 dpi 的高清样本上全部读对，包括斜拍、模糊、光照不匀的照片；tesseract 在同一张斜拍照片上读错日期，在旧样本上把 7.5 读成 “7-5”。
- RapidOCR 读错都发生在低分辨率图上，且表现为整行漏检，没有读错的字。这些行检测阶段就没找到，所以置信度阈值调到 0 也找不回来。行置信度能标出 3 份有问题的页，标不出整行漏检的 scan_cn；分辨率是更可靠的信号。
- 中等模型的准确率更高，但峰值内存 2.3 GB，2 核 4G 的服务器（同机有 PostgreSQL、Web、worker）放不下。

## 结论（用户确认见 Q-239）

采用 RapidOCR 小模型（`server/files/ocr.py`）：每个文件在单独的子进程中识别，限 2 线程；图像短边不足 1000 像素或有一行置信度低于 0.8 时判为读不准，兜底链转下一步。雅思成绩单模板拒收 “7-5” 这类不合成绩单写法的分值，交大模型读。

缺失的验证：2 核 4G Linux 服务器上的耗时和内存，上线前在部署环境复测。

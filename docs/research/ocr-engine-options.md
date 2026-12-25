# OCR 引擎选型调研：境内、2 核 4G、无 GPU 的上传文件解析

- 日期：2026-12-21
- 目的：Q-239 决定不选 tesseract，要求按需求另找 OCR 方式。在虚构扫描样本上，tesseract 5（chi_sim+eng）有中文错字，还把成绩单上的 7.5 读成“7-5”。本文对照一手资料比较本地 OCR 引擎、境内云 OCR，以及“不用 OCR、直接交能看图的大模型”三条路，供用户选定。约束来自项目文档：服务器在境内，2 核 4G，无 GPU，内存要与 Web、worker、PostgreSQL 共用；数据不出境；兜底链是“文字层 → OCR → 能看图的大模型 → 顾问粘贴正文”；能看图的大模型只收成绩单和稿件图片（[P1](../design/architecture/overview.md) 第 53 行、9.3；[P2](../scenarios/first-scenario/questions.md) Q-239）。
- 性质：外部资料调研，不是本项目的事实源。文中标“推断”的是本文作者的判断，未经用户确认。
- 读取方式说明：GitHub 仓库许可证和发布日期来自 GitHub REST API（`gh api repos/<repo>`、`/releases`）。PyPI 版本、依赖和 wheel 体积来自 PyPI JSON API（`pypi.org/pypi/<包>/json`，取 cp312 manylinux x86_64 的 wheel）。网页经抓取工具读取，引文以原页面为准，个别可能有轻微出入。均为 2026-12-21 读取。本文没有安装或运行任何引擎，所有速度和精度数字都是官方在其硬件上测得的，不是本项目服务器上的实测。

## 来源

| 编号 | 来源 | 链接 | 读取情况 |
|---|---|---|---|
| S1 | PaddleOCR 仓库 README（v3.8.0，2026-12-03） | [github.com/PaddlePaddle/PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | 已读 |
| S2 | PaddleOCR 文档：PP-OCRv6 Introduction（v3.7.0） | [paddleocr.ai/v3.7.0/…/PP-OCRv6.html](https://www.paddleocr.ai/v3.7.0/en/version3.x/algorithm/PP-OCRv6/PP-OCRv6.html) | 已读（表格） |
| S3 | PaddleOCR 文档：PP-StructureV3 产线 | [paddleocr.ai/latest/…/PP-StructureV3.html](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PP-StructureV3.html) | 读了前 10 万字符（含模型耗时表） |
| S4 | PaddleOCR 文档：Installation | [paddleocr.ai/latest/…/installation.html](https://www.paddleocr.ai/latest/en/version3.x/installation.html) | 已读 |
| S5 | Hugging Face 模型卡：PaddlePaddle/PaddleOCR-VL-1.8 | [huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8) | 已读 |
| S6 | PaddleX 文档：PaddleOCR-VL 产线（3.4 版与 latest 版） | [3.4](https://paddlepaddle.github.io/PaddleX/3.4/pipeline_usage/tutorials/ocr_pipelines/PaddleOCR-VL.html)；[latest](https://paddlepaddle.github.io/PaddleX/latest/pipeline_usage/tutorials/ocr_pipelines/PaddleOCR-VL.html) | 已读（检索硬件相关段落） |
| S7 | RapidOCR 仓库 README | [github.com/RapidAI/RapidOCR](https://github.com/RapidAI/RapidOCR) | 已读 |
| S8 | RapidOCR 文档：安装；模型列表 | [安装](https://rapidai.github.io/RapidOCRDocs/main/install_usage/rapidocr/install/)；[模型列表](https://rapidai.github.io/RapidOCRDocs/main/model_list/) | 已读 |
| S9 | RapidOCR 源码：`python/rapidocr/utils/load_image.py`、`python/rapidocr/config.yaml`（main 分支） | [load_image.py](https://github.com/RapidAI/RapidOCR/blob/main/python/rapidocr/utils/load_image.py)；[config.yaml](https://github.com/RapidAI/RapidOCR/blob/main/python/rapidocr/config.yaml) | 已读（相关行） |
| S10 | EasyOCR 仓库 README | [github.com/JaidedAI/EasyOCR](https://github.com/JaidedAI/EasyOCR) | 已读 |
| S11 | docTR 仓库 README；源码 `doctr/datasets/vocabs.py` 与 `doctr/models/recognition/*/pytorch.py` | [README](https://github.com/mindee/doctr)；[vocabs.py](https://github.com/mindee/doctr/blob/main/doctr/datasets/vocabs.py)；[recognition](https://github.com/mindee/doctr/tree/main/doctr/models/recognition) | README 已读；源码只检索了词表与默认配置行 |
| S12 | Surya 仓库 README（v0.24.1） | [github.com/datalab-to/surya](https://github.com/datalab-to/surya) | 已读 |
| S13 | Tesseract 仓库（5.5.6，2026-12-19） | [github.com/tesseract-ocr/tesseract](https://github.com/tesseract-ocr/tesseract) | 只读了元数据 |
| S14 | Apple 开发者文档：RecognizeTextRequest；VNRecognizeTextRequest | [RecognizeTextRequest](https://developer.apple.com/documentation/vision/recognizetextrequest)；[VNRecognizeTextRequest](https://developer.apple.com/documentation/vision/vnrecognizetextrequest) | 只读了平台元数据（文档 JSON） |
| S15 | PyPI JSON API：paddleocr、paddlex、paddlepaddle、rapidocr、rapidocr-onnxruntime、rapid-table、onnxruntime、opencv-python-headless、easyocr、torch、python-doctr、onnxtr、surya-ocr、pytesseract | 例：[pypi.org/pypi/rapidocr/json](https://pypi.org/pypi/rapidocr/json)（其余同格式） | 已读 |
| S16 | PyTorch CPU wheel 索引 | [download.pytorch.org/whl/cpu/torch/](https://download.pytorch.org/whl/cpu/torch/) | 已读（取 torch 2.11.0+cpu 的体积） |
| S17 | 阿里云文字识别：产品计费 | [help.aliyun.com/zh/ocr/product-overview/product-billing/](https://help.aliyun.com/zh/ocr/product-overview/product-billing/) | 已读 |
| S18 | 阿里云文字识别：OCR 按量付费计费规则与阶梯价格 | [help.aliyun.com/document_detail/295347.html](https://help.aliyun.com/document_detail/295347.html) | 已读 |
| S19 | 阿里云文字识别：功能相关常见问题 | [help.aliyun.com/zh/ocr/support/faq-about-features](https://help.aliyun.com/zh/ocr/support/faq-about-features) | 已读 |
| S20 | 阿里云文字识别：云市场相关常见问题 | [help.aliyun.com/zh/ocr/support/faq-about-alibaba-cloud-marketplace](https://help.aliyun.com/zh/ocr/support/faq-about-alibaba-cloud-marketplace) | 已读 |
| S21 | 腾讯云文字识别：计费概述 | [cloud.tencent.com/document/product/866/17619](https://cloud.tencent.com/document/product/866/17619) | 已读 |
| S22 | 腾讯云文字识别服务条款（最近更新 2026-11-25） | [cloud.tencent.com/document/product/301/96890](https://cloud.tencent.com/document/product/301/96890) | 已读 |
| S23 | 百度智能云文字识别：免费额度与计费方式说明 | [ai.baidu.com/ai-doc/OCR/fk3h7xu7h](https://ai.baidu.com/ai-doc/OCR/fk3h7xu7h) | 已读 |
| S24 | 阿里云百炼：文字提取（Qwen-OCR） | [help.aliyun.com/zh/model-studio/qwen-vl-ocr](https://help.aliyun.com/zh/model-studio/qwen-vl-ocr) | 已读 |
| P1 | 本项目架构设计 | [docs/design/architecture/overview.md](../design/architecture/overview.md) | 项目文档 |
| P2 | 本项目访谈记录 Q-239 | [questions.md](../scenarios/first-scenario/questions.md) | 项目文档 |

**未能访问或未查到的来源**

- 百度智能云 OCR 的后付费单价页、数据留存条款：没有找到官方页面。S23 只给免费额度，并说明单价要看“产品价格”页。
- 腾讯云 OCR 专门的数据处理和安全协议正文：搜索只得到导航。本文改用 S22 服务条款。
- 阿里云百炼 qwen-vl-ocr / qwen3.5-ocr 的单价：S24 说单价要到控制台查看，模型列表页也没有给出。
- docTR 文档站的模型页（`mindee.github.io/doctr/using_doctr/using_models.html`）：抓到的是空页，改读源码（S11）。
- 各本地引擎在 2 核 CPU 上的耗时和峰值内存：官方都没有公布（见各节），需要在本项目实测。

---

## 1. 需求对照：OCR 在本项目里要做到什么

| 需求 | 出处 | 对选型的含义 |
|---|---|---|
| 境内；数据不出境；OCR 选本地就在服务器内，选云服务必须在境内 | P1 第 55 行 | 海外云 OCR 不考虑；境内云要看数据留存条款 |
| 2 核 4G，无 GPU，内存与 Web、worker、PostgreSQL 共用 | 任务说明（项目部署约束） | 排除依赖 GPU 的方案；模型和运行时越小越好 |
| 材料是扫描件和手机照片，中英混排，偶有表格，数字要准 | Q-239（P2） | 中文识别和数字识别要强，最好有表格能力；手机照片要处理方向 |
| 能看图的大模型只收成绩单和稿件图片 | P1 9.3 | 其他材料（简历、证书、实习证明）不能绕过 OCR 直接交大模型 |
| 量很小：每月几十到几百页，单顾问 | 任务说明 | 云服务的免费额度大概率够用；本地方案不需要考虑吞吐 |
| 新依赖越少越好；目前没装 Pillow、numpy | `pyproject.toml` | 依赖体积和传递依赖要计入成本 |

## 2. 本地引擎

### 2.1 PaddleOCR（PP-OCRv6 / PP-OCRv5，飞桨运行时）

- **是什么**：百度飞桨的 OCR 工具包，Apache-2.0（[S1](https://github.com/PaddlePaddle/PaddleOCR)）。最新版 v3.8.0，2026-12-03 发布（S16，GitHub releases）。v3.7.0（2026-06-11）引入 PP-OCRv6，README 称它用一个模型覆盖 “Chinese, English, Japanese, and 46 Latin-script languages”，分 tiny 1.5M、small 7.7M、medium 34.5M 三档参数量（[S1](https://github.com/PaddlePaddle/PaddleOCR)）。
- **中英文识别（官方自测）**：PP-OCRv6 文档给出内部评测集上的结果（[S2](https://www.paddleocr.ai/v3.7.0/en/version3.x/algorithm/PP-OCRv6/PP-OCRv6.html)）：

  | 模型 | 检测 Hmean 平均 % | 识别加权平均 % |
  |---|---|---|
  | PP-OCRv6_medium | 86.2 | 83.2 |
  | PP-OCRv6_small | 84.1 | 81.3 |
  | PP-OCRv6_tiny | 80.6 | 73.5 |
  | PP-OCRv5_server | 81.6 | 78.1 |
  | PP-OCRv5_mobile | 75.2 | 73.7 |

  文档称 medium 比 PP-OCRv5_server “+5.1% recognition accuracy and +4.6% detection Hmean”。评测分 Print-CN、Print-EN、手写等列；手写识别 medium 为中文 62.1、英文 67.8（[S2](https://www.paddleocr.ai/v3.7.0/en/version3.x/algorithm/PP-OCRv6/PP-OCRv6.html)）。文档没有专门讨论数字识别，只有一个 “Screen”（数码屏）列，medium 82.5、v5_server 68.1（S2）。这些都是飞桨团队的内部基准，不是第三方评测。
- **CPU 速度**：Intel Xeon 8350C，200 张图，含读图与前后处理，单位为秒/张，文档没有写线程数（[S2](https://www.paddleocr.ai/v3.7.0/en/version3.x/algorithm/PP-OCRv6/PP-OCRv6.html)）：

  | 后端 | v6_medium | v6_small | v6_tiny | v5_server | v5_mobile |
  |---|---|---|---|---|---|
  | PaddlePaddle | 2.05 | 0.79 | 0.32 | 2.04 | 0.80 |
  | OpenVINO | 1.40 | 0.59 | 0.20 | 7.30 | 0.78 |
  | ONNX Runtime | 3.31 | 0.61 | 0.22 | 6.36 | 0.61 |

- **内存**：官方没有公布内存占用（S2、S4 均未提及）。**未查到。**
- **安装体积与依赖**：`paddleocr` 3.8.0 本身 0.1 MB，依赖 `paddlex[ocr-core]`。推理框架 `paddlepaddle` 要另装：3.3.1 的 cp312 Linux wheel 是 194.8 MB，它自己还依赖 Pillow、protobuf、numpy 等（S15）。安装文档称基础 OCR “require no extra dependency groups”（[S4](https://www.paddleocr.ai/latest/en/version3.x/installation.html)），但飞桨 CPU 版的安装命令在另一页，本文没有读。是否需要 OpenCV 由 paddlex 的传递依赖决定，**本文未展开核对**。
- **表格/版式**：见 2.2 PP-StructureV3。
- **Python 接入**：`pip install paddleocr` 后在 Python 里调用 API 或用 CLI（[S4](https://www.paddleocr.ai/latest/en/version3.x/installation.html)），Python 3.9 及以上（S4、S15）。

### 2.2 PP-StructureV3（PaddleOCR 的文档解析产线）

- **能力**：把复杂 PDF 和图片转成 Markdown 或 JSON。产线包含版面、表格（分有线和无线表格结构、单元格检测）、公式、印章等 7 个模块或子产线，表格识别默认开启（[S1](https://github.com/PaddlePaddle/PaddleOCR)；[S3](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PP-StructureV3.html)）。
- **CPU 速度**：文档按模块给出 CPU 耗时（Intel Xeon Gold 6271C，FP32，8 线程，单位 ms，“常规 / 高性能模式”）：版面 PP-DocLayout_plus-L 634.62 / 378.32，表格结构 SLANeXt_wired – / 501.66，文字检测 PP-OCRv5_server_det 383.15，图像矫正 UVDoc – / 869.82（[S3](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PP-StructureV3.html)）。文档提醒 “Due to the large size of the default model in the pipeline, the inference speed may be slow”，建议关掉不需要的功能或换轻量模型（S3）。没有内存数字。
- **推断**：一页材料要依次跑多个模型，8 线程时就要秒级，在 2 核上会更慢；常驻内存也比单纯 OCR 大得多。本项目的表格只是“偶尔”，不值得为此常驻整条产线。

### 2.3 PaddleOCR-VL（0.9B 文档解析视觉语言模型）

- **能力**：当前版本 PaddleOCR-VL-1.8，模型卡标 1.0B 参数（识别模型 0.9B），Apache-2.0。OmniDocBench v1.6 综合 97.44，表格 TEDS 92.08（Wild-OmniDocBench）（[S5](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8)）。
- **CPU 可用性**：PaddleX 3.4 文档原文是“目前 PaddleOCR-VL 暂不支持 CPU 及 Arm 架构”（[S6 3.4](https://paddlepaddle.github.io/PaddleX/3.4/pipeline_usage/tutorials/ocr_pipelines/PaddleOCR-VL.html)）。latest 版文档已经删掉这句，`device` 参数可以填 `cpu`，但推荐的推理服务路径只提供 “受支持的 NVIDIA GPU” 用的 vLLM Docker 镜像（[S6 latest](https://paddlepaddle.github.io/PaddleX/latest/pipeline_usage/tutorials/ocr_pipelines/PaddleOCR-VL.html)）。模型卡的测试硬件是 A100 80GB，没有 CPU 或内存要求的说明。社区有 GGUF 量化版，官方没有列为支持的后端（[S5](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8)）。
- **推断**：在 2 核 4G、无 GPU 的机器上，1B 参数模型要与数据库共用内存，单页推理估计要几十秒甚至更久，官方也没有承诺 CPU 部署。不适合本项目。

### 2.4 RapidOCR（PP-OCR 模型的 ONNX Runtime 版）

- **是什么**：把 PaddleOCR 模型转成 ONNX 格式，用 ONNX Runtime 等引擎推理的工具包。原文是 “we innovatively converted the models in PaddleOCR into the highly compatible ONNX format”。代码 Apache-2.0，上游模型也按 Apache-2.0 分发（[S7](https://github.com/RapidAI/RapidOCR)）。最新版 v3.10.1，2026-12-08 发布，仓库 2026-12-20 仍有提交（S16）。
- **模型**：`rapidocr>=3.9.0` 默认用 PP-OCRv6 small 做检测和识别，方向分类用 PP-OCRv4 mobile。也可以切换到 PP-OCRv6 tiny/medium、PP-OCRv5 mobile/server、PP-OCRv4（[S8 模型列表](https://rapidai.github.io/RapidOCRDocs/main/model_list/)）。small/medium 支持 `ch, chinese_cht, en, japan, …`（S8）。识别精度就是 2.1 节 PP-OCRv6 表里对应档位的数字（模型相同；ONNX 转换是否有精度损失，**未查到官方数字**）。
- **CPU 速度**：RapidOCR 自己没有公布速度和内存数字（[S8 安装](https://rapidai.github.io/RapidOCRDocs/main/install_usage/rapidocr/install/)）。可以参考 PaddleOCR 用 ONNX Runtime 后端在 Xeon 8350C 上测的数字：v6_small 0.61 秒/张，v6_tiny 0.22 秒/张（[S2](https://www.paddleocr.ai/v3.7.0/en/version3.x/algorithm/PP-OCRv6/PP-OCRv6.html)）。
- **内存**：默认配置 `enable_cpu_mem_arena: false`，`arena_extend_strategy: "kSameAsRequested"`，都是控制 ONNX Runtime 内存增长的设置（[S9 config.yaml](https://github.com/RapidAI/RapidOCR/blob/main/python/rapidocr/config.yaml)）。没有官方峰值内存数字，**未查到**。
- **安装体积与依赖**：安装命令是 `pip install rapidocr onnxruntime`。从 2.0.6 起 onnxruntime 不再是依赖，要自己装（[S8 安装](https://rapidai.github.io/RapidOCRDocs/main/install_usage/rapidocr/install/)）。PyPI 上的数据（S15）：
  - `rapidocr` 3.10.1 wheel 27.3 MB（文档说内置 small 模型）
  - `onnxruntime` 1.32.0 是 27.8 MB
  - `opencv-python-headless` 5.1 约 58–64 MB
  - `rapidocr` 还依赖 Pillow、numpy、Shapely、pyclipper、PyYAML、omegaconf、requests、tqdm、colorlog、six

  不需要 torch 或 paddle。旧包 `rapidocr-onnxruntime` 停在 1.4.4（2025-01），要求 Python <3.13，依赖非 headless 的 opencv-python，不应再用（S15）。
- **输入**：可以接受 `str, np.ndarray, bytes, Path, Image.Image` 等，其中 bytes 直接解码；读图时做 EXIF 方向校正（`exif_transpose`）（[S9 load_image.py](https://github.com/RapidAI/RapidOCR/blob/main/python/rapidocr/utils/load_image.py)）。所以 PDF 里取出的嵌入 JPEG 字节可以直接传入，手机照片的 EXIF 旋转也会被处理。
- **表格/版式**：RapidOCR 本身只做文字检测、方向分类和识别。表格另有同一组织的 `rapid-table`（3.0.2，2026-04-23，Apache-2.0），它依赖 onnxruntime、非 headless 的 opencv-python 和 Pillow（S15）。
- **Python 接入**：`from rapidocr import RapidOCR` 后在进程内调用，Python >=3.8,<4（S8、S15）。

### 2.5 EasyOCR

- 支持 80 多种语言，“English is compatible with every language”，CPU 模式用 `gpu=False`。“All deep learning execution is based on Pytorch”（[S10](https://github.com/JaidedAI/EasyOCR)）。README 没有精度数字，也没有表格支持（S10）。
- **维护**：最新发布 v1.7.2，2024-09-24，说明只有 “Fix several compatibilities”（S10、S16）。仓库最近提交是 2026-11-13（S16），但两年多没有发布新版。
- **依赖**：torch、torchvision、opencv-python-headless、scipy、scikit-image、Pillow 等（S15）。PyPI 上 Linux 版 torch 2.16 的 wheel 是 547 MB，还会拉 nvidia-cublas 等 CUDA 包；从 PyTorch CPU 索引装，torch 2.11.0+cpu 约 190 MB（S15、[S16](https://download.pytorch.org/whl/cpu/torch/)）。
- 许可证 Apache-2.0；CPU 速度和内存**未查到**官方数字。

### 2.6 docTR（以及 ONNX 版 OnnxTR）

- **是什么**：Mindee 的文档 OCR 库，Apache-2.0，“powered by PyTorch”；有 `detect_tables=True` 表格重建和 KIE 预测器（[S11](https://github.com/mindee/doctr)）。最新 v1.2.0，2026-11-24（S16）。
- **中文**：词表文件里有 `simplified_chinese`，但 `multilingual` 词表的注释写着 “all the scripts of the vocabs above except Chinese, Japanese and Korean”。所有内置识别模型（crnn、master、parseq、sar、vitstr、viptr）的默认 `vocab` 都是 `VOCABS["french"]`（S11 源码）。**推断**：没有官方的中文预训练识别模型，要自己训练或用社区模型，不适合本项目。
- **依赖**：torch>=2.11、torchvision、opencv-python、scipy、h5py 等。ONNX 版 `onnxtr` 0.10.0 用 `onnxruntime` 加 opencv 运行，不需要 torch（S15）。

### 2.7 Surya

- **是什么**：做 OCR、版面与阅读顺序、表格（输出带 colspan/rowspan 的 HTML），支持 “90+ languages”。现在是一个 689M 参数的视觉语言模型，`surya-ocr` 包只是“a lightweight client”，推理交给 vLLM（NVIDIA GPU）、llama-server（llama.cpp，CPU/Apple Silicon）或 mlx_vlm.server。第一次运行要下载约 1.4 GB 权重（[S12](https://github.com/datalab-to/surya)）。最新 v0.24.1，2026-12-04（S16）。
- **许可证**：代码 Apache-2.0；权重用修改过的 OpenRAIL-M，“free for research, personal use, and startups under $5M in funding or revenue”，并且 “not for use that competes with the Datalab API”，更广的商业使用要另外取得许可（[S12](https://github.com/datalab-to/surya)）。
- **推断**：在 CPU 上要额外部署 llama.cpp 服务，再常驻一个 689M 参数的模型，4G 内存很紧，单页会很慢。权重许可证也给以后迁移到企业留下了约束。不适合本项目。

### 2.8 Tesseract（对照）

- Apache-2.0，最新 5.5.6，2026-12-19，维护活跃（S13、S16）。Python 通常经 `pytesseract` 调用，它依赖 Pillow；也可以用 `subprocess` 直接调 CLI（S15）。
- 本项目实测：在虚构扫描样本上，`chi_sim+eng` 有中文错字，成绩单上的 7.5 读成“7-5”（[P2](../scenarios/first-scenario/questions.md) Q-239）。用户已决定不选。

### 2.9 macOS Vision

- `VNRecognizeTextRequest` 支持 iOS 13、macOS 10.15 起的 Apple 平台；新的 `RecognizeTextRequest` 支持 macOS 15、iOS 18 起（[S14](https://developer.apple.com/documentation/vision/vnrecognizetextrequest)）。文档列出的平台都是 Apple 自家系统，没有 Linux。
- **推断**：只能在 Mac 开发机上用来对照或预标注，不能部署到 Linux 服务器。

## 3. 境内云 OCR

| 项目 | 阿里云文字识别 | 腾讯云文字识别 | 百度智能云文字识别 |
|---|---|---|---|
| 免费额度 | 识别类 API “每个API每月赠送200次免费调用”（[S17](https://help.aliyun.com/zh/ocr/product-overview/product-billing/)） | 通用文字识别等服务开通后每月 1,000 次，同一共享资源包的接口共用，当月有效（[S21](https://cloud.tencent.com/document/product/866/17619)） | 通用文字识别标准版、高精度版：个人认证 1,000 次/月，企业认证 2,000 次/月；高精度含位置版、表格文字识别 V2：500/1,000 次/月；失败调用也计次（[S23](https://ai.baidu.com/ai-doc/OCR/fk3h7xu7h)） |
| 超额单价（月调用量 1 万次以内档） | 通用文字识别基础版 0.0825 元/次；高精版 0.225 元/次（[S18](https://help.aliyun.com/document_detail/295347.html)） | 通用印刷体 0.15 元/次；高精度版 0.50 元/次；表格识别 V3 0.15 元/次（[S21](https://cloud.tencent.com/document/product/866/17619)） | **未查到**单价（S23 指向“产品价格”页） |
| 境内 | “OCR 服务目前仅支持华东 1（杭州）地域接入”，“暂不支持境外服务器”（[S19](https://help.aliyun.com/zh/ocr/support/faq-about-features)） | “本服务条款下腾讯云的数据处理地点为中华人民共和国境内”（[S22](https://cloud.tencent.com/document/product/301/96890) 第 6.5 条） | **未查到**官方条款 |
| 数据留存 | “阿里云文字识别承诺公共云服务不落盘，用户的原始图片和识别结果数据均不作保留，识别返回后立即释放。”体验改进计划要用户主动勾选（[S20](https://help.aliyun.com/zh/ocr/support/faq-about-alibaba-cloud-marketplace)）。注意：这段在“云市场相关常见问题”页，是否同样适用于官网直接开通的服务，页面没有明说 | “数据处理期限与您使用本服务的服务期限一致”，期限结束后停止使用或按指示删除；识别错误等问题数据可用于修复故障；部分功能可能把数据传给腾讯云或第三方大模型处理（[S22](https://cloud.tencent.com/document/product/301/96890) 第 6.4、6.5 条） | **未查到** |
| 私有化 | 印刷文字识别支持专有云、混合云私有化部署（需商务）；不提供离线 SDK（[S19](https://help.aliyun.com/zh/ocr/support/faq-about-features)） | 未查 | 未查 |
| 表格 | 有统一识别等接口（S17）；本文没有逐个核对表格接口 | 表格识别 V3（S21） | 表格文字识别 V2（S23） |
| 接入方式 | HTTP API，或官方 SDK | HTTP API，或官方 SDK | HTTP API，或官方 SDK |

- **按本项目用量推算（推断）**：每月几十到几百页。腾讯云每月 1,000 次、百度个人认证每月 1,000 次，基本可以覆盖；阿里云每个 API 每月 200 次，量多时可能超出，超出部分 0.0825–0.225 元/次，一个月几十元以内。
- **与数据约束的关系（推断）**：架构只要求云服务在境内（P1 第 55 行），对 OCR 收哪些图片没有像能看图的大模型那样设限。但 OCR 要读的恰恰是全部扫描件，包括简历、证书上的姓名和证件号，所以把原图发给第三方的范围比看图大模型更大。选云 OCR 前，要请用户确认这一点，再决定是否把它写入架构 9.3。三家的留存条款里，阿里云最明确（不落盘，但写在云市场 FAQ 里）；腾讯云写的是“与服务期限一致”，不是即时删除；百度没有查到。

### 3.1 境内大模型的专用 OCR 模型（补充）

- 阿里云百炼的 Qwen-OCR（`qwen3.5-ocr`、`qwen-vl-ocr`）是“专为文字提取设计”的视觉理解模型。`task` 可选 `text_recognition`、`table_parsing`（输出 HTML）、`key_information_extraction` 等；示例用华北 2（北京）地域；图片按每 32×32 像素 1 个 token 计费；开通后 90 天内赠送 100 万 token（仅北京地域）（[S24](https://help.aliyun.com/zh/model-studio/qwen-vl-ocr)）。单价**未查到**。
- **推断**：它属于“境内大模型官方 API”，但用途是看图。按架构 9.3 的现行规则，它和 DeepSeek 看图一样只能收成绩单和稿件，不能替代 OCR 读其他材料，除非用户修改这条规则。

## 4. 不用 OCR，非看图文件也直接交能看图的大模型

- 项目已有的事实：DeepSeek 看图在同一批虚构样本上逐字正确，约 ¥0.001 一张（任务说明；P2 Q-239）。
- **冲突**：架构 9.3 写明“发给能看图的大模型的图片只限成绩单和稿件”（[P1](../design/architecture/overview.md) 第 397 行），出口表也写着“能看图的大模型只收成绩单和稿件图片”（P1 第 53 行）。简历、获奖证书、实习证明若不经 OCR 直接送大模型，就违反这条规则。另外，大模型出口在发送前要“去掉身份证号等与任务无关的标识”（P1 9.3）。文本可以先去标识再发送，图片没法在发送前去标识，这正是看图只限两类材料的原因（推断）。
- **推断**：这条路在精度和成本上最好，但要改的是用户已确认的数据边界，不是技术选型。如果用户愿意放宽，要先在 `questions.md` 记录决定，改架构 9.3 和出口表，再改兜底链。不放宽的话，OCR 这一步就必须由本地引擎或境内云 OCR 承担。

## 5. 对照表

| 候选 | 中英文（官方） | CPU 速度（官方，非本机） | 内存 | 主要依赖与体积 | 许可证 | 最新发布 | 表格 | 适合本项目（推断） |
|---|---|---|---|---|---|---|---|---|
| RapidOCR + PP-OCRv6 small（ONNX Runtime） | 中英等，识别加权平均 81.3%（S2） | 0.61 s/张（Xeon 8350C，ORT 后端，S2） | 未查到 | rapidocr 27 MB + onnxruntime 28 MB + opencv-headless ~60 MB + Pillow、numpy、shapely 等；无 torch/paddle | Apache-2.0 | 3.10.1，2026-12-08 | 另装 rapid-table | **首选** |
| RapidOCR + PP-OCRv6 medium | 83.2%（S2） | 3.31 s/张（ORT，S2） | 未查到 | 同上（模型另下载） | Apache-2.0 | 同上 | 同上 | small 数字不准时的备选 |
| PaddleOCR + PP-OCRv6（飞桨） | 同上 | small 0.79 s/张（S2） | 未查到 | paddlepaddle 195 MB + paddlex 等 | Apache-2.0 | 3.8.0，2026-12-03 | PP-StructureV3 | 可用，但体积大，不如 RapidOCR 轻 |
| PP-StructureV3 | 同上 + 版面、表格 | 多模型串联，单模块数百 ms（8 线程，S3） | 未查到 | 同上 + 多个模型 | Apache-2.0 | 同上 | 有 | 太重 |
| PaddleOCR-VL-1.8 | OmniDocBench 97.44（S5） | 官方只给 GPU 数据；3.4 文档称不支持 CPU（S6） | 未查到 | 1B 参数 | Apache-2.0 | 2026-12-03 | 有 | 不适合 |
| EasyOCR | 80+ 语言，无精度数字 | 未查到 | 未查到 | torch（CPU 版约 190 MB）+ scipy、scikit-image 等 | Apache-2.0 | 1.7.2，2024-09-24 | 无 | 不推荐（停更、依赖重） |
| docTR / OnnxTR | 无官方中文识别模型 | 未查到 | 未查到 | torch 或 onnxruntime | Apache-2.0 | 1.2.0，2026-11-24 | 有 | 不适合（缺中文） |
| Surya | 90+ 语言 | CPU 要经 llama.cpp | 1.4 GB 权重 | 客户端 + 推理服务 | 代码 Apache-2.0；权重 OpenRAIL-M 修改版，有商用限制 | 0.24.1，2026-12-04 | 有 | 不适合 |
| Tesseract 5 | 本项目实测有错字、7.5→“7-5” | 未查 | 未查 | 系统包 | Apache-2.0 | 5.5.6，2026-12-19 | 无 | 已否决 |
| macOS Vision | — | — | — | 仅 Apple 平台 | 系统 API | — | — | 只能用于开发机 |
| 阿里云 OCR | 无公开精度数字 | 云端 | 不占本机 | HTTP | 商业服务 | — | 有 | 云方案中留存条款最明确 |
| 腾讯云 OCR | 无公开精度数字 | 云端 | 不占本机 | HTTP | 商业服务 | — | 有 | 免费额度最够用；留存期限为服务期 |
| 百度 OCR | 无公开精度数字 | 云端 | 不占本机 | HTTP | 商业服务 | — | 有 | 留存条款未查到 |
| 不用 OCR，直接看图 | 本项目实测逐字正确 | 云端 | 不占本机 | 已有 | — | — | — | 与架构 9.3 冲突，需用户改规则 |

## 6. 推荐（推断）

**首选：本地 RapidOCR 3.10，ONNX Runtime 引擎，默认 PP-OCRv6 small 模型。**

理由：

1. 它满足全部硬约束：在服务器内运行，数据不出机器，不碰架构 9.3 的看图边界，也不用向第三方发全部扫描件。
2. 模型是官方中英文识别最新一代。PP-OCRv6 small 的识别加权平均（81.3）高于 PP-OCRv5_server（78.1），在 Xeon 上 ONNX Runtime 每张约 0.6 秒（S2）。本项目每月几百页，2 核上慢几倍也够用。
3. 在本地方案里依赖最轻：不需要 torch 或 paddle，wheel 合计约 120–150 MB（S15）；同样的模型用飞桨运行时，光框架就 195 MB。
4. Apache-2.0，维护活跃（2026-12 仍在发布），以后迁移到企业没有许可证障碍。
5. 可以直接传入嵌入 JPEG 的 bytes，并自动做 EXIF 方向校正（S9），正好适合现在“PDF 扫描件只取嵌入 JPEG”和手机照片的情况。

需要装的（安装前按 Q-238 先问用户）：`rapidocr`、`onnxruntime`。传递依赖会带进 `opencv-python-headless`、`Pillow`、`numpy`、`shapely`、`pyclipper`、`omegaconf`、`PyYAML`、`requests`、`tqdm`、`colorlog`、`six`。Pillow 会因此成为间接依赖，以后用不用它来处理图片，另外再定。不装 `rapidocr-onnxruntime`，它是旧包。表格暂不装 `rapid-table`，因为它依赖非 headless 的 opencv-python，会和 headless 版冲突（S8 提醒两者不要同时装）。等表格确实成为问题时再评估。

**备选顺序**：

1. 如果 small 在样本上数字仍然不准，在 RapidOCR 内换 PP-OCRv6 medium（官方 ORT 3.31 秒/张，S2），代码不变，只改配置。
2. 如果本地都不达标，换境内云 OCR。按免费额度和条款，倾向腾讯云通用印刷体（每月 1,000 次免费，境内处理），或阿里云（不落盘的表述最明确）。前提是用户确认“全部扫描件原图可以发给境内云 OCR”，并写入架构 9.3。
3. 放宽 9.3、让非看图材料也直接交大模型，是数据边界的变更，不在本次选型范围内，只作为用户可选的决定列出。

另外建议：不管选哪个引擎，兜底链里“OCR 读出的字数够就采用”的判据都不足以拦下“7-5”这类数字错误（P2 Q-239 背景）。可以考虑给 OCR 结果加置信度阈值，RapidOCR 返回每行分数，默认 `text_score: 0.5`（S9）；或者对雅思分数等字段加格式校验，不通过就转下一步。这属于兜底链设计，要另外和用户讨论。

## 7. 建议的验证方式（只建议，不执行）

1. **样本**：只用虚构样本，不用真实学生材料。沿用工单 07 第 3 段的那批（含雅思成绩单、中文简历、获奖证书、实习证明）。补几类：手机斜拍或旋转的照片、低分辨率扫描件、带表格的成绩单、中英混排的证书。每份手工写出期望全文，作为参照。
2. **候选**：tesseract（基线）、RapidOCR + PP-OCRv6 small、RapidOCR + PP-OCRv6 medium。云 OCR 如要比较，用一家的免费额度调用同一批虚构样本，并先确认不会产生费用。DeepSeek 看图的结果作为上限参照。
3. **指标**：
   - 关键字段逐字正确率：雅思总分和小分、日期、学校名、姓名，“7.5”这类数字单独统计
   - 全文字符错误率
   - 单页耗时
   - 进程峰值 RSS（用 `/usr/bin/time -v` 或 `psutil` 量）
   - 首次加载耗时
4. **环境**：至少一轮在与生产相同的 2 核 4G 配置上跑，同时运行 PostgreSQL 和 Web，并把 ONNX Runtime 线程数限制为 2。官方数字都是多核 Xeon 上测的，不能直接套用。
5. **落盘**：在 `lab/` 下做一次性试验，结论回写 `questions.md`（Q-239）和架构设计中的 OCR 一行，由用户选定后再进工单。按 AGENTS.md，编码会话不读 `evals/golden/`，这个比较也不要用金标文件做样本。

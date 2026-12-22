# 官网信息样例（探针，用完即弃）

回答的问题：用一套与学校无关的做法，能不能把六个布局不同的项目的信息找全、归对（Q-266）。不调用大模型，不写库。

```
uv run python .scratch/release1-delivery/site-probe/probe.py   # 抓取、切段、归类，约 30 秒
uv run python .scratch/release1-delivery/site-probe/check.py   # 核对依据短句，生成 local-private/site-sample/index.html
```

`programmes.yaml` 是六个项目的入口和各校共用页，`classes.yaml` 是归类用的词，`sample.yaml` 是人工整理的样例。官网原文只在 `local-private/`。

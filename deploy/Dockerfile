# 生产镜像（docs/design/implementation/deployment.md 第 2 节）。由 deploy/build 调用，上下文是一个提交的内容。
FROM node:24-slim AS pages
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web ./
RUN npm run build

FROM nginx:1.29-alpine AS nginx
RUN apk add --no-cache openssl
COPY --from=pages /web/dist /usr/share/nginx/html
COPY deploy/nginx.conf.template /etc/nginx/semantic.conf.template
COPY deploy/nginx-start.sh /nginx-start.sh
CMD ["sh", "/nginx-start.sh"]

FROM python:3.12-slim AS app
# OCR 用的 OpenCV 需要这两个库
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.9.18 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 PYTHONUNBUFFERED=1 PATH=/app/.venv/bin:$PATH
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
# OCR 模型在构建时备好，运行时不下载
RUN python -c "from rapidocr import RapidOCR; RapidOCR()"
# 检索定义用的向量模型，由 scripts/build_encoder.py 在本机生成
COPY var/models/bge-small-zh-v1.5 ./models/bge-small-zh-v1.5
COPY server ./server
COPY config ./config
COPY migrations ./migrations
COPY model/expr.py ./model/expr.py
COPY scripts/accounts.py ./scripts/accounts.py
ARG APP_VERSION MODEL_VERSION
ENV APP_VERSION=$APP_VERSION MODEL_VERSION=$MODEL_VERSION EMBED_MODEL=/app/models/bge-small-zh-v1.5
RUN useradd --uid 1000 --create-home app && mkdir /data && chown app /data
USER app
CMD ["uvicorn", "server.main:app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--log-level", "warning"]

FROM postgres:16 AS backup
COPY --from=rclone/rclone:1.71 /usr/local/bin/rclone /usr/local/bin/rclone
COPY deploy/backup.sh deploy/restore.sh /
CMD ["bash", "/backup.sh", "daily"]

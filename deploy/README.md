# 部署操作

设计和理由见 [部署与运维](../docs/design/implementation/deployment.md)。除“构建”外，命令都在服务器的 `deploy/` 目录执行。

## 构建（本机）

```bash
deploy/build            # 从当前提交构建，输出到 var/release/；PLATFORM=linux/arm64 可改架构
```

得到 `semantic-<提交号>.tar.gz`（镜像）和 `deploy-<提交号>.tar.gz`（本目录的文件），传到服务器。

## 首次安装

```bash
tar -xzf deploy-<提交号>.tar.gz && cd deploy
docker load -i ../semantic-<提交号>.tar.gz
cp env.example .env && chmod 600 .env     # 填写各项
docker compose up -d
docker compose ps                          # web 应为 healthy
```

使用 `FILES_AT` 时，先建目录并执行 `chown 1000:1000 <目录>`，否则程序不能写入。

签发证书，域名须已指向这台服务器：

```bash
docker compose run --rm --entrypoint certbot certbot certonly --webroot -w /var/www/challenge -d <域名> -m <邮箱> --agree-tos --no-eff-email
docker compose restart nginx
```

建立账号，密码在终端输入：

```bash
docker compose exec web python -m scripts.accounts create <登录名> <角色[,角色]>
```

然后做一次备份（见下），再由顾问在项目知识库点“重新同步官网”。

## 发布新版本

```bash
docker compose exec backup bash /backup.sh           # 失败就停下
docker load -i ../semantic-<提交号>.tar.gz
# 把 .env 的 VERSION 改为新的提交号
docker compose up -d
docker compose ps && docker compose logs --tail 50 release web worker
```

`compose.yml` 有改动时，先用新的 `deploy-<提交号>.tar.gz` 覆盖。

## 退回上一版本

把 `.env` 的 `VERSION` 改回上一个提交号，执行 `docker compose up -d`。发布说明写明须恢复备份的，按“恢复”处理。

## 备份

```bash
docker compose exec backup bash /backup.sh           # 立即备份一次
docker compose exec backup cat /backup/last-success  # 最近一次成功的时间
```

`docker compose ps` 中 `backup` 显示 unhealthy，表示 26 小时内没有成功的备份。

生成 `BACKUP_KEY`：`docker compose run --rm backup rclone obscure '<加密密码>'`。

## 恢复

只恢复到空的数据库和空的目录。以恢复到新库 `restored` 为例：

```bash
docker compose exec db createdb -U apply_owner restored
docker compose run --rm -v /srv/restored-files:/restore \
  -e TARGET_DATABASE_URL=postgresql://apply_owner:<所有者密码>@db:5432/restored backup bash /restore.sh /backup/<备份目录>
```

从对象存储取回：`docker compose run --rm backup rclone copy sealed:<备份目录> /backup/<备份目录>`。

改用恢复的数据：

```bash
docker compose stop web worker
docker compose exec db psql -U apply_owner -d postgres -c 'ALTER DATABASE semantic RENAME TO semantic_old' -c 'ALTER DATABASE restored RENAME TO semantic'
# 把 .env 的 FILES_AT 改为 /srv/restored-files
docker compose up -d     # release 会标明环境并授权
```

确认无误后，再由管理者删除 `semantic_old` 和原来的目录。

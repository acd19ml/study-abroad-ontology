-- 外部页面快照的索引（server/page_store；官网采集用，模块设计 2.0 第 ③ 步，Q-251）：页面落在数据盘
-- DATA_DIR/site-snapshots/<scope，官网采集为学校编号>/<日期>/<网址哈希>-<内容哈希>.html，库中只记索引。
-- 运行层的观测数据，不经业务活动入口写入。内容不变的复用上次的文件；失败也记一条（没有文件）。
CREATE TABLE IF NOT EXISTS site_snapshot (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  url text NOT NULL,
  scope text NOT NULL,
  fetched_at timestamptz NOT NULL,
  outcome text NOT NULL CHECK (outcome IN ('ok', 'network', 'certificate', 'gone', 'verification', 'render')),
  detail text,
  sha256 text,
  path text
);
CREATE INDEX IF NOT EXISTS site_snapshot_url ON site_snapshot (url, id);
CREATE INDEX IF NOT EXISTS site_snapshot_scope ON site_snapshot (scope, fetched_at);

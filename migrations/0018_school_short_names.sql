-- 学校简称：按简称查找学校（Q-289、Q-290）；取值来自学校配置，同步时写入
ALTER TABLE school ADD COLUMN short_names text[];

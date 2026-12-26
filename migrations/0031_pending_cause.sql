-- 待核对项的原因类别：决定由谁处理（Q-329）。已有的行按当时写下的原因归类，认不出的留给顾问，与原来的显示一致；以后由产生它的一步写入。
ALTER TABLE pending_requirement_item ADD COLUMN cause text CHECK (cause IN ('unreadable', 'unclear', 'not_modeled'));
UPDATE pending_requirement_item SET cause = CASE
  WHEN reason LIKE '托福门槛按考试日期%' OR reason LIKE '官网按页数写篇幅%' OR reason LIKE '官网按语言或份数%'
    OR reason LIKE '官网语言资格有替代路径%' OR reason LIKE '官网按分支要求%' THEN 'not_modeled'
  WHEN reason LIKE '%待后台维护人员补充' OR reason LIKE '官网页面暂时取不到%' OR reason LIKE '官网页面证书%' OR reason LIKE '官网要求浏览器验证%'
    OR reason LIKE '%站点验证页%' OR reason LIKE '页面需浏览器渲染%' OR reason LIKE '页面抓取失败%' OR reason LIKE '解析规则%' OR reason LIKE '官网页面太长%'
    OR reason LIKE '页面不在%' OR reason LIKE '没找到%' OR reason LIKE '%没读出%' OR reason LIKE '招生页没有可读的%' THEN 'unreadable'
  ELSE 'unclear' END;
ALTER TABLE pending_requirement_item ALTER COLUMN cause SET NOT NULL;

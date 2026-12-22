// 从对话打开对象的页面（US-1805-AC1）：对象没有自己的页面时，到最近的、有页面的那个（如稿件版本 → 申请的稿件页）。
import { useEffect, useState } from "react";
import { Navigate, useSearchParams } from "react-router-dom";
import { Empty } from "antd";
import { get } from "../api";
import { useLabels } from "../model/labels";
import { PageLoading } from "./PageFrame";

const PAGES: Record<string, string> = { "obj.apply.student": "/students", "obj.apply.application": "/applications", "obj.apply.program": "/programs" };
const DRAFTS = ["obj.apply.ps_document", "obj.apply.ps_version", "obj.apply.ps_answer"];
const BACKGROUND = ["obj.apply.background_fact", "obj.apply.background_source_text"];

export function Open() {
  const [q] = useSearchParams();
  const said = q.get("type") ?? "", id = q.get("id") ?? "";
  const { elements } = useLabels();
  // 工具返回的类型是对象名称，页面带来的是编号
  const type = said.startsWith("obj.") ? said : Object.keys(elements).find((k) => k.startsWith("obj.") && elements[k].name === said) ?? said;
  const [home, setHome] = useState<{ 类型: string; id: string } | null | undefined>(undefined);
  useEffect(() => {
    get<{ 类型: string; id: string }>(`/api/instances/${encodeURIComponent(said)}/${encodeURIComponent(id)}/home?pages=${Object.keys(PAGES).join(",")}`)
      .then(setHome, () => setHome(null));
  }, [said, id]);
  if (home === undefined || (said && !said.startsWith("obj.") && !Object.keys(elements).length)) return <PageLoading />;
  const tab = DRAFTS.includes(type) ? "/ps" : BACKGROUND.includes(type) ? "/background" : "";
  return home && PAGES[home.类型] ? <Navigate to={`${PAGES[home.类型]}/${home.id}${tab}`} replace /> : <Empty description="没有找到对应的页面，对象可能已经不在了" />;
}

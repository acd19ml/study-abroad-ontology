// 界面微组件（B 类：读模型运行，不写业务内容）。名称和含义从 /api/model/labels 取，改名不用改页面（docs/ux/conventions.md 第 1 节）。
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { Alert, Tag, Tooltip } from "antd";
import createClient from "openapi-fetch";
import type { paths } from "../gen/api";

export const client = createClient<paths>({ baseUrl: "/api" });

type Labels = Record<string, Record<string, string>>;
const Ctx = createContext<Labels>({});

export function LabelsProvider({ children }: { children: ReactNode }) {
  const [labels, setLabels] = useState<Labels>({});
  useEffect(() => {
    client.GET("/model/labels").then(({ data }) => data && setLabels(data));
  }, []);
  return <Ctx.Provider value={labels}>{children}</Ctx.Provider>;
}

export function useLabel() {
  const labels = useContext(Ctx);
  return (k: string) => labels[k]?.name ?? k;
}

/** 成员或元素的名称；有含义的，悬停显示含义 */
export function Label({ k }: { k: string }) {
  const labels = useContext(Ctx);
  const e = labels[k];
  if (!e) return <span>{k}</span>;
  return e.meaning ? <Tooltip title={e.meaning}><span style={{ borderBottom: "1px dotted #aaa" }}>{e.name}</span></Tooltip> : <span>{e.name}</span>;
}

/** 取值编号显示为名称：k 是成员（如 <对象>.<成员>），v 是取值编号 */
export function Val({ k, v, tag, color }: { k: string; v?: string | null; tag?: boolean; color?: string }) {
  const name = useLabel();
  if (v == null || v === "") return <span style={{ color: "#999" }}>—</span>;
  const text = name(`${k}.${v}`);
  return tag ? <Tag color={color}>{text}</Tag> : <span>{text}</span>;
}

export type ViolationT = { element: string; kind: string; message: string };

/** 违反的规则：显示模型中的名称和说明 */
export function Violation({ v, onClose }: { v: ViolationT; onClose?: () => void }) {
  return <Alert type="warning" showIcon closable onClose={onClose} message={v.message} description={<code>{v.element}</code>} />;
}

/** 从页面打开问 AI，该页面的对象预设为焦点（US-1805-AC4）；object 为对象编号 */
export function AskAbout({ object, id }: { object: string; id: string }) {
  return <a href={`#/ask?focus=${object}:${id}`} style={{ fontSize: 14, fontWeight: "normal", marginLeft: 12 }}>问 AI</a>;
}

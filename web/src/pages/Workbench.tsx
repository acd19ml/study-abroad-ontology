import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Alert, Empty, List, Spin, Tag, Typography } from "antd";
import { api } from "../api";
import { ElementName } from "../model/labels";
import { ItemName } from "./ProgramDetail";

// 事项：提供方给出类别（对象的元素 ID）、来源记录、要求项、标题和站内入口（web.md 第 3 节）
type Item = { source: string; kind: string; record: string; item?: string; at?: string; title: string; link: string; note?: string | null };
type Data = { items: Item[]; missing_sources: string[] };

// 同一对象、同一类别的事项合成一行（如一个项目的多个待核对项），保留各来源记录
type Group = { kind: string; link: string; title: string; at?: string; items: Item[] };
function groups(items: Item[]): Group[] {
  const out = new Map<string, Group>();
  for (const x of items) {
    const k = `${x.source}|${x.kind}|${x.link}`;
    const g = out.get(k) ?? { kind: x.kind, link: x.link, title: x.title, at: x.at, items: [] };
    g.items.push(x);
    out.set(k, g);
  }
  return [...out.values()];
}

// 工作台：汇总各模块的事项（web.md 第 3 节）。
export function Workbench() {
  const [data, setData] = useState<Data | null>(null);
  useEffect(() => {
    api.GET("/api/workbench-items").then(({ data }) => setData((data as unknown as Data) ?? { items: [], missing_sources: [] }));
  }, []);
  if (!data) return <Spin />;
  return (
    <>
      <Typography.Title level={4} style={{ marginTop: 0 }}>工作台 <Typography.Text type="secondary" style={{ fontSize: 13 }}>{data.items.length} 项待处理</Typography.Text></Typography.Title>
      {data.missing_sources.length > 0 && (
        <Alert type="warning" showIcon message={`部分来源未取到：${data.missing_sources.join("、")}`} style={{ marginBottom: 16 }} />
      )}
      {data.items.length === 0 ? <Empty description="暂无待处理事项" /> : (
        <List bordered dataSource={groups(data.items)} renderItem={(g) => (
          <List.Item>
            <div style={{ display: "flex", gap: 12, alignItems: "baseline", width: "100%" }}>
              <Tag><ElementName id={g.kind} /></Tag>
              <Link to={g.link}>{g.title}</Link>
              <span style={{ flex: 1 }}>{g.items.map((x, i) => <span key={x.record}>{i > 0 && "、"}{x.item ? <ItemName item={x.item} /> : x.note}</span>)}</span>
              <Typography.Text type="secondary">{g.at?.slice(0, 10)}</Typography.Text>
            </div>
          </List.Item>
        )} />
      )}
    </>
  );
}

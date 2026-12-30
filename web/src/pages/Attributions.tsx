// 观测台：归因列表（US-1902-AC5）。影响大、次数多的在前；归入同类的算在一起。
import { useState } from "react";
import { Card, Empty, Table, Tabs, Tag, Typography } from "antd";
import { useGet } from "../data";
import { Notices, ObserveTabs, useTopic } from "./ObserveTabs";
import { PageFrame } from "./PageFrame";
import { Asking } from "./Questions";

export const STATES: Record<string, [string, string]> = { open: ["待归因", "orange"], settled: ["已归因", "blue"], fixed: ["已改正", "green"], invalid: ["反馈不成立", "default"] };
export type Named = { key: string; name: string; does?: string; means?: string };
type Item = { run_id: string; state: string; question: string | null; layer: string | null; drafted: string | null; impact: string | null; topic: string | null; exam: boolean; notes: string[]; times: number; missed?: { said: string } | null };
type List = { items: Item[]; counts: Record<string, number>; layers: Named[] };
export const IMPACT: Record<string, string> = { high: "高", medium: "中", low: "低" };

export function Attributions() {
  const topic = useTopic(), [show, setShow] = useState("open");
  const d = useGet<List>("/api/attributions"), layer = (k: string | null) => d?.layers.find((x) => x.key === k)?.name;
  return (
    <PageFrame title="观测台" subtitle="答错的回答，影响大、次数多的在前" tabs={<ObserveTabs at="attributions" />}>
      <Notices />
      <Card>
        <Tabs activeKey={show} onChange={setShow} items={[...Object.entries(STATES).map(([key, [name]]) => ({ key, label: `${name} ${d?.counts[key] ?? 0}` })), { key: "all", label: `全部 ${d?.items.length ?? 0}` }]} />
        <Table<Item> size="small" rowKey="run_id" loading={d === undefined} pagination={{ pageSize: 20, hideOnSinglePage: true }} dataSource={d?.items.filter((x) => show === "all" || x.state === show) ?? []} locale={{ emptyText: <Empty description="没有" /> }} columns={[
          { title: "提问", render: (_, x) => <><Asking a={x} />{x.notes.map((n) => <div key={n}><Typography.Text type="secondary">反馈：{n}</Typography.Text></div>)}</> },
          { title: "问题类型", width: 140, render: (_, x) => topic(x.topic) },
          { title: "次数", width: 60, dataIndex: "times" },
          { title: "影响", width: 60, render: (_, x) => (x.impact ? IMPACT[x.impact] : "—") },
          { title: "原因在哪一层", width: 180, render: (_, x) => (x.layer ? <>{layer(x.layer)}{x.missed && <div><Typography.Text type="secondary">{x.missed.said}</Typography.Text></div>}</> : x.drafted ? <><Tag color="purple">AI 初判</Tag>{layer(x.drafted)}</> : "—") },
          { title: "考题", width: 90, render: (_, x) => (x.exam ? "已确认" : x.state === "settled" ? "待确认" : "—") },
          { title: "状态", width: 100, render: (_, x) => <Tag color={STATES[x.state][1]}>{STATES[x.state][0]}</Tag> },
        ]} />
      </Card>
    </PageFrame>
  );
}

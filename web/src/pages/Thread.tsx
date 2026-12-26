// 观测台：整段对话，只读（US-1902-AC4、US-1901-AC11、AC13）。按提问先后；重新回答的一问列出每次运行。
import { Link, useParams } from "react-router-dom";
import { Card, Descriptions, Empty, Space, Tag, Typography } from "antd";
import Markdown from "react-markdown";
import { useGet } from "../data";
import { Tip } from "./ObserveTabs";
import { PageFrame, PageLoading } from "./PageFrame";
import { STATUS, yuan } from "./observe-labels";

type Message = { seq: number; question: string | null; focus: { 类型: string; id: string; 名称?: string }[] | null; status: string; answer: string | null; run_id: string | null; cost: number; tokens_in: number | null; cached: number | null; wrong: boolean; earlier: string[] };
type Whole = { messages: Message[]; meter: { input: number; cached: number; known: number; output: number; rounds: number } };
export const HIT = "输入 token 中命中缓存的比例，命中部分的单价较低";
export const share = (part?: number | null, all?: number | null) => (all ? `${Math.round(((part ?? 0) / all) * 100)}%` : "—");

export function Thread() {
  const { id } = useParams();
  const d = useGet<Whole>(`/api/runs/${id}/thread`);
  if (d === undefined) return <PageLoading />;
  if (d === null) return <Empty description="没有这段对话" />;
  return (
    <PageFrame title="整段对话" subtitle={<><Link to={`/observe/runs/${id}`}>返回这次运行</Link> · 只读 · 已隐去姓名和身份</>}>
      <Card size="small"><Descriptions size="small" column={4} items={[{ key: 1, label: "提问", children: `${d.messages.length} 问` }, { key: 2, label: <Tip t={HIT}>缓存命中率</Tip>, children: share(d.meter.cached, d.meter.known) },
        { key: 3, label: "输入 / 输出", children: `${d.meter.input.toLocaleString()} / ${d.meter.output.toLocaleString()} token` }, { key: 4, label: "费用", children: yuan(d.messages.reduce((n, m) => n + m.cost, 0)) }]} /></Card>
      {d.messages.map((m) => { const here = m.run_id === id || m.earlier.includes(id!); return (
        <Card key={m.seq} size="small" title={`第 ${m.seq} 问 · ${m.question ?? "（内容已到期删除）"}`} className={here ? "thread-here" : ""} extra={here ? <Tag color="blue">正在看</Tag> : m.run_id && <Link to={`/observe/runs/${m.run_id}`}>看这次运行</Link>}>
          <Space wrap><Typography.Text type="secondary">{m.focus?.length ? `当时的对象：${m.focus.map((f) => `${f.类型} · ${f.名称 ?? f.id.slice(0, 8)}`).join("、")} · ` : ""}缓存命中 {share(m.cached, m.tokens_in)} · {yuan(m.cost)}</Typography.Text>
            {m.wrong && <Tag color="orange">答错了</Tag>}{m.status !== "completed" && <Tag>{STATUS[m.status]?.[0] ?? m.status}</Tag>}
            {m.earlier.map((r, k) => <Link key={r} to={`/observe/runs/${r}`}>第 {k + 1} 次运行</Link>)}</Space>
          {m.answer && <div className="thread-answer"><Markdown skipHtml>{m.answer}</Markdown></div>}</Card>); })}
    </PageFrame>
  );
}

// 观测台：前后相似的两问（US-1907-AC4；observe.md 3.6）。列表并排显示两问的差别和各自的回答；看过前一问的详情后再选处理。
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Button, Card, Empty, Input, Radio, Space, Table, Tag, Typography } from "antd";
import { post, put } from "../api";
import { useGet } from "../data";
import { Only } from "../me";
import type { Asked } from "./Questions";

/** 摘要是一行文字，不显示 Markdown 的标记。 */
const plain = (text: string) => text.replace(/\*\*|`|^#+\s/gm, "").replace(/(^|\s)[-*]\s/g, "$1");
type Side = Asked & { answer: string | null };
export type Pair = Side & { handled: string | null; then: Side & { status: string } };
type Period = { since: string; until: string };
const WRONG = "回答有错", GONE = "（内容已到期删除）";
const CHOICES = [{ value: WRONG, label: "回答有错" }, { value: "没有数据", label: "缺数据" }, { value: "功能未上线", label: "缺功能" }, { value: "正常追问", label: "正常追问" }];

/** 去掉两头相同的部分，中间是差别。 */
export function differ(a: string, b: string): [string, string, string] {
  let i = 0, j = 0;
  while (i < Math.min(a.length, b.length) && a[i] === b[i]) i++;
  while (j < Math.min(a.length, b.length) - i && a[a.length - 1 - j] === b[b.length - 1 - j]) j++;
  return [a.slice(0, i), a.slice(i, a.length - j), a.slice(a.length - j)];
}

const One = ({ a, b, to }: { a: Side; b: Side; to: string }) => {
  const [head, own, tail] = differ(a.question ?? "", b.question ?? "");
  return <><Link to={to}>{a.question === null ? GONE : <>{head}{own && <mark>{own}</mark>}{tail}</>}</Link>
    <div className="repeat-answer"><Typography.Text type="secondary">{a.answer ? plain(a.answer) : "没有回答"}</Typography.Text></div></>;
};
const Handled = ({ v }: { v: string | null }) => <Tag color={v === null ? undefined : v === "正常追问" ? "green" : "orange"}>{v ?? "未处理"}</Tag>;

export function Repeated({ pairs, period: { since, until } }: { pairs: Pair[]; period: Period }) {
  const left = pairs.filter((p) => !p.handled).length;
  return (
    <Card title="前后两问相似的" extra={<Typography.Text type="secondary">{left ? `还有 ${left} 条没有处理。` : ""}相似不代表答错，点进前一问看过再处理</Typography.Text>}>
      <Table<Pair> size="small" rowKey="run_id" pagination={{ pageSize: 10, hideOnSinglePage: true }} locale={{ emptyText: <Empty description="没有" /> }}
        dataSource={[...pairs].sort((a, b) => Number(!!a.handled) - Number(!!b.handled))} columns={[
          { title: "前一问", render: (_, p) => <One a={p} b={p.then} to={`/observe/runs/${p.run_id}?repeat=1&since=${since}&until=${until}`} /> },
          { title: "后一问", render: (_, p) => <One a={p.then} b={p} to={`/observe/runs/${p.then.run_id}`} /> },
          { title: "处理", width: 110, render: (_, p) => <Handled v={p.handled} /> }]} />
    </Card>
  );
}

/** 运行详情中的处理：只在从这个列表点进来时显示。 */
export function RepeatCard({ run }: { run: string }) {
  const [url] = useSearchParams(), since = url.get("since"), until = url.get("until"), on = url.get("repeat") && since && until;
  const p = useGet<{ repeated: Pair[] }>(on ? `/api/questions?since=${since}&until=${until}` : null, { keep: true })?.repeated.find((x) => x.run_id === run);
  if (!p) return null;
  return (
    <Card size="small" title="后面又问了相似的" data-testid="repeat">
      <Space direction="vertical" style={{ width: "100%" }}>
        <div><One a={p.then} b={p} to={`/observe/runs/${p.then.run_id}`} /></div>
        {p.handled === WRONG ? <Typography.Text><Handled v={WRONG} />已加入归因</Typography.Text> : <Only permission="run:improve"><Handle key={run} p={p} /></Only>}
        <Link to={`/observe/questions?since=${since}&until=${until}`}>回到问题分析</Link>
      </Space>
    </Card>
  );
}

function Handle({ p }: { p: Pair }) {
  const [wrong, setWrong] = useState(false), [why, setWhy] = useState(""), [error, setError] = useState("");
  const done = ([ok, body]: [boolean, { detail?: string }]) => setError(ok ? "" : body.detail ?? "没有保存");
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Typography.Text>为什么又问一次？</Typography.Text>
      <Radio.Group optionType="button" value={wrong ? WRONG : p.handled} options={CHOICES} onChange={async (e) => {
        setWrong(e.target.value === WRONG);
        if (e.target.value !== WRONG) done(await put(`/api/runs/${p.run_id}/repeat`, { handling: e.target.value }));
      }} />
      {wrong && <Space.Compact block><Input aria-label="错在哪里" placeholder="错在哪里（必填）" value={why} onChange={(e) => setWhy(e.target.value)} />
        <Button disabled={!why.trim()} onClick={async () => done(await post(`/api/runs/${p.run_id}/evaluation`, { passed: false, note: why.trim() }))}>确定</Button></Space.Compact>}
      {error && <Typography.Text type="danger">{error}</Typography.Text>}
    </Space>
  );
}

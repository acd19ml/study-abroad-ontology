// 观测台：问题分析（US-1907）。按问题类型看提问数、耗时、费用和答不了的原因；可能没有解决的只作线索。不按提问人统计。
import { useState } from "react";
import dayjs from "dayjs";
import { Link } from "react-router-dom";
import { Card, DatePicker, Empty, Statistic, Table, Tooltip, Typography } from "antd";
import { useGet } from "../data";
import { useUrl } from "../url";
import { Notices, ObserveTabs, Tip, useTopic } from "./ObserveTabs";
import { PageFrame } from "./PageFrame";
import { took, when, yuan } from "./observe-labels";

type Topic = { topic: string | null; asked: number; ms: number | null; first_ms: number | null; cost: number | null; slow: number; costly: number; unanswered: number; wrong: number; limits: { ms: number; cost: number } };
export type Asked = { run_id: string; question: string | null; topic: string | null; at: string };
type Stats = { topics: Topic[]; unanswered: (Asked & { reason: string })[]; open: (Asked & { clue: string })[] };

const REASONS: [string, string][] = [["模型没有定义", "要补业务语义模型"], ["没有数据", "要补录资料"], ["功能未上线", "记为新需求"], ["没有权限", "一般是正常的"], ["查询故障", "要修系统"]];
const CLUE: Record<string, string> = { stopped: "中途停止", repeated: "10 分钟内又问了一次" };

export const Asking = ({ a }: { a: { run_id: string; question: string | null } }) => <Link to={`/observe/runs/${a.run_id}`}>{a.question ?? "（内容已到期删除）"}</Link>;

/** 有要留意的提问时数字标橙，停上去看原因。 */
const Mark = ({ n, t, children }: { n: number; t: string; children: React.ReactNode }) => (n ? <Tooltip title={`${n} 次${t}`}><span className="look">{children}</span></Tooltip> : <>{children}</>);

/** 默认看最近几天，时段放在网址里。 */
export function usePeriod(days: number) {
  const [{ since = dayjs().subtract(days - 1, "day").format("YYYY-MM-DD"), until = dayjs().format("YYYY-MM-DD") }, setUrl] = useUrl();
  return { since, until, picker: <DatePicker.RangePicker allowClear={false} value={[dayjs(since), dayjs(until)]} onChange={(_, s) => setUrl({ since: s[0], until: s[1] })} /> };
}

export function Questions() {
  const { since, until, picker } = usePeriod(30), topic = useTopic();
  const [reason, setReason] = useState<string | null>(null);
  const d = useGet<Stats>(`/api/questions?since=${since}&until=${until}`, { keep: true });
  const columns = [{ title: "提问", render: (_: unknown, a: Asked) => <Asking a={a} /> }, { title: "问题类型", width: 160, render: (_: unknown, a: Asked) => topic(a.topic) }, { title: "时间", width: 170, render: (_: unknown, a: Asked) => when(a.at) }];
  const key = (a: Asked) => a.run_id, none = { emptyText: <Empty description="没有" /> };
  return (
    <PageFrame title="观测台" subtitle="在问什么、哪里受阻。不按提问人统计" tabs={<ObserveTabs at="questions" />} actions={picker}>
      <Notices />
      <Card title="按问题类型">
        <Table<Topic> size="small" rowKey={(r) => r.topic ?? "none"} loading={d === undefined} pagination={false} dataSource={d?.topics ?? []} locale={none} columns={[
          { title: "问题类型", render: (_, r) => <Link to={`/observe?type=${r.topic ?? "none"}&since=${since}&until=${until}`}>{topic(r.topic)}</Link> },
          { title: "提问", width: 90, dataIndex: "asked" },
          { title: <Tip t="从开始执行到看到第一段回答，包括 AI 思考和查询的时间">等待首段</Tip>, width: 120, render: (_, r) => took(r.first_ms) },
          { title: "平均耗时", width: 120, render: (_, r) => <Mark n={r.slow} t={`超过 ${r.limits.ms / 1000} 秒`}>{took(r.ms)}</Mark> },
          { title: "平均费用", width: 120, render: (_, r) => <Mark n={r.costly} t={`超过 ¥${r.limits.cost}`}>{yuan(r.cost)}</Mark> },
          { title: "答不了", width: 90, render: (_, r) => <Mark n={r.unanswered} t="AI 答不了">{r.unanswered || "—"}</Mark> },
          { title: "答错了", width: 90, render: (_, r) => <Mark n={r.wrong} t="判为答错">{r.wrong || "—"}</Mark> },
        ]} />
        <Typography.Text type="secondary" style={{ display: "block", marginTop: 12 }}><i className="look-dot" /> 需要留意，鼠标停在数字上看原因</Typography.Text>
      </Card>
      <Card title="AI 答不了的" extra={<Typography.Text type="secondary">只答出一部分的不计</Typography.Text>}>
        <div className="reasons">{REASONS.map(([k, then]) => (
          <button key={k} type="button" aria-pressed={reason === k} className={reason === k ? "reason on" : "reason"} onClick={() => setReason(reason === k ? null : k)}>
            <Statistic title={k} value={d?.unanswered.filter((a) => a.reason === k).length ?? 0} /><Typography.Text type="secondary">{then}</Typography.Text></button>))}</div>
        <Table size="small" rowKey={key} pagination={{ pageSize: 10, hideOnSinglePage: true }} dataSource={d?.unanswered.filter((a) => !reason || a.reason === reason) ?? []} locale={none} columns={[...columns, { title: "原因", width: 140, dataIndex: "reason" }]} />
      </Card>
      <Card title="可能没有解决的" extra={<Typography.Text type="secondary">只是线索，不算答错</Typography.Text>}>
        <Table size="small" rowKey={(a) => a.run_id + a.clue} pagination={{ pageSize: 10, hideOnSinglePage: true }} dataSource={d?.open ?? []} locale={none} columns={[...columns, { title: "线索", width: 200, render: (_, a) => CLUE[a.clue] }]} />
      </Card>
    </PageFrame>
  );
}

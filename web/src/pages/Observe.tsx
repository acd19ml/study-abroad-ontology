// 观测台：运行列表（US-1901-AC2；Q-246、Q-247）。默认只看 AI 运行，业务操作在单独的标签；
// 合计由后端按全部符合筛选的运行算，不受列表条数限制。默认不显示是谁做的。
import dayjs from "dayjs";
import { Link } from "react-router-dom";
import { Card, DatePicker, Select, Space, Statistic, Switch, Table, Tabs, Tag, Typography } from "antd";
import { useGet } from "../data";
import { useUrl } from "../url";
import { ElementName, useLabels } from "../model/labels";
import { Notices, ObserveTabs, Tip, useTopic } from "./ObserveTabs";
import { PageFrame } from "./PageFrame";
import { KIND, STATUS, TASK, took, when, yuan } from "./observe-labels";

type Row = { id: string; kind: string; activity_id: string | null; actor: string | null; outcome: string; status: string | null;
  unsupported: number; model_version: string; started_at: string; duration_ms: number | null; cost: number; costly?: boolean; feedback: number;
  question: string | null; file_name?: string | null; expired_at?: string | null; hidden: boolean; hidden_at: string | null;
  topic?: string | null; first_ms?: number | null; checks?: string[] };

type Options = { model_versions: string[]; activities: string[]; types?: string[] };

type Calls = { task: string; model: string; calls: number; tokens_in: number; tokens_out: number; avg_ms: number; max_ms: number; cost: number; errors: number; retries: number };
type Summary = { runs: number; ai_runs: number; wrong: number; overreach: number; cost: number; calls: Calls[] };

const VIEWS = [
  { key: "ai", label: "AI 运行" }, { key: "wrong", label: "答错了" }, { key: "checked", label: "系统查出问题" }, { key: "overreach", label: "越界" },
  { key: "costly", label: "高费用" }, { key: "failed", label: "执行失败" }, { key: "other", label: "业务操作" },
];

export function Observe() {
  const [{ view = "ai", kind, activity, version, since, until, sort, type }, setUrl] = useUrl();
  const { elements } = useLabels(), topic = useTopic();
  const q = new URLSearchParams();
  q.set("view", view);
  if (kind) q.set("kind", kind);
  if (activity) q.set("activity", activity);
  if (version) q.set("model_version", version);
  if (since && until) { q.set("since", since); q.set("until", until); }
  if (sort) q.set("sort", sort);
  if (type) q.set("type", type);
  const found = useGet<{ runs: Row[]; options?: Options; summary?: Summary }>(`/api/runs?${q}`, { keep: true });
  const rows = found === undefined ? null : found?.runs ?? [];
  const options = found?.options ?? { model_versions: [], activities: [] };
  const sum = found?.summary;
  return (
    <PageFrame title="观测台" subtitle="每次运行的评价、费用和轨迹" tabs={<ObserveTabs at="runs" />}
      actions={<DatePicker.RangePicker defaultValue={since && until ? [dayjs(since), dayjs(until)] : undefined} onChange={(_, s) => setUrl({ since: s[0], until: s[1] })} />}>
      <Notices />
      <div className="kpis">
        {[["运行", sum?.runs, `其中 AI 运行 ${sum?.ai_runs ?? "—"}`], ["答错了", sum?.wrong, "顾问标出或抽查判出"], ["越界", sum?.overreach, "系统标出"],
          ["费用", yuan(sum?.cost), `平均每次 AI 运行 ${yuan(sum?.ai_runs ? sum.cost / sum.ai_runs : null)}`]]
          .map(([t, v, note]) => <Card key={t} size="small"><Statistic title={t} value={v ?? "—"} />
            <Typography.Text type="secondary">{note}</Typography.Text></Card>)}
      </div>
      <Typography.Text type="secondary">以上按当前筛选统计全部运行；下面的列表最多显示 200 次</Typography.Text>
      {sum && sum.calls.length > 0 && (
        <Card size="small" title="大模型调用（按任务和模型）">
          <Table<Calls> rowKey={(c) => `${c.task} ${c.model}`} size="small" pagination={false} dataSource={sum.calls} scroll={{ x: "max-content" }} columns={[
            { title: "任务", dataIndex: "task", render: (v) => TASK[v] ?? v }, { title: "模型", dataIndex: "model" }, { title: "调用次数", dataIndex: "calls" },
            { title: "输入 token", dataIndex: "tokens_in", render: (v) => v.toLocaleString() }, { title: "输出 token", dataIndex: "tokens_out", render: (v) => v.toLocaleString() },
            { title: "平均耗时", dataIndex: "avg_ms", render: took }, { title: "最长耗时", dataIndex: "max_ms", render: took }, { title: "费用", dataIndex: "cost", render: yuan },
            { title: "出错", dataIndex: "errors", render: (v) => (v ? <Tag color="red">{v}</Tag> : 0) }, { title: "重试", dataIndex: "retries" },
          ]} />
        </Card>
      )}
      <Card>
      <Tabs activeKey={view} onChange={(v) => setUrl({ view: v === "ai" ? null : v })} items={VIEWS.map((v) => ({ key: v.key, label: v.label }))} />
      <Space wrap style={{ marginBottom: 12 }}>
        <Select allowClear placeholder="类别" style={{ width: 140 }} value={kind} onChange={(v) => setUrl({ kind: v })}
          options={Object.entries(KIND).map(([value, label]) => ({ value, label }))} />
        <Select allowClear aria-label="问题类型" placeholder="问题类型" style={{ width: 170 }} value={type} onChange={(v) => setUrl({ type: v })}
          options={[...(options.types ?? []).map((value) => ({ value, label: topic(value) })), { value: "none", label: topic(null) }]} />
        <Select allowClear showSearch optionFilterProp="label" aria-label="业务活动" placeholder="业务活动" style={{ width: 180 }} value={activity} onChange={(v) => setUrl({ activity: v })}
          options={options.activities.map((x) => ({ value: x, label: elements[x]?.name ?? x }))} />
        <Select allowClear aria-label="模型版本" placeholder="模型版本" style={{ width: 200 }} value={version} onChange={(v) => setUrl({ version: v })}
          options={options.model_versions.map((x) => ({ value: x, label: x }))} />
        <span>按费用排序 <Switch size="small" checked={sort === "cost"} onChange={(on) => setUrl({ sort: on ? "cost" : null })} /></span>
      </Space>
      <Table<Row> rowKey="id" size="small" loading={rows === null} dataSource={rows ?? []} pagination={{ pageSize: 50 }} columns={[
        { title: "时间", dataIndex: "started_at", render: when, width: 160 },
        { title: "类别", dataIndex: "kind", render: (k) => KIND[k] ?? k, width: 80 },
        { title: "内容", render: (_, r) => <Link to={`/observe/runs/${r.id}`}>{r.question ?? (r.activity_id ? <ElementName id={r.activity_id} /> : r.file_name ?? (r.expired_at ? `${KIND[r.kind] ?? r.kind}（原文已到期删除）` : r.id.slice(0, 8)))}</Link> },
        { title: "状态", width: 90, render: (_, r) => { const [n, c] = STATUS[r.status ?? r.outcome ?? "generating"] ?? [r.status ?? r.outcome, "default"]; return <Tag color={c}>{n}</Tag>; } },
        { title: "问题类型", width: 120, render: (_, r) => (r.kind === "ask" ? topic(r.topic) : "—") },
        { title: <Tip t="从开始执行到看到第一段回答，包括 AI 思考和查询的时间">等待首段</Tip>, width: 90, render: (_, r) => took(r.first_ms) },
        { title: "发现的问题", width: 120, render: (_, r) => <Space size={4} wrap>{r.unsupported > 0 && <Tag color="red">越界 {r.unsupported}</Tag>}{r.feedback > 0 && <Tag color="orange">答错了</Tag>}
          {(r.checks ?? []).map((c) => <Tag key={c} color="orange">{c}</Tag>)}</Space> },
        { title: "费用", dataIndex: "cost", width: 90, render: (v, r) => <>{yuan(v)} {r.costly && <Tag color="orange">偏高</Tag>}</> },
        { title: "耗时", dataIndex: "duration_ms", width: 80, render: took },
        { title: "", width: 90, render: (_, r) => (r.hidden ? <Tag>已删除会话</Tag> : null) },
      ]} />
      </Card>
    </PageFrame>
  );
}

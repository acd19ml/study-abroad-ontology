// 观测台：运行列表（US-1901-AC2；Q-246、Q-247）。视图、筛选、按费用排序；默认不显示是谁做的。
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Card, DatePicker, Select, Space, Statistic, Switch, Table, Tabs, Tag, Typography } from "antd";
import { get } from "../api";
import { ElementName, useLabels } from "../model/labels";
import { PageFrame } from "./PageFrame";
import { KIND, STATUS, when, yuan } from "./observe-labels";

type Row = { id: string; kind: string; activity_id: string | null; actor: string | null; outcome: string; status: string | null;
  unsupported: number; model_version: string; started_at: string; duration_ms: number | null; cost: number; feedback: number;
  question: string | null; hidden: boolean; hidden_at: string | null };

type Options = { model_versions: string[]; activities: string[] };

const VIEWS = [
  { key: "", label: "全部" }, { key: "wrong", label: "答错了（归因在线下）" }, { key: "overreach", label: "越界" },
  { key: "costly", label: "高费用" }, { key: "failed", label: "执行失败" },
];

export function Observe() {
  const [view, setView] = useState("");
  const [kind, setKind] = useState<string | undefined>();
  const [range, setRange] = useState<[string, string] | null>(null);
  const [byCost, setByCost] = useState(false);
  const [activity, setActivity] = useState<string | undefined>();
  const [version, setVersion] = useState<string | undefined>();
  const [options, setOptions] = useState<Options>({ model_versions: [], activities: [] });
  const { elements } = useLabels();
  const [rows, setRows] = useState<Row[] | null>(null);
  useEffect(() => {
    const q = new URLSearchParams();
    if (view) q.set("view", view);
    if (kind) q.set("kind", kind);
    if (activity) q.set("activity", activity);
    if (version) q.set("model_version", version);
    if (range) { q.set("since", range[0]); q.set("until", range[1]); }
    if (byCost) q.set("sort", "cost");
    setRows(null);
    get<{ runs: Row[]; options?: Options }>(`/api/runs${q.size ? `?${q}` : ""}`).then((d) => { setRows(d?.runs ?? []); if (d?.options) setOptions(d.options); });
  }, [view, kind, activity, version, range, byCost]);
  const list = rows ?? [];
  const cost = list.reduce((n, r) => n + r.cost, 0);
  return (
    <PageFrame title="观测台" subtitle="每次运行的评价、费用和轨迹；答错的归因在线下进行，记在 evals/attribution/"
      actions={<DatePicker.RangePicker onChange={(_, s) => setRange(s[0] && s[1] ? [s[0], s[1]] : null)} />}>
      <div className="kpis">
        {[["运行", list.length, `问 AI ${list.filter((r) => r.kind === "ask").length}`], ["答错了", list.filter((r) => r.feedback).length, "顾问标出"],
          ["越界", list.filter((r) => r.unsupported).length, "系统标出"], ["费用", yuan(cost), `平均每次 ${yuan(list.length ? cost / list.length : 0)}`]]
          .map(([t, v, note]) => <Card key={t} size="small"><Statistic title={t} value={rows ? v : "—"} />
            <Typography.Text type="secondary">{note}</Typography.Text></Card>)}
      </div>
      <Typography.Text type="secondary">以上按下面的筛选统计，最多取最近 200 次运行</Typography.Text>
      <Card>
      <Tabs activeKey={view} onChange={setView} items={VIEWS.map((v) => ({ key: v.key, label: v.label }))} />
      <Space wrap style={{ marginBottom: 12 }}>
        <Select allowClear placeholder="类别" style={{ width: 140 }} value={kind} onChange={setKind}
          options={Object.entries(KIND).map(([value, label]) => ({ value, label }))} />
        <Select allowClear showSearch optionFilterProp="label" aria-label="业务活动" placeholder="业务活动" style={{ width: 180 }} value={activity} onChange={setActivity}
          options={options.activities.map((x) => ({ value: x, label: elements[x]?.name ?? x }))} />
        <Select allowClear aria-label="模型版本" placeholder="模型版本" style={{ width: 200 }} value={version} onChange={setVersion}
          options={options.model_versions.map((x) => ({ value: x, label: x }))} />
        <span>按费用排序 <Switch size="small" checked={byCost} onChange={setByCost} /></span>
      </Space>
      <Table<Row> rowKey="id" size="small" loading={rows === null} dataSource={rows ?? []} pagination={{ pageSize: 50 }} columns={[
        { title: "时间", dataIndex: "started_at", render: when, width: 170 },
        { title: "类别", dataIndex: "kind", render: (k) => KIND[k] ?? k, width: 90 },
        { title: "内容", render: (_, r) => <Link to={`/observe/runs/${r.id}`}>{r.question ?? (r.activity_id ? <ElementName id={r.activity_id} /> : r.id.slice(0, 8))}</Link> },
        { title: "状态", width: 90, render: (_, r) => { const [n, c] = STATUS[r.status ?? r.outcome] ?? [r.status ?? r.outcome, "default"]; return <Tag color={c}>{n}</Tag>; } },
        { title: "越界", dataIndex: "unsupported", width: 60, render: (v) => (v ? <Tag color="red">{v}</Tag> : null) },
        { title: "费用", dataIndex: "cost", width: 90, render: yuan },
        { title: "耗时", dataIndex: "duration_ms", width: 110, render: (v) => (v == null ? "—" : `${v} ms`) },
        { title: "反馈", dataIndex: "feedback", width: 60, render: (v) => (v ? <Tag color="orange">答错了 {v}</Tag> : null) },
        { title: "标记", width: 100, render: (_, r) => (r.hidden ? <Tag>已删除会话</Tag> : null) },
      ]} />
      </Card>
    </PageFrame>
  );
}

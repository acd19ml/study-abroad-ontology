// 学生的“概览”和“文书”标签（画板 2 学生详情中发布 1 能用的部分）：概览只汇总，处理都在其他标签和申请页。
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Card, Empty, Statistic, Table, Tag, Typography } from "antd";
import { get } from "../api";
import { ElementName, MemberValue } from "../model/labels";
import { APP, type Application } from "./ApplicationDetail";
import type { Active } from "./Workbench";
import { STATUS_COLOR, STEPS, type Next } from "./steps";
import { studentPath } from "./StudentTabs";

const FACT = "obj.apply.background_fact";
type Ps = { next: Next | null; versions: { version_no: number; status: string }[] };
type Doc = { app: Application; ps: Ps | null };

const useApplications = (studentId: string) => {
  const [apps, setApps] = useState<Application[] | null>(null);
  useEffect(() => { get<{ applications: Application[] }>(`/api/applications?student=${studentId}`).then((x) => setApps(x?.applications ?? [])); }, [studentId]);
  return apps;
};

export function StudentOverview({ studentId, facts, drafts }: { studentId: string; facts: { category: string; facts: unknown[] }[]; drafts: number }) {
  const apps = useApplications(studentId);
  const [active, setActive] = useState<Active[]>([]);
  useEffect(() => { get<{ applications: Active[] }>("/api/active-applications").then((x) => setActive((x?.applications ?? []).filter((a) => a.student_id === studentId))); }, [studentId]);
  const by = new Map<string, number>();
  for (const a of apps ?? []) by.set(a.status, (by.get(a.status) ?? 0) + 1);
  const due = active.filter((a) => a.days_left != null && a.days_left >= 0).sort((a, b) => a.days_left! - b.days_left!)[0];
  const note = (x: React.ReactNode) => <Typography.Text type="secondary">{x}</Typography.Text>;
  return <>
    <div className="kpis">
      <Card size="small"><Statistic title={<ElementName id={APP} />} value={apps?.length ?? "—"} />
        {note([...by].map(([s, n], i) => <span key={s}>{i > 0 && " · "}<MemberValue object={APP} member="status" value={s} /> {n}</span>))}</Card>
      <Card size="small"><Statistic title="最近截止" value={due ? `${due.days_left} 天` : "—"} />{note(due ? `${due.school_name} ${due.program_name}` : "没有还开放的目标批次")}</Card>
      <Card size="small"><Statistic title={<ElementName id={FACT} />} value={facts.reduce((n, g) => n + g.facts.length, 0)} />
        {drafts ? <Link to={studentPath(studentId, "background")}>{drafts} 份草稿待确认</Link> : note("没有待确认的草稿")}</Card>
    </div>
    <Card title="进行中的申请" extra={<Link to={studentPath(studentId, "applications")}>全部申请</Link>}>
      <Table<Active> size="small" rowKey="id" pagination={false} dataSource={active} locale={{ emptyText: <Empty description="没有进行中的申请" /> }} columns={[
        { title: "项目", render: (_, a) => <Link to={a.link}>{a.school_name} · {a.program_name}</Link> },
        { title: "PS 当前版本", render: (_, a) => <Draft v={a.draft} /> },
        { title: "下一步（只是建议）", render: (_, a) => <Link to={STEPS[a.next.step][1](a)}>{STEPS[a.next.step][0](a.next.count)}</Link> },
        { title: "目标批次截止", render: (_, a) => a.target_round?.closes_on ?? "—" },
      ]} />
    </Card>
    <Card title={<ElementName id={FACT} />} extra={<Link to={studentPath(studentId, "background")}>查看和录入</Link>}>
      {facts.map((g) => <div key={g.category} style={{ display: "flex", justifyContent: "space-between", padding: "6px 0" }}>
        <MemberValue object={FACT} member="category" value={g.category} />{note(g.facts.length)}</div>)}
      {facts.length === 0 && <Empty description="还没有背景事实" />}
    </Card>
  </>;
}

function Draft({ v }: { v?: { version_no: number; status: string } | null }) {
  return v ? <Tag color={STATUS_COLOR[v.status]}>第 {v.version_no} 稿 · <MemberValue object="obj.apply.ps_version" member="status" value={v.status} /></Tag> : <Tag>还没有稿件</Tag>;
}

/** 文书：发布 1 只有 PS，每个申请一篇。 */
export function StudentDocuments({ studentId }: { studentId: string }) {
  const apps = useApplications(studentId);
  const [docs, setDocs] = useState<Doc[] | null>(null);
  useEffect(() => {
    let live = true;
    if (apps) Promise.all(apps.map(async (app) => ({ app, ps: await get<Ps>(`/api/applications/${app.id}/ps`) }))).then((x) => { if (live) setDocs(x); });
    return () => { live = false; };
  }, [apps]);
  return (
    <Card title="PS 稿件">
      <Table<Doc> size="small" rowKey={(x) => x.app.id} loading={!docs} pagination={false} dataSource={docs ?? []} locale={{ emptyText: <Empty description="还没有申请" /> }} columns={[
        { title: "项目", render: (_, x) => <Link to={`/applications/${x.app.id}`}>{x.app.school_name} · {x.app.program_name}</Link> },
        { title: "当前版本", render: (_, x) => <Draft v={x.ps?.versions[0]} /> },
        { title: "下一步（只是建议）", render: (_, x) => x.ps?.next ? STEPS[x.ps.next.step][0](x.ps.next.count) : "—" },
        { title: "", align: "right", render: (_, x) => <Link to={`/applications/${x.app.id}/ps`}>打开稿件</Link> },
      ]} />
    </Card>
  );
}

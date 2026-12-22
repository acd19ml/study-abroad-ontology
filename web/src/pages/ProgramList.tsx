// P5 项目知识库列表（设计稿“R1 · 项目知识库列表”；列与排序 Q-229）：按国家或地区、学校分组，按待核对项数排在前。
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Alert, Card, Empty, Input, Space, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { api, post } from "../api";
import { ElementName, MemberLabel } from "../model/labels";
import { ActivityButton, RejectionNote, type Availability, type Rejected } from "../model/actions";
import { TaskProgress } from "./TaskProgress";
import { PageFrame, PageLoading } from "./PageFrame";

export type ProgramRow = { id: string; program_name: string; program_name_en?: string | null; season: string | null; next_deadline: string | null; all_closed: boolean; pending: number };
type School = { school_name: string; programs: ProgramRow[] };
export type ListData = { groups: { region: string; schools: School[] }[]; actions: Record<string, Availability> };

const PROGRAM = "obj.apply.program";
const REQ = "obj.apply.program_requirement";
const ROUND = "obj.apply.application_round";
const RESYNC = "act.apply.request_resync";

/** brief：右栏里只列名称和待核对项数。 */
export function ProgramTable({ rows, brief = false }: { rows: ProgramRow[]; brief?: boolean }) {
  return (
    <Table<ProgramRow> size="small" rowKey="id" pagination={false} dataSource={rows} columns={([
      { title: <MemberLabel object={PROGRAM} member="program_name" />, key: "name",
        render: (_, p) => <Link to={`/programs/${p.id}`}>{p.program_name}</Link> },
      { title: <MemberLabel object={REQ} member="season" />, dataIndex: "season", width: 110, render: (v) => v ?? "—" },
      { title: <MemberLabel object={ROUND} member="closes_on" />, key: "deadline", width: 140,
        render: (_, p) => p.next_deadline ?? (p.all_closed ? <Tag>已全部截止</Tag> : "—") },
      { title: <ElementName id="obj.apply.pending_requirement_item" />, key: "pending", dataIndex: "pending", width: 100,
        render: (n: number) => (n > 0 ? <Tag color="orange">{n}</Tag> : <span>{n}</span>) },
    ] as ColumnsType<ProgramRow>).filter((c) => !brief || c.key === "name" || c.key === "pending")} />
  );
}

export function ProgramList() {
  const [data, setData] = useState<ListData | null>(null);
  const [q, setQ] = useState("");
  const [at, setAt] = useState({ region: "", school: "" });  // 左栏选中的国家或地区、学校；空为全部
  const [tasks, setTasks] = useState<string[]>([]);
  const [rejected, setRejected] = useState<Rejected | null>(null);
  const load = () => api.GET("/api/programs").then(({ data }) => setData(data as unknown as ListData));
  useEffect(() => { load(); }, []);

  const groups = useMemo(() => (data?.groups ?? []).filter((g) => !at.region || g.region === at.region).map((g) => ({
    ...g,
    schools: g.schools.filter((s) => !at.school || s.school_name === at.school).map((s) => ({ ...s, programs: s.programs.filter((p) => !q || `${s.school_name}${p.program_name}${p.program_name_en ?? ""}`.toLowerCase().includes(q.toLowerCase())) }))
      .filter((s) => s.programs.length > 0),
  })).filter((g) => g.schools.length > 0), [data, q, at]);

  const resync = async () => {
    setRejected(null);
    const [ok, r] = await post<Rejected & { tasks?: string[] }>("/api/programs/resync");
    if (!ok) setRejected(r);
    else setTasks(r.tasks ?? []);
  };

  if (!data) return <PageLoading />;
  const count = data.groups.reduce((n, g) => n + g.schools.reduce((m, s) => m + s.programs.length, 0), 0);
  const schools = data.groups.flatMap((g) => g.schools);
  const size = (xs: School[]) => xs.reduce((n, x) => n + x.programs.length, 0);
  const row = (region: string, school: string, name: string, n: number) => (
    <button type="button" key={`${region}/${school}`} aria-pressed={at.region === region && at.school === school} onClick={() => setAt({ region, school })}
      className={`nav-row${school ? " nav-sub" : ""}${at.region === region && at.school === school ? " nav-on" : ""}`}>
      <span>{name}</span><Typography.Text type="secondary">{n}</Typography.Text></button>);
  return (
    <PageFrame title="项目知识库" subtitle={`${count} 个项目 · ${data.groups.length} 个国家或地区 · ${schools.length} 所学校 · 每月自动同步`}
      actions={<><Input.Search allowClear placeholder="搜索学校或项目" onChange={(e) => setQ(e.target.value)} style={{ width: 220 }} />
        <ActivityButton id={RESYNC} actions={data.actions} onClick={resync} /></>}>
      {(rejected || tasks.length > 0) && (
        <div data-testid="sync-progress" style={{ marginBottom: 16 }}>
          <RejectionNote r={rejected} />
          {tasks.map((t) => <TaskProgress key={t} id={t} onDone={load} />)}
          {tasks.length > 0 && <Alert type="info" showIcon message="同步在后台按学校、按项目分批执行，可能要几分钟；稍后刷新本页查看结果。" />}
        </div>)}
      <div className="programs">
        <nav className="programs-nav" aria-label="按国家或地区、学校">
          <Card size="small" title="国家或地区">
            {row("", "", "全部", count)}
            {data.groups.map((g) => [row(g.region, "", g.region, size(g.schools)), ...g.schools.map((x) => row(g.region, x.school_name, x.school_name, x.programs.length))])}
          </Card>
        </nav>
        <div className="programs-list" data-testid="programs">
          {groups.length === 0 ? <Card><Empty description={count === 0 ? "还没有项目" : "没有匹配的项目"} /></Card> : (
            <Space direction="vertical" size="middle" style={{ width: "100%" }}>{groups.map((g) => (
              <Card key={g.region} title={`${g.region} · ${size(g.schools)} 个项目`}>
                {g.schools.map((x) => (
                  <div key={x.school_name} style={{ marginBottom: 16 }}>
                    <Typography.Text strong>{x.school_name}</Typography.Text>{" "}
                    <Typography.Text type="secondary">{x.programs.length} 个项目</Typography.Text>
                    <ProgramTable rows={x.programs} />
                  </div>
                ))}
              </Card>))}</Space>)}
        </div>
      </div>
    </PageFrame>
  );
}

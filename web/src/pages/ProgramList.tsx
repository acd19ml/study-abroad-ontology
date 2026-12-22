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

export type ProgramRow = { id: string; program_name: string; program_name_en?: string | null; college?: string | null; season: string | null; next_deadline: string | null; all_closed: boolean; pending: number };
type School = { school_name: string; programs: ProgramRow[] };
export type ListData = { groups: { region: string; schools: School[] }[]; actions: Record<string, Availability> };

const PROGRAM = "obj.apply.program";
const REQ = "obj.apply.program_requirement";
const ROUND = "obj.apply.application_round";
const RESYNC = "act.apply.request_resync";

const NONE = "没写学院";
const college = (p: ProgramRow) => p.college || NONE;
/** 按学院归组：名称按拼音排，没写学院的放最后；组内保持原来的顺序（待核对多的在前）。 */
function byCollege(rows: ProgramRow[]): [string, ProgramRow[]][] {
  const m = new Map<string, ProgramRow[]>();
  for (const p of rows) m.set(college(p), [...(m.get(college(p)) ?? []), p]);
  return [...m].sort(([a], [b]) => Number(a === NONE) - Number(b === NONE) || a.localeCompare(b, "zh-Hans-CN"));
}
type Line = ProgramRow & { heading?: number };  // heading：学院标题行，值为项目数

/** brief：右栏里只列名称和待核对项数。 */
export function ProgramTable({ rows, brief = false }: { rows: ProgramRow[]; brief?: boolean }) {
  const groups = byCollege(rows);
  const plain = brief || (groups.length === 1 && groups[0][0] === NONE);
  const lines: Line[] = plain ? rows : groups.flatMap(([name, xs]) => [{ ...xs[0], id: `college/${name}`, program_name: name, heading: xs.length }, ...xs]);
  const rest = (p: Line) => ({ colSpan: p.heading ? 0 : 1 });
  return (
    <Table<Line> size="small" rowKey="id" pagination={false} dataSource={lines} rowClassName={(p) => (p.heading ? "college-row" : "")} columns={([
      { title: <MemberLabel object={PROGRAM} member="program_name" />, key: "name", onCell: (p) => ({ colSpan: p.heading && !brief ? 4 : 1 }),
        render: (_, p) => (p.heading ? <>{p.program_name} <Typography.Text type="secondary">{p.heading}</Typography.Text></>
          : <Link to={`/programs/${p.id}`}>{p.program_name}</Link>) },
      { title: <MemberLabel object={REQ} member="season" />, dataIndex: "season", width: 110, onCell: rest, render: (v) => v ?? "—" },
      { title: <MemberLabel object={ROUND} member="closes_on" />, key: "deadline", width: 140, onCell: rest,
        render: (_, p) => p.next_deadline ?? (p.all_closed ? <Tag>已全部截止</Tag> : "—") },
      { title: <ElementName id="obj.apply.pending_requirement_item" />, key: "pending", dataIndex: "pending", width: 100, onCell: rest,
        render: (n: number) => (n > 0 ? <Tag color="orange">{n}</Tag> : <span>{n}</span>) },
    ] as ColumnsType<Line>).filter((c) => !brief || c.key === "name" || c.key === "pending")} />
  );
}

export function ProgramList() {
  const [data, setData] = useState<ListData | null>(null);
  const [q, setQ] = useState("");
  const [at, setAt] = useState({ region: "", school: "", college: "" });  // 左栏选中的国家或地区、学校、学院；空为全部
  const [tasks, setTasks] = useState<string[]>([]);
  const [rejected, setRejected] = useState<Rejected | null>(null);
  const load = () => api.GET("/api/programs").then(({ data }) => setData(data as unknown as ListData));
  useEffect(() => { load(); }, []);

  const groups = useMemo(() => (data?.groups ?? []).filter((g) => !at.region || g.region === at.region).map((g) => ({
    ...g,
    schools: g.schools.filter((s) => !at.school || s.school_name === at.school).map((s) => ({ ...s, programs: s.programs.filter((p) => (!at.college || college(p) === at.college) && (!q || `${s.school_name}${p.program_name}${p.program_name_en ?? ""}${p.college ?? ""}`.toLowerCase().includes(q.toLowerCase()))) }))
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
  const row = (to: Partial<typeof at>, name: string, n: number) => {
    const next = { region: "", school: "", college: "", ...to };
    const on = at.region === next.region && at.school === next.school && at.college === next.college;
    return (
      <button type="button" key={Object.values(next).join("/")} aria-pressed={on} onClick={() => setAt(next)}
        className={`nav-row${next.college ? " nav-sub2" : next.school ? " nav-sub" : ""}${on ? " nav-on" : ""}`}>
        <span>{name}</span><Typography.Text type="secondary">{n}</Typography.Text></button>);
  };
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
            {row({}, "全部", count)}
            {data.groups.map((g) => [row({ region: g.region }, g.region, size(g.schools)), ...g.schools.flatMap((x) => {
              const to = { region: g.region, school: x.school_name };
              return [row(to, x.school_name, x.programs.length),  // 选中学校后展开它的学院
                ...(at.school === x.school_name ? byCollege(x.programs).map(([name, xs]) => row({ ...to, college: name }, name, xs.length)) : [])];
            })])}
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

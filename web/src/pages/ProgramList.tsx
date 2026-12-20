// P5 项目知识库列表（设计稿“R1 · 项目知识库列表”；列与排序 Q-229）：按国家或地区、学校分组，按待核对项数排在前。
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Alert, Card, Empty, Input, Space, Spin, Table, Tag, Typography } from "antd";
import { api } from "../api";
import { ElementName, MemberLabel } from "../model/labels";
import { ActivityButton, RejectionNote, type Availability, type Rejected } from "../model/actions";
import { TaskProgress } from "./TaskProgress";

export type ProgramRow = { id: string; program_name: string; season: string | null; next_deadline: string | null; all_closed: boolean; pending: number };
type School = { school_name: string; programs: ProgramRow[] };
export type ListData = { groups: { region: string; schools: School[] }[]; actions: Record<string, Availability> };

const PROGRAM = "obj.apply.program";
const REQ = "obj.apply.program_requirement";
const ROUND = "obj.apply.application_round";
const RESYNC = "act.apply.request_resync";

export function ProgramTable({ rows }: { rows: ProgramRow[] }) {
  return (
    <Table<ProgramRow> size="small" rowKey="id" pagination={false} dataSource={rows} columns={[
      { title: <MemberLabel object={PROGRAM} member="program_name" />, key: "name",
        render: (_, p) => <Link to={`/programs/${p.id}`}>{p.program_name}</Link> },
      { title: <MemberLabel object={REQ} member="season" />, dataIndex: "season", width: 110, render: (v) => v ?? "—" },
      { title: <MemberLabel object={ROUND} member="closes_on" />, key: "deadline", width: 140,
        render: (_, p) => p.next_deadline ?? (p.all_closed ? <Tag>已全部截止</Tag> : "—") },
      { title: <ElementName id="obj.apply.pending_requirement_item" />, dataIndex: "pending", width: 100,
        render: (n: number) => (n > 0 ? <Tag color="orange">{n}</Tag> : <span>{n}</span>) },
    ]} />
  );
}

export function ProgramList() {
  const [data, setData] = useState<ListData | null>(null);
  const [q, setQ] = useState("");
  const [tasks, setTasks] = useState<string[]>([]);
  const [rejected, setRejected] = useState<Rejected | null>(null);
  const load = () => api.GET("/api/programs").then(({ data }) => setData(data as unknown as ListData));
  useEffect(() => { load(); }, []);

  const groups = useMemo(() => (data?.groups ?? []).map((g) => ({
    ...g,
    schools: g.schools.map((s) => ({ ...s, programs: s.programs.filter((p) => !q || `${s.school_name}${p.program_name}`.includes(q)) }))
      .filter((s) => s.programs.length > 0),
  })).filter((g) => g.schools.length > 0), [data, q]);

  const resync = async () => {
    setRejected(null);
    const { data: r, error } = await api.POST("/api/programs/resync");
    if (error) setRejected(error as Rejected);
    else setTasks(((r as { tasks?: string[] }).tasks ?? []));
  };

  if (!data) return <Spin />;
  const count = data.groups.reduce((n, g) => n + g.schools.reduce((m, s) => m + s.programs.length, 0), 0);
  return (
    <Space direction="vertical" style={{ width: "100%" }} size="middle">
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <Typography.Title level={4} style={{ margin: 0 }}>项目知识库 <Typography.Text type="secondary" style={{ fontSize: 13 }}>{count} 个项目</Typography.Text></Typography.Title>
        <Space>
          <Input.Search allowClear placeholder="搜索学校或项目" onChange={(e) => setQ(e.target.value)} style={{ width: 220 }} />
          <ActivityButton id={RESYNC} actions={data.actions} onClick={resync} />
        </Space>
      </Space>
      <RejectionNote r={rejected} />
      {tasks.map((t) => <TaskProgress key={t} id={t} onDone={load} />)}
      {tasks.length > 0 && <Alert type="info" showIcon message="同步在后台按学校、按项目分批执行，可能要几分钟；稍后刷新本页查看结果。" />}
      {groups.length === 0 ? <Empty description={count === 0 ? "还没有项目" : "没有匹配的项目"} /> : groups.map((g) => (
        <Card key={g.region} title={g.region} size="small">
          {g.schools.map((s) => (
            <div key={s.school_name} style={{ marginBottom: 16 }}>
              <Typography.Text strong>{s.school_name}</Typography.Text>{" "}
              <Typography.Text type="secondary">{s.programs.length} 个项目</Typography.Text>
              <ProgramTable rows={s.programs} />
            </div>
          ))}
        </Card>
      ))}
    </Space>
  );
}

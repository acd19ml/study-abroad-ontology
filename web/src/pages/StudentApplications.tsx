// P2 学生详情中的申请（page-map 第 3 节；工单 08 第 4 段）：该学生的申请列表，从项目知识库选项目、申请季（有分支的同时选分支）
// 建立申请（记录选择意向，US-0504-AC5）；目标批次默认由系统取还没截止的最早一批，可以先选定。
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Button, Card, Empty, Select, Table, Typography } from "antd";
import { Columns } from "./PageFrame";
import { get, post } from "../api";
import { ElementName, MemberLabel } from "../model/labels";
import { RejectionNote, type Rejected } from "../model/actions";
import { APP, AppStatus, RoundWindow, type Application } from "./ApplicationDetail";

const INTENTION = "act.apply.record_intention";

type ProgramGroup = { groups: { region: string; schools: { school_name: string; programs: { id: string; program_name: string }[] }[] }[] };
type Requirement = { id: string; season: string; stream: string; rounds: { id: string; round_name: string; closes_on: string | null }[] };

export function StudentApplications({ studentId }: { studentId: string }) {
  const [apps, setApps] = useState<Application[] | null>(null);
  const load = () => get<{ applications: Application[] }>(`/api/applications?student=${studentId}`).then((x) => setApps(x?.applications ?? []));
  useEffect(() => { load(); }, [studentId]);
  return (
    <Columns left={
      <Card title={<ElementName id={APP} />}>
        {apps && apps.length === 0 ? <Empty description="还没有申请" /> : (
          <Table size="small" rowKey="id" pagination={false} dataSource={apps ?? []} columns={[
            { title: "项目", render: (_, a: Application) => <Link to={`/applications/${a.id}`}>{a.school_name} · {a.program_name}</Link> },
            { title: "申请季", dataIndex: "season" },
            { title: <MemberLabel object={APP} member="selected_stream" />, render: (_, a: Application) => a.selected_stream || "—" },
            { title: <MemberLabel object={APP} member="status" />, render: (_, a: Application) => <AppStatus status={a.status} ready={a.ready_to_submit} /> },
            { title: <ElementName id="rel.apply.application_targets_round" />, render: (_, a: Application) => <RoundWindow round={a.target_round} window={a.round_window} /> },
          ]} />
        )}
      </Card>} right={<NewApplication studentId={studentId} onDone={load} />} />
  );
}

/** 添加申请项目（记录选择意向）：学生的“申请”标签和申请详情的右栏共用；onDone 得到新申请的 ID。 */
export function NewApplication({ studentId, onDone }: { studentId: string; onDone: (id?: string) => void }) {
  const [programs, setPrograms] = useState<{ value: string; label: string }[]>([]);
  const [program, setProgram] = useState<string | null>(null);
  const [reqs, setReqs] = useState<Requirement[]>([]);
  const [req, setReq] = useState<string | null>(null);
  const [round, setRound] = useState<string | null>(null);
  const [rejected, setRejected] = useState<Rejected | null>(null);
  useEffect(() => {
    get<ProgramGroup>("/api/programs").then((x) => setPrograms((x?.groups ?? []).flatMap((g) => g.schools.flatMap((s) =>
      s.programs.map((p) => ({ value: p.id, label: `${s.school_name} · ${p.program_name}` }))))));
  }, []);
  useEffect(() => {
    setReq(null); setRound(null); setReqs([]);
    if (program) get<{ requirements: Requirement[] }>(`/api/programs/${program}`).then((x) => setReqs(x?.requirements ?? []));
  }, [program]);
  const chosen = reqs.find((r) => r.id === req);
  const submit = async () => {
    if (!program || !chosen) return;
    setRejected(null);
    const [ok, data] = await post<Rejected & { written?: { application?: string[] } }>(`/api/programs/${program}/applications`, {
      student: studentId, season: chosen.season, selected_stream: chosen.stream || null, target_round: round });
    if (!ok) return setRejected(data);
    setProgram(null);
    onDone(data.written?.application?.[0]);
  };
  return (
    <Card title="添加申请项目">
      <div className="form-grid">
        <Typography.Text type="secondary">项目</Typography.Text>
        <Select showSearch optionFilterProp="label" placeholder="选择项目" value={program} options={programs}
          onChange={setProgram} aria-label="项目" />
        <Typography.Text type="secondary">申请季</Typography.Text>
        <Select placeholder="申请季（分支）" value={req} disabled={!program} aria-label="申请季"
          options={reqs.map((r) => ({ value: r.id, label: r.stream ? `${r.season} · ${r.stream}` : r.season }))} onChange={setReq} />
        <Typography.Text type="secondary"><ElementName id="rel.apply.application_targets_round" /></Typography.Text>
        <Select allowClear placeholder="目标批次（默认最早未截止）" aria-label="目标批次" value={round} disabled={!chosen}
          options={(chosen?.rounds ?? []).map((r) => ({ value: r.id, label: `${r.round_name}${r.closes_on ? ` · ${r.closes_on} 截止` : ""}` }))}
          onChange={(v) => setRound(v ?? null)} />
      </div>
      <Typography.Paragraph type="secondary" style={{ margin: "12px 0" }}>
        客户在微信确定要申请后记下，只用于安排准备。库里没有的项目，到项目知识库重新同步官网。</Typography.Paragraph>
      <div style={{ textAlign: "right" }}><Button type="primary" disabled={!chosen} onClick={submit}><ElementName id={INTENTION} /></Button></div>
      <RejectionNote r={rejected} />
    </Card>
  );
}

// P3 申请详情（page-map 第 3 节；工单 08 第 4 段）：目标批次与窗口、材料清单与客户确认、递交与改正、放弃与恢复。
// 能否执行由接口给出的 actions 决定，名称、取值名称从模型标签取（界面约定 Q-138）。
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Alert, Button, Card, Checkbox, DatePicker, Descriptions, Empty, Input, Modal, Select, Space, Spin, Table, Tag, Typography } from "antd";
import { AskButton } from "../ask/AskButton";
import { get, post } from "../api";
import { ElementName, MemberLabel, MemberValue } from "../model/labels";
import { STATUS_COLOR, STEPS, type Next } from "./steps";
import { localTime } from "../model/time";
import { ActivityButton, RejectionNote, type Availability, type Rejected } from "../model/actions";

export const APP = "obj.apply.application";
const ITEM = "obj.apply.checklist_item";
const A = {
  change: "act.apply.change_target_round", mark: "act.apply.mark_other_materials_final", unmark: "act.apply.unmark_other_materials_final",
  send: "act.apply.send_checklist", confirm: "act.apply.record_checklist_confirmation", undo: "act.apply.undo_checklist_confirmation",
  replace: "act.apply.replace_checklist_material", submitted: "act.apply.record_submitted", correct: "act.apply.correct_submitted",
  abandon: "act.apply.abandon_application", restore: "act.apply.restore_application",
};
const F = { window: "fact.apply.round_window", ready: "fact.apply.ready_to_submit", finalized: "fact.apply.materials_finalized" };

type Round = { id: string; round_name: string; opens_on: string | null; closes_on: string | null; rolling: string | null };
type Item = { id: string; kind: string; material: string; final_version: string | null; final_version_no: number | null;
  confirmed_on: string | null; actions: Record<string, Availability> };
export type Application = {
  id: string; student_id: string; student_name: string; program_id: string; program_name: string; school_name: string; season: string;
  selected_stream: string | null; status: string; other_materials_final: string | null; target_round: Round | null;
  round_window: string; ready_to_submit: string; materials_finalized?: string;
};
type Detail = Application & { row_version: number; rounds: Round[]; checklist: Item[]; checklist_sent: boolean;
  submit_corrections: { corrected_at: string; reason: string }[]; actions: Record<string, Availability> };

const WINDOW_COLOR: Record<string, string> = { 开放中: "green", 滚动录取: "blue", 未开放: "default", 已截止: "red", 本申请季已截止: "red" };

/** 目标批次与窗口：已截止标红并提示改选下一批（US-0504-AC6）。日期是学校当地日期。 */
export function RoundWindow({ round, window }: { round: Round | null; window: string }) {
  return (
    <Space wrap>
      {round ? <span>{round.round_name}{round.closes_on ? ` · ${round.closes_on} 截止` : ""}</span>
        : <MemberValue object={APP} member="target_round" value={null} />}
      <Tag color={WINDOW_COLOR[window] ?? "default"}>{window}</Tag>
      {window === "已截止" && <Typography.Text type="danger">目标批次已截止，请改选下一批</Typography.Text>}
    </Space>
  );
}

/** 状态：准备中而“待递交 = 是”的显示为待递交（Q-180）。 */
export function AppStatus({ status, ready }: { status: string; ready: string }) {
  return status === "preparing" && ready === "是" ? <Tag color="green"><ElementName id={F.ready} /></Tag>
    : <MemberValue object={APP} member="status" value={status} tag />;
}

export function ApplicationDetail() {
  const { id } = useParams();
  const [d, setD] = useState<Detail | null | undefined>(undefined);
  const [rejected, setRejected] = useState<Rejected | null>(null);
  const [hint, setHint] = useState<string | null>(null);
  const load = () => get<Detail>(`/api/applications/${id}`).then(setD);
  useEffect(() => { load(); }, [id]);
  if (d === undefined) return <Spin />;
  if (d === null) return <Empty description="没有这个申请" />;

  const run = async (path: string, body: unknown = {}, version?: number) => {
    setRejected(null);
    const [ok, data] = await post<Rejected & { hint?: string }>(path, body, version);
    if (!ok) return setRejected(data);
    if (data.hint) setHint(data.hint);
    load();
  };
  const base = `/api/applications/${d.id}`;

  return (
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Card title={<Space>{d.school_name} · {d.program_name}<AppStatus status={d.status} ready={d.ready_to_submit} /></Space>}
        extra={<Space><Link to={`/students/${d.student_id}`}>{d.student_name}</Link><Link to={`/applications/${d.id}/ps`}>PS 稿件</Link>
          <AskButton object="obj.apply.application" id={d.id} name={`${d.student_name} · ${d.program_name}`} /></Space>}>
        <Descriptions size="small" column={2} items={[
          { key: "season", label: "申请季", children: d.season },
          { key: "stream", label: <MemberLabel object={APP} member="selected_stream" />,
            children: <MemberValue object={APP} member="selected_stream" value={d.selected_stream} /> },
          { key: "round", label: <MemberLabel object={APP} member="target_round" />,
            children: <Space wrap><RoundWindow round={d.target_round} window={d.round_window} />
              <ChangeRound d={d} onRun={(round) => run(`${base}/change-target-round`, { target_round: round }, d.row_version)} /></Space> },
          { key: "final", label: <MemberLabel object={APP} member="other_materials_final" />,
            children: <Space>
              <MemberValue object={APP} member="other_materials_final" value={d.other_materials_final} />
              {d.other_materials_final === "yes"
                ? <ActivityButton id={A.unmark} actions={d.actions} size="small" onClick={() => run(`${base}/unmark-other-materials-final`)} />
                : <ActivityButton id={A.mark} actions={d.actions} size="small" onClick={() => run(`${base}/mark-other-materials-final`)} />}
            </Space> },
          { key: "finalized", label: <ElementName id={F.finalized} />, children: d.materials_finalized ?? "—" },
        ]} />
        <RejectionNote r={rejected} />
      </Card>
      <PsSummary d={d} />
      <Checklist d={d} hint={hint} run={run} />
      <Submission d={d} run={run} />
    </Space>
  );
}

function ChangeRound({ d, onRun }: { d: Detail; onRun: (round: string) => void }) {
  const others = d.rounds.filter((r) => r.id !== d.target_round?.id);
  if (!others.length) return null;
  return (
    <Select size="small" style={{ width: 200 }} placeholder={<ElementName id={A.change} />} value={null}
      disabled={d.actions[A.change] && !d.actions[A.change].ok}
      options={others.map((r) => ({ value: r.id, label: `${r.round_name}${r.closes_on ? ` · ${r.closes_on} 截止` : ""}` }))}
      onChange={(v) => v && onRun(v)} />
  );
}

/** 申请材料清单：发出后逐项录入客户确认（可多选一次录入），可撤销；PS 以外的项可更换材料。 */
function Checklist({ d, hint, run }: { d: Detail; hint: string | null; run: (path: string, body?: unknown) => void }) {
  const [chosen, setChosen] = useState<string[]>([]);
  const [on, setOn] = useState<string | null>(null);
  if (!d.checklist_sent)
    return (
      <Card title={<ElementName id="obj.apply.material_checklist" />}>
        <Space direction="vertical">
          <Typography.Text type="secondary">PS 当前版本学生最终确认、其他材料已定稿后，发出清单请客户逐项确认。</Typography.Text>
          <ActivityButton id={A.send} actions={d.actions} type="primary" onClick={() => run(`/api/applications/${d.id}/send-checklist`)} />
        </Space>
      </Card>
    );
  const pending = d.checklist.filter((i) => !i.confirmed_on);
  return (
    <Card title={<ElementName id="obj.apply.material_checklist" />}>
      {hint && <Alert type="warning" showIcon message={hint} style={{ marginBottom: 12 }} />}
      <Table size="small" rowKey="id" pagination={false} dataSource={d.checklist} columns={[
        { title: "", width: 40, render: (_, i: Item) => !i.confirmed_on &&
          <Checkbox aria-label={`选择 ${i.material}`} checked={chosen.includes(i.id)}
            onChange={(e) => setChosen(e.target.checked ? [...chosen, i.id] : chosen.filter((x) => x !== i.id))} /> },
        { title: <MemberLabel object={ITEM} member="kind" />, render: (_, i: Item) => <MemberValue object={ITEM} member="kind" value={i.kind} tag /> },
        { title: <MemberLabel object={ITEM} member="material" />, render: (_, i: Item) =>
          <span>{i.material}{i.final_version_no ? ` · 第 ${i.final_version_no} 稿` : ""}</span> },
        { title: <MemberLabel object={ITEM} member="confirmed_on" />, render: (_, i: Item) =>
          <MemberValue object={ITEM} member="confirmed_on" value={i.confirmed_on} /> },
        { title: "", render: (_, i: Item) => i.confirmed_on && (
          <Space>
            <ActivityButton id={A.undo} actions={i.actions} size="small" onClick={() => run(`/api/checklist-items/${i.id}/undo-confirmation`)} />
            {i.kind !== "ps" && <ActivityButton id={A.replace} actions={i.actions} size="small"
              onClick={() => run(`/api/checklist-items/${i.id}/replace-material`)} />}
          </Space>) },
      ]} />
      {pending.length > 0 && (
        <Space style={{ marginTop: 12 }} wrap>
          <DatePicker placeholder="确认日期（默认今天）" onChange={(_, s) => setOn((s as string) || null)} />
          <ActivityButton id={A.confirm} actions={d.actions} type="primary"
            onClick={() => { run(`/api/applications/${d.id}/checklist-confirmations`, { items: chosen, confirmed_on: on }); setChosen([]); }}>
            {chosen.length ? `录入所选 ${chosen.length} 项的确认` : `录入全部 ${pending.length} 项的确认`}
          </ActivityButton>
        </Space>
      )}
    </Card>
  );
}

/** 递交、改正、放弃、恢复；记错已递交时填原因改正（Q-180）。 */
/** PS 部分只显示当前稿、状态和下一步，正文和操作在稿件页（US-0711-AC1）。 */
function PsSummary({ d }: { d: Detail }) {
  const [ps, setPs] = useState<{ next: Next | null; versions: { version_no: number; status: string }[] } | null>(null);
  useEffect(() => { get<typeof ps>(`/api/applications/${d.id}/ps`).then(setPs); }, [d]);
  const v = ps?.versions?.[0];
  return (
    <Card title="PS 稿件" data-testid="ps-summary" extra={<Link to={`/applications/${d.id}/ps`}>打开稿件页</Link>}>
      {!ps ? <Spin /> : <Space wrap>
        {v ? <Tag color={STATUS_COLOR[v.status]}>第 {v.version_no} 稿 · <MemberValue object="obj.apply.ps_version" member="status" value={v.status} /></Tag> : <Tag>还没有稿件</Tag>}
        {ps.next && <Typography.Text type="secondary">下一步：{STEPS[ps.next.step][0](ps.next.count)}</Typography.Text>}
      </Space>}
    </Card>
  );
}

function Submission({ d, run }: { d: Detail; run: (path: string, body?: unknown) => void }) {
  const [reason, setReason] = useState<string | null>(null);
  const base = `/api/applications/${d.id}`;
  return (
    <Card title="递交">
      <Space wrap>
        <ActivityButton id={A.submitted} actions={d.actions} type="primary" onClick={() => run(`${base}/record-submitted`)} />
        <ActivityButton id={A.correct} actions={d.actions} onClick={() => setReason("")} />
        <ActivityButton id={A.abandon} actions={d.actions} danger onClick={() => run(`${base}/abandon`)} />
        <ActivityButton id={A.restore} actions={d.actions} onClick={() => run(`${base}/restore`)} />
      </Space>
      {d.submit_corrections.length > 0 && (
        <div style={{ marginTop: 12 }}>
          <MemberLabel object={APP} member="submit_corrections" />
          <ul>{d.submit_corrections.map((c) => <li key={c.corrected_at}>{localTime(c.corrected_at)} {c.reason}</li>)}</ul>
        </div>
      )}
      <Modal open={reason !== null} title={<ElementName id={A.correct} />} okText="确定" cancelText="取消" okButtonProps={{ disabled: !reason?.trim() }}
        onCancel={() => setReason(null)} onOk={() => { run(`${base}/correct-submitted`, { reason }); setReason(null); }}>
        <Input.TextArea rows={3} placeholder="原因（必填）" value={reason ?? ""} onChange={(e) => setReason(e.target.value)} />
      </Modal>
    </Card>
  );
}

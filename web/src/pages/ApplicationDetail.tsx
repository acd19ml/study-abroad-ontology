// P3 申请详情（画板“R1 申请详情”；工单 08 第 4 段）：左边状态和材料清单（含递交），右边 PS、材料定稿和添加申请；其余操作在“更多”。
// 能否执行由接口给出的 actions 决定，名称、取值名称从模型标签取（界面约定 Q-138）。
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Alert, Card, Checkbox, DatePicker, Descriptions, Empty, Input, Modal, Select, Space, Table, Tag, Typography } from "antd";
import { AskButton } from "../ask/AskButton";
import { post } from "../api";
import { useGet } from "../data";
import { Editable, Only, ViewOnly, useCan } from "../me";
import { ElementName, MemberLabel, MemberValue } from "../model/labels";
import { APP, AppStatus, DraftTag, RoundWindow, type Application, type Round } from "../components/application";
import { localTime } from "../model/time";
import { ActivityButton, MoreMenu, RejectionNote, activityItem, type Availability, type Rejected } from "../model/actions";
import { Columns, Missing, PageFrame, PageLoading } from "./PageFrame";
import { NewApplication } from "./StudentApplications";
import { StudentTabs, studentPath } from "./StudentTabs";

const ITEM = "obj.apply.checklist_item";
const A = {
  change: "act.apply.change_target_round", mark: "act.apply.mark_other_materials_final", unmark: "act.apply.unmark_other_materials_final",
  send: "act.apply.send_checklist", confirm: "act.apply.record_checklist_confirmation", undo: "act.apply.undo_checklist_confirmation",
  replace: "act.apply.replace_checklist_material", submitted: "act.apply.record_submitted", correct: "act.apply.correct_submitted",
  abandon: "act.apply.abandon_application", restore: "act.apply.restore_application",
};
const F = { window: "fact.apply.round_window", ready: "fact.apply.ready_to_submit", finalized: "fact.apply.materials_finalized" };

type Item = { id: string; kind: string; material: string; final_version: string | null; final_version_no: number | null;
  confirmed_on: string | null; actions: Record<string, Availability> };
type Offered = { material: string; necessity: string | null; note: string | null; school_wide: boolean };
type Detail = Application & { editable?: boolean; materials?: Offered[]; row_version: number; rounds: Round[]; checklist: Item[]; checklist_sent: boolean;
  submit_corrections: { corrected_at: string; reason: string }[]; actions: Record<string, Availability> };

export function ApplicationDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const d = useGet<Detail>(`/api/applications/${id}`);
  const [rejected, setRejected] = useState<Rejected | null>(null);
  const [hint, setHint] = useState<string | null>(null);
  useEffect(() => { setHint(null); setRejected(null); }, [id]);
  if (d === undefined) return <PageLoading />;
  if (d === null) return <Missing path={`/api/applications/${id}`} text="没有这个申请" />;

  const run = async (path: string, body: unknown = {}, version?: number) => {
    setRejected(null);
    const [ok, data] = await post<Rejected & { hint?: string }>(path, body, version);
    if (!ok) return setRejected(data);
    if (data.hint) setHint(data.hint);
  };
  const base = `/api/applications/${d.id}`;

  return (
    <Editable when={d.editable}><PageFrame title={`${d.student_name} · ${d.school_name} ${d.program_name}`}
      subtitle={<Space size={4} wrap>{d.season} · <MemberValue object={APP} member="selected_stream" value={d.selected_stream} /> · <ElementName id="rel.apply.application_targets_round" /> <RoundWindow round={d.target_round} window={d.round_window} /></Space>}
      actions={<><ViewOnly when={d.editable} /><AppStatus status={d.status} ready={d.ready_to_submit} />
        <AskButton object="obj.apply.application" id={d.id} name={`${d.student_name} · ${d.program_name}`} />
        <More d={d} run={run} /></>}
      tabs={<StudentTabs studentId={d.student_id} active="applications" />}>
      <RejectionNote r={rejected} />
      <Columns left={<>
        <Progress d={d} run={run} />
        <Checklist d={d} hint={hint} run={run} />
      </>} right={<>
        <Only permission="ps:read"><PsSummary d={d} /></Only>
        <Card title="材料定稿">
          <Descriptions size="small" column={1} items={[
            { key: "final", label: <MemberLabel object={APP} member="other_materials_final" />,
              children: <MemberValue object={APP} member="other_materials_final" value={d.other_materials_final} /> },
            { key: "finalized", label: <ElementName id={F.finalized} />, children: d.materials_finalized ?? "—" },
          ]} />
          {d.other_materials_final !== "yes" && d.status === "preparing" &&
            <ActivityButton id={A.mark} actions={d.actions} size="small" onClick={() => run(`${base}/mark-other-materials-final`)} />}
        </Card>
        <NewApplication studentId={d.student_id} onDone={(x) => nav(x ? `/applications/${x}` : studentPath(d.student_id, "applications"))} />
        {d.submit_corrections.length > 0 && (
          <Card title={<ElementName id="obj.apply.application_submit_correction" />}>
            <ul style={{ margin: 0, paddingLeft: 20 }}>{d.submit_corrections.map((c) => <li key={c.corrected_at}>{localTime(c.corrected_at)} {c.reason}</li>)}</ul>
          </Card>)}
      </>} />
    </PageFrame></Editable>
  );
}

type Run = (path: string, body?: unknown, version?: number) => void;

/** 申请走到哪一步：准备中 → 待递交（系统算出）→ 已递交；已放弃的只显示状态和恢复。 */
function Progress({ d, run }: { d: Detail; run: Run }) {
  if (d.status === "abandoned") return (
    <Card size="small"><Space wrap><AppStatus status={d.status} ready={d.ready_to_submit} />
      <ActivityButton id={A.restore} actions={d.actions} type="primary" onClick={() => run(`/api/applications/${d.id}/restore`)} />
      <Typography.Text type="secondary">恢复后回到准备中，原有进度和确认保留</Typography.Text></Space></Card>);
  const at = d.status === "submitted" ? 2 : d.ready_to_submit === "是" ? 1 : 0;
  const steps = [<MemberValue object={APP} member="status" value="preparing" />, <ElementName id={F.ready} />, <MemberValue object={APP} member="status" value="submitted" />];
  return (
    <Card size="small" data-testid="progress">
      <Space wrap>
        {steps.map((x, i) => <Space key={i}>{i > 0 && <Typography.Text type="secondary">→</Typography.Text>}
          <Tag color={i === at ? "blue" : undefined} aria-current={i === at ? "step" : undefined}>{x}</Tag></Space>)}
        <Typography.Text type="secondary">材料都定稿、清单全部确认后，系统自动转为待递交</Typography.Text>
      </Space>
    </Card>
  );
}

/** 不常用的操作都在“更多”里；改选批次、放弃、改正先弹窗再提交。 */
function More({ d, run }: { d: Detail; run: Run }) {
  const [open, setOpen] = useState<"round" | "abandon" | "correct" | null>(null);
  const [round, setRound] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [version, setVersion] = useState(d.row_version); // 打开弹窗时看到的版本：填写期间数据变了，提交时由后端拒绝
  const base = `/api/applications/${d.id}`;
  const others = d.rounds.filter((r) => r.id !== d.target_round?.id);
  const show = (x: typeof open) => () => { setRound(null); setReason(""); setVersion(d.row_version); setOpen(x); };
  const items = [
    ...(others.length && d.status === "preparing" ? [activityItem(A.change, d.actions, show("round"))] : []),
    ...(d.status !== "preparing" ? [] : [d.other_materials_final === "yes"
      ? activityItem(A.unmark, d.actions, () => run(`${base}/unmark-other-materials-final`))
      : activityItem(A.mark, d.actions, () => run(`${base}/mark-other-materials-final`))]),
    ...(d.status === "submitted" ? [activityItem(A.correct, d.actions, show("correct"))] : []),
    d.status === "abandoned" ? activityItem(A.restore, d.actions, () => run(`${base}/restore`)) : activityItem(A.abandon, d.actions, show("abandon"), true),
  ];
  const submit = () => {
    if (open === "round") run(`${base}/change-target-round`, { target_round: round }, version);
    if (open === "abandon") run(`${base}/abandon`);
    if (open === "correct") run(`${base}/correct-submitted`, { reason });
    setOpen(null);
  };
  const id = open === "round" ? A.change : open === "abandon" ? A.abandon : A.correct;
  return <>
    <MoreMenu items={items} />
    <Modal open={open !== null} title={<ElementName id={id} />} okText="确定" cancelText="取消" onCancel={() => setOpen(null)} onOk={submit}
      okButtonProps={{ disabled: (open === "round" && !round) || (open === "correct" && !reason.trim()), danger: open === "abandon" }}>
      {open === "round" && <Select aria-label="批次" style={{ width: "100%" }} placeholder="选择批次" value={round} onChange={setRound}
        options={others.map((r) => ({ value: r.id, label: `${r.round_name}${r.closes_on ? ` · ${r.closes_on} 截止` : ""}${r.suits === false ? " · 不适用于该学生的身份" : ""}` }))} />}
      {open === "round" && others.find((r) => r.id === round)?.suits === false && <Typography.Paragraph type="secondary" style={{ margin: "8px 0 0" }}>
        这一批不适用于该学生的身份。各校界定可能不同，核对官网后仍可以选。</Typography.Paragraph>}
      {open === "abandon" && "放弃后不再出现在工作台，也不能上传稿件和记录确认；可以恢复，原有进度保留。"}
      {open === "correct" && <Input.TextArea rows={3} placeholder="原因（必填）" value={reason} onChange={(e) => setReason(e.target.value)} />}
    </Modal>
  </>;
}

/** 发出清单前勾选适用于这个学生的材料：默认全选，只提交去掉的（Q-274）。 */
function Choose({ d, run }: { d: Detail; run: Run }) {
  const [leftOut, setLeftOut] = useState<string[]>([]);
  const materials = d.materials ?? [];
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Typography.Text type="secondary">PS 当前版本学生最终确认、其他材料已定稿后，发出清单请客户逐项确认。{materials.length > 0 && "发出前去掉重复的和不适用于这个学生的材料；发出后不能再增减。PS 和所选分支总是列入。"}</Typography.Text>
      {materials.map((m) => (
        <Checkbox key={m.material} aria-label={m.material} checked={!leftOut.includes(m.material)}
          onChange={(e) => setLeftOut(e.target.checked ? leftOut.filter((x) => x !== m.material) : [...leftOut, m.material])}>
          {m.material} {m.necessity && <Tag><MemberValue object="obj.apply.document_requirement" member="necessity" value={m.necessity} /></Tag>}
          {m.school_wide && <Tag><MemberValue object="obj.apply.requirement_item_source" member="source_scope" value="school" /></Tag>}
          {m.note && <Typography.Text type="secondary" style={{ display: "block", fontSize: 12 }}>{m.note}</Typography.Text>}
        </Checkbox>))}
      <Space>
        <ActivityButton id={A.send} actions={d.actions} type="primary" onClick={() => run(`/api/applications/${d.id}/send-checklist`, { left_out: leftOut })} />
        {materials.length > 0 && <Typography.Text type="secondary">已选 {materials.length - leftOut.length} / {materials.length}</Typography.Text>}
      </Space>
    </Space>
  );
}

/** 申请材料清单：发出后逐项或一次记下客户确认，可撤销；PS 以外的项可更换材料。最下面是记录递交。 */
function Checklist({ d, hint, run }: { d: Detail; hint: string | null; run: Run }) {
  const [on, setOn] = useState<string | null>(null);
  const versions = useCan()("ps:read");
  const pending = d.checklist.filter((i) => !i.confirmed_on);
  const confirm = (items: string[]) => run(`/api/applications/${d.id}/checklist-confirmations`, { items, confirmed_on: on });
  const name = <ElementName id="obj.apply.material_checklist" />;
  return (
    <Card title={d.checklist_sent ? <>{name} · 已确认 {d.checklist.length - pending.length} / {d.checklist.length}</> : name}
      extra={d.checklist_sent && pending.length > 0 && <Only activity={A.confirm}><Space wrap>
        <DatePicker size="small" placeholder="确认日期（默认今天）" onChange={(_, s) => setOn((s as string) || null)} />
        <ActivityButton id={A.confirm} actions={d.actions} size="small" onClick={() => confirm([])}>客户确认了全部</ActivityButton></Space></Only>}>
      {hint && <Alert type="warning" showIcon message={hint} style={{ marginBottom: 12 }} />}
      {!d.checklist_sent ? (
        <Choose key={d.id} d={d} run={run} />
      ) : <Table size="small" rowKey="id" pagination={false} dataSource={d.checklist} columns={[
        { title: <MemberLabel object={ITEM} member="material" />, render: (_, i: Item) =>
          <Space><MemberValue object={ITEM} member="kind" value={i.kind} tag />{i.material}</Space> },
        ...(versions ? [{ title: "最终版本", width: 92, render: (_: unknown, i: Item) => i.final_version_no
          ? <Link to={`/applications/${d.id}/ps`}>第 {i.final_version_no} 稿</Link> : <Typography.Text type="secondary">—</Typography.Text> }] : []),
        { title: <MemberLabel object={ITEM} member="confirmed_on" />, width: 124, render: (_, i: Item) =>
          <MemberValue object={ITEM} member="confirmed_on" value={i.confirmed_on} /> },
        { title: "", align: "right", render: (_, i: Item) => !i.confirmed_on
          ? <ActivityButton id={A.confirm} actions={d.actions} type="primary" size="small" aria-label={`客户已确认 ${i.material}`} onClick={() => confirm([i.id])}>客户已确认</ActivityButton>
          : <MoreMenu size="small" aria-label={`更多 ${i.material}`} items={[
            activityItem(A.undo, i.actions, () => run(`/api/checklist-items/${i.id}/undo-confirmation`)),
            ...(i.kind !== "ps" ? [activityItem(A.replace, i.actions, () => run(`/api/checklist-items/${i.id}/replace-material`))] : []),
          ]} /> },
      ]} />}
      {d.status === "preparing" && <div style={{ display: "flex", justifyContent: "flex-end", alignItems: "center", gap: 8, marginTop: 12, flexWrap: "wrap" }}>
        {d.checklist_sent && pending.length > 0 && <Typography.Text type="secondary">还有 {pending.length} 项没确认，记不了已递交</Typography.Text>}
        <ActivityButton id={A.submitted} actions={d.actions} type={d.ready_to_submit === "是" ? "primary" : "default"} onClick={() => run(`/api/applications/${d.id}/record-submitted`)} />
      </div>}
    </Card>
  );
}

/** PS 部分只显示当前稿、状态和下一步，正文和操作在稿件页（US-0711-AC1）。 */
function PsSummary({ d }: { d: Detail }) {
  return (
    <Card title="PS 稿件" data-testid="ps-summary" extra={<Link to={`/applications/${d.id}/ps`}>打开稿件页</Link>}>
      <Space wrap><DraftTag v={d.draft} />{d.next && <Typography.Text type="secondary">下一步：{d.next.text}</Typography.Text>}</Space>
    </Card>
  );
}

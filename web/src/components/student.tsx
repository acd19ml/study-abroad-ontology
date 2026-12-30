// 学生信息的业务组件（US-0607-AC5～AC7）：建档、学生页、上传稿件共用。身份的说明取自模型；影响由后端给出，页面不判断。
import { useState } from "react";
import { Alert, Button, Form, Input, Modal, Radio, Space, Table, Typography } from "antd";
import { Link, useNavigate } from "react-router-dom";
import { post } from "../api";
import { useGet } from "../data";
import { Only, useCan } from "../me";
import { RejectionNote, type Rejected } from "../model/actions";
import { ElementName, MemberLabel, MemberValue, useLabels } from "../model/labels";
import { localDay } from "../model/time";

const STUDENT = "obj.apply.student";
const CORRECT = "act.apply.correct_student";
export type Identity = { applicant_type: string; surname_en: string | null; given_name_en: string | null };
type Info = Identity & { id: string; row_version: number };
type Round = { round_name: string; closes_on: string | null };
type Affected = { id: string; title: string; link: string; target_round: Round | null; target_suits: boolean | null; suggested_round: Round | null };

export const EnglishNameFields = () => (
  <Form.Item label="英文姓名" extra="与护照拼音一致，可以以后再填。用来在发给大模型之前隐去英文稿件中的姓名。">
    <Space.Compact block>
      <Form.Item name="surname_en" noStyle><Input addonBefore={<MemberLabel object={STUDENT} member="surname_en" />} aria-label="英文姓" /></Form.Item>
      <Form.Item name="given_name_en" noStyle><Input addonBefore={<MemberLabel object={STUDENT} member="given_name_en" />} aria-label="英文名" /></Form.Item>
    </Space.Compact>
  </Form.Item>);

/** 学生身份：旁边写明怎样算本地、非本地（Q-307）。 */
export function ApplicantTypeField() {
  const m = useLabels().members[`${STUDENT}/applicant_type`];
  return (
    <Form.Item name="applicant_type" label={<MemberLabel object={STUDENT} member="applicant_type" />} rules={[{ required: true }]} extra={m?.meaning}>
      <Radio.Group options={Object.entries(m?.values ?? {}).map(([value, label]) => ({ value, label }))} />
    </Form.Item>);
}

const say = (r: Round | null) => (r ? `${r.round_name}${r.closes_on ? ` · ${r.closes_on} 截止` : ""}` : "没有");

/** 改成这个身份会影响哪些申请。只列出，不改动。 */
function Impact({ id, to }: { id: string; to: string }) {
  const rows = useGet<{ applications: Affected[] }>(`/api/students/${id}/applicant-type-impact?applicant_type=${to}`)?.applications;
  if (!rows?.length) return rows ? <Typography.Text type="secondary">没有受影响的申请</Typography.Text> : null;
  return <>
    <Typography.Paragraph>改为“<MemberValue object={STUDENT} member="applicant_type" value={to} />”会影响下面 {rows.length} 份申请。保存后不会自动改动，请逐个处理。</Typography.Paragraph>
    <Table<Affected> size="small" rowKey="id" pagination={false} dataSource={rows} columns={[
      { title: "申请", render: (_, a) => <Link to={a.link} target="_blank">{a.title}</Link> },
      { title: "目标批次", render: (_, a) => <>{say(a.target_round)}{a.target_suits === false && <div>改后不适用</div>}
        {a.suggested_round && <div>建议改选 {say(a.suggested_round)}</div>}</> },
    ]} />
    <Typography.Text type="secondary">学费、申请费、语言要求等是否按学生身份不同，见各申请的“项目要求”。</Typography.Text>
  </>;
}

/** 学生页的“学生信息”：补填、改正。 */
export function StudentInfo({ d }: { d: Info }) {
  const [open, setOpen] = useState(false), [rejected, setRejected] = useState<Rejected | null>(null);
  const [form] = Form.useForm<Identity>(), now = Form.useWatch("applicant_type", form), applications = useCan()("application:read");
  const [version, setVersion] = useState(d.row_version); // 打开时看到的版本：填写期间数据变了，提交时由后端拒绝
  const save = async () => {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    const [ok, data] = await post<Rejected>(`/api/students/${d.id}/corrections`, body(v), version);
    if (!ok) return setRejected(data);
    setOpen(false);
  };
  const show = () => { form.setFieldsValue(d); setRejected(null); setVersion(d.row_version); setOpen(true); };
  return <Only activity={CORRECT}>
    <Button onClick={show}><ElementName id={CORRECT} /></Button>
    <Modal title={<ElementName id={CORRECT} />} width={680} open={open} okText="保存" cancelText="取消" onOk={save} onCancel={() => setOpen(false)} forceRender>
      <Form form={form} layout="vertical">
        <EnglishNameFields />
        <ApplicantTypeField />
      </Form>
      {open && applications && now && now !== d.applicant_type && <Impact id={d.id} to={now} />}
      <RejectionNote r={rejected} />
    </Modal>
  </Only>;
}

const body = (v: Identity) => ({ applicant_type: v.applicant_type, surname_en: v.surname_en || null, given_name_en: v.given_name_en || null });

/** 上传英文稿件时补填英文姓名：可以先跳过。 */
export function AskEnglishName({ studentId }: { studentId: string }) {
  const d = useGet<Info>(`/api/students/${studentId}`), [form] = Form.useForm<Identity>();
  const [skip, setSkip] = useState(false), [rejected, setRejected] = useState<Rejected | null>(null);
  if (!d || (d.surname_en && d.given_name_en) || skip) return null;
  const save = async () => {
    const [ok, data] = await post<Rejected>(`/api/students/${studentId}/corrections`, body({ ...form.getFieldsValue(), applicant_type: d.applicant_type }), d.row_version);
    setRejected(ok ? null : data);
  };
  return <Only activity={CORRECT}>
    <Alert type="info" showIcon style={{ marginBottom: 16 }} message="这个学生还没有填完英文姓名，稿件中的英文姓名无法隐去" description={
      <Form form={form} layout="vertical" initialValues={d} onFinish={save}>
        <EnglishNameFields />
        <Space><Button htmlType="submit">保存</Button><Button type="text" onClick={() => setSkip(true)}>先跳过</Button></Space>
        <RejectionNote r={rejected} />
      </Form>} />
  </Only>;
}

// ---------- 归档、恢复、删除（US-0608）。能不能做由后端判断，影响由后端给出 ----------

export const ARCHIVE = "act.apply.archive_student", RESTORE = "act.apply.restore_student", DELETE = "act.apply.delete_student";
export type Archived = { status?: string; archived_at?: string | null; archive_mode?: string | null };
type Person = Archived & { id: string; name: string; shown_name: string };

/** 确认窗口：提交被拦下时留在窗口里说明。 */
function Confirm({ id, d, open, close, path, after, okText, disabled, children }: {
  id: string; d: Person; open: boolean; close: () => void; path: string; after?: () => void; okText?: string; disabled?: boolean; children: React.ReactNode;
}) {
  const [rejected, setRejected] = useState<Rejected | null>(null), [busy, setBusy] = useState(false);
  const leave = () => { setRejected(null); close(); };
  const go = async () => {
    setBusy(true);
    const [ok, data] = await post<Rejected>(`/api/students/${d.id}/${path}`);
    setBusy(false);
    if (!ok) return setRejected(data);
    leave();
    after?.();
  };
  return (
    <Modal title={<><ElementName id={id} />：{d.shown_name}</>} open={open} width={600} okText={okText ?? "确定"} cancelText="取消" confirmLoading={busy}
      okButtonProps={{ danger: id === DELETE, disabled }} onOk={go} onCancel={leave} destroyOnHidden>
      {children}
      <RejectionNote r={rejected} />
    </Modal>);
}

type Unfinished = { id: string; title: string; link: string; target_round: Round | null };
export function ArchiveStudent({ d }: { d: Person }) {
  const [open, setOpen] = useState(false), nav = useNavigate();
  const left = useGet<{ applications: Unfinished[] }>(open ? `/api/students/${d.id}/archive-impact` : null)?.applications;
  return <>
    <Button onClick={() => setOpen(true)}><ElementName id={ARCHIVE} /></Button>
    <Confirm id={ARCHIVE} d={d} open={open} close={() => setOpen(false)} path="archive" after={() => nav("/students")} okText={left?.length ? "仍要归档" : undefined} disabled={!left}>
      {!!left?.length && <Alert type="warning" showIcon style={{ marginBottom: 12 }} message={`还有 ${left.length} 份申请没有结束`} description={<>
        <Table<Unfinished> size="small" rowKey="id" pagination={false} dataSource={left} columns={[
          { title: "申请", render: (_, a) => <Link to={a.link} target="_blank">{a.title}</Link> }, { title: "目标批次", render: (_, a) => say(a.target_round) }]} />
        <Typography.Text type="secondary">归档后不再提醒这些申请的截止日期。</Typography.Text></>} />}
      <ul style={{ paddingLeft: 18, margin: 0 }}>
        <li>不再出现在学生列表、工作台和问 AI 中，也不能修改。</li><li>资料、申请和稿件全部保留，主管可以恢复。</li></ul>
    </Confirm></>;
}

export function RestoreStudent({ d }: { d: Person }) {
  const [open, setOpen] = useState(false);
  return <>
    <Button type="primary" onClick={() => setOpen(true)}><ElementName id={RESTORE} /></Button>
    <Confirm id={RESTORE} d={d} open={open} close={() => setOpen(false)} path="restore">
      恢复后重新出现在学生列表、工作台和问 AI 中，内容与归档前相同。以后两年没有业务变化，会再次自动归档。
    </Confirm></>;
}

type Deleted = { facts: number; source_texts: number; applications: number; ps_versions: number; files: number };
export function DeleteStudent({ d }: { d: Person }) {
  const [open, setOpen] = useState(false), [typed, setTyped] = useState(""), nav = useNavigate();
  const n = useGet<Deleted>(open ? `/api/students/${d.id}/deletion-impact` : null);
  return <>
    <Button danger onClick={() => setOpen(true)}><ElementName id={DELETE} /></Button>
    <Confirm id={DELETE} d={d} open={open} close={() => { setOpen(false); setTyped(""); }} path="delete" after={() => nav("/students?show=archived")}
      okText="永久删除" disabled={!n || typed.trim() !== d.name}>
      <Alert type="error" showIcon message="删除后不能恢复" style={{ marginBottom: 12 }} />
      {n && <><p style={{ margin: "0 0 4px" }}>会删除：</p>
        <ul style={{ paddingLeft: 18, marginTop: 0 }}><li>学生信息、{n.facts} 条背景事实、{n.source_texts} 份原文</li>
          <li>{n.applications} 份申请和 {n.ps_versions} 版稿件</li><li>{n.files} 个原始文件；别处还在用的保留</li></ul></>}
      <p>会保留：问 AI 的历史问答，以及删除人和删除时间。备份中的内容最迟 7 天后消失。</p>
      <label>输入学生姓名“{d.name}”确认<Input value={typed} onChange={(e) => setTyped(e.target.value)} style={{ marginTop: 4 }} /></label>
    </Confirm></>;
}

export const ArchivedNote = ({ d }: { d: Person }) => (
  <Alert type="info" showIcon message={<>{localDay(d.archived_at)} <MemberValue object={STUDENT} member="archive_mode" value={d.archive_mode ?? ""} /></>} description="只能查看。要继续办理，请先恢复。" />);

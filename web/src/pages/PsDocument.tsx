// P4 PS 稿件（page-map 第 3 节；工单 08 第 4 段）：上传（文件解析或粘贴 → 顾问核对正文 → 预览 → 上传），版本时间线，
// 版本详情（计数、各回答、是否超长及依据），与上一版的差异，学生核对确认、最终确认及撤销。
// 检查在上传后由后台完成（策略“计数即检查”），页面轮询到状态离开“待检查”或几秒后不再等。
import { AskButton } from "../ask/AskButton";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Alert, Button, Card, Descriptions, Empty, Input, List, Radio, Space, Spin, Tag, Timeline, Typography, Upload } from "antd";
import { get, post } from "../api";
import { ElementName, MemberLabel, MemberValue } from "../model/labels";
import { ActivityButton, RejectionNote, type Availability, type Rejected } from "../model/actions";

const VERSION = "obj.apply.ps_version";
const ANSWER = "obj.apply.ps_answer";
const OVER = "fact.apply.ps_over_limit";
const A = {
  student: "act.apply.upload_student_edit", manual: "act.apply.upload_manual_draft",
  review: "act.apply.record_student_review", unreview: "act.apply.undo_student_review",
  final: "act.apply.record_final_confirmation", unfinal: "act.apply.undo_final_confirmation",
};
const PATH: Record<string, string> = { [A.student]: "student-edits", [A.manual]: "manual-drafts" };
const STATUS_COLOR: Record<string, string> = { pending_check: "default", check_passed: "blue", check_failed: "red",
  student_final_confirmed: "green" };

type Answer = { seq: number; answer_text: string; word_count: number };
type OverLimit = { value: string; basis: Record<string, unknown>; computed_at?: string } | null;
type VersionRow = { id: string; version_no: number; origin: string; language: string; status: string; word_count: number;
  char_count: number; student_reviewed_on: string | null; created_at: string; is_current: boolean; actions: Record<string, Availability> };
type Overview = { document: string | null; versions: VersionRow[]; actions: Record<string, Availability> };
type Version = Omit<VersionRow, "is_current" | "actions"> & { body: string; answers: Answer[]; over_limit: OverLimit };
type Preview = { language: string; word_count: number; char_count: number; answers: Answer[]; over_limit: OverLimit };
type Change = { op: "equal" | "delete" | "insert"; text: string };

export function PsDocument() {
  const { id } = useParams();
  const [o, setO] = useState<Overview | null | undefined>(undefined);
  const [open, setOpen] = useState<string | null>(null);
  const load = () => get<Overview>(`/api/applications/${id}/ps`).then((x) => {
    setO(x);
    if (x && !open && x.versions.length) setOpen(x.versions[0].id);
    return x;
  });
  useEffect(() => { load(); }, [id]);
  // 上传后等后台检查：每 2 秒刷新，当前版本离开“待检查”或 20 秒后停止
  const waitCheck = (vid: string) => {
    setOpen(vid);
    let n = 0;
    const tick = async () => {
      const x = await load();
      const v = x?.versions.find((y) => y.id === vid);
      if (v?.status === "pending_check" && ++n < 10) setTimeout(tick, 2000);
    };
    tick();
  };
  if (o === undefined) return <Spin />;
  if (o === null) return <Empty description="没有这个申请" />;
  return (
    <Space direction="vertical" size="large" style={{ width: "100%" }}>
      <Space><Link to={`/applications/${id}`}>← 申请详情</Link><AskButton object="obj.apply.application" id={id!} /></Space>
      <UploadCard appId={id!} actions={o.actions} onUploaded={waitCheck} />
      <Card title="版本">
        {o.versions.length === 0 ? <Empty description="还没有版本" /> : (
          <div style={{ display: "flex", gap: 24, alignItems: "flex-start" }}>
            <Timeline style={{ minWidth: 260, paddingTop: 8 }} items={o.versions.map((v) => ({
              color: STATUS_COLOR[v.status] === "default" ? "gray" : STATUS_COLOR[v.status],
              children: (
                <a onClick={() => setOpen(v.id)} style={{ fontWeight: v.id === open ? 600 : 400 }} data-testid={`version-${v.version_no}`}>
                  第 {v.version_no} 版 <MemberValue object={VERSION} member="origin" value={v.origin} />
                  {v.is_current && <Tag style={{ marginLeft: 6 }}>当前</Tag>}
                  <div><MemberValue object={VERSION} member="status" value={v.status} tag /> {v.word_count} 词</div>
                </a>),
            }))} />
            <div style={{ flex: 1 }}>
              {open && <VersionView key={open} id={open} row={o.versions.find((v) => v.id === open)} onChange={load} />}
            </div>
          </div>
        )}
      </Card>
    </Space>
  );
}

/** 上传：选文件（解析出正文）或直接粘贴，顾问核对正文后先预览，再按来源上传。 */
function UploadCard({ appId, actions, onUploaded }: { appId: string; actions: Record<string, Availability>; onUploaded: (vid: string) => void }) {
  const [body, setBody] = useState("");
  const [file, setFile] = useState<string | null>(null);
  const [parsing, setParsing] = useState(false);
  const [origin, setOrigin] = useState(A.student);
  const [pv, setPv] = useState<Preview | null>(null);
  const [rejected, setRejected] = useState<Rejected | null>(null);

  const pick = async (f: File) => {
    setRejected(null); setPv(null); setParsing(true);
    const r = await fetch(new Request(new URL(`/api/files?name=${encodeURIComponent(f.name)}&vision=true`, window.location.origin), {
      method: "POST", headers: { "content-type": f.type || "application/octet-stream" }, body: f }));
    const data = await r.json().catch(() => ({}));
    if (!r.ok) { setParsing(false); setRejected(data as Rejected); return false; }
    const fid = (data as { id: string }).id;
    setFile(fid);
    for (let n = 0; n < 60; n++) { // 解析在后台完成：最多等两分钟
      const x = await get<{ status: string; text: string | null; task: { status: string } | null }>(`/api/files/${fid}`);
      const t = x?.task?.status;
      if (x?.text) { setBody(x.text); break; }
      if (t && !["pending", "running"].includes(t)) { setRejected({ message: "这个文件读不出文字，请打开原文件，把正文粘贴在下面" }); break; }
      await new Promise((ok) => setTimeout(ok, 2000));
    }
    setParsing(false);
    return false;
  };
  const preview = async () => {
    setRejected(null);
    const [ok, data] = await post<Preview & Rejected>(`/api/applications/${appId}/ps/previews`, { body });
    if (ok) setPv(data); else setRejected(data);
  };
  const upload = async () => {
    setRejected(null);
    const answers = pv?.answers.length ? pv.answers.map((a) => a.answer_text) : null;
    const [ok, data] = await post<{ written: { ps_version: string[] } } & Rejected>(
      `/api/applications/${appId}/ps/${PATH[origin]}`, { body, answers, file });
    if (!ok) return setRejected(data);
    setBody(""); setFile(null); setPv(null);
    onUploaded(data.written.ps_version[0]);
  };

  return (
    <Card title="上传新版本">
      <Space direction="vertical" style={{ width: "100%" }}>
        <Space wrap>
          <Radio.Group value={origin} onChange={(e) => setOrigin(e.target.value)} options={[A.student, A.manual].map((x) => ({
            value: x, label: <ElementName id={x} />, disabled: actions[x] && !actions[x].ok }))} />
          <Upload accept=".pdf,.docx,.txt,.jpg,.jpeg,.png" showUploadList={false} beforeUpload={pick}>
            <Button loading={parsing}>选择文件</Button>
          </Upload>
          <Typography.Text type="secondary">只上传英文稿；读出的正文先在下面核对，也可以直接粘贴。</Typography.Text>
        </Space>
        <Input.TextArea aria-label="正文" rows={8} value={body} onChange={(e) => { setBody(e.target.value); setPv(null); }}
          placeholder="稿件正文" />
        <Space>
          <Button disabled={!body.trim()} onClick={preview}>预览</Button>
          <ActivityButton id={origin} actions={actions} type="primary" disabled={!pv} onClick={upload}>上传</ActivityButton>
          {!pv && body.trim() && <Typography.Text type="secondary">先预览，核对切分和计数后再上传</Typography.Text>}
        </Space>
        {pv && <PreviewView pv={pv} />}
        <RejectionNote r={rejected} />
      </Space>
    </Card>
  );
}

function PreviewView({ pv }: { pv: Preview }) {
  return (
    <Alert type={pv.over_limit?.value === "是" ? "warning" : "info"} data-testid="preview" message={
      <Space wrap>
        <span>预览：{pv.word_count} 词 · {pv.char_count} 字符</span>
        <span><ElementName id={OVER} />：{pv.over_limit?.value}</span>
        {pv.language !== "英文" && <Tag color="red">看起来是{pv.language}稿，发布 1 只上传英文稿</Tag>}
      </Space>}
      description={<Space direction="vertical" style={{ width: "100%" }}>
        <Basis basis={pv.over_limit?.basis} />
        {pv.answers.length > 0 && <Answers answers={pv.answers} />}
      </Space>} />
  );
}

export function Basis({ basis }: { basis?: Record<string, unknown> }) {
  if (!basis || !Object.keys(basis).length) return null;
  return <Typography.Text type="secondary">依据：{Object.entries(basis).map(([k, v]) => `${k} ${v}`).join("；")}</Typography.Text>;
}

function Answers({ answers }: { answers: Answer[] }) {
  return (
    <List size="small" bordered dataSource={answers} renderItem={(a) => (
      <List.Item>
        <Space direction="vertical" size={0} style={{ width: "100%" }}>
          <Typography.Text strong><MemberLabel object={ANSWER} member="seq" /> {a.seq} · {a.word_count} 词</Typography.Text>
          <Typography.Paragraph style={{ whiteSpace: "pre-wrap", marginBottom: 0 }} ellipsis={{ rows: 3, expandable: true }}>
            {a.answer_text}</Typography.Paragraph>
        </Space>
      </List.Item>)} />
  );
}

function VersionView({ id, row, onChange }: { id: string; row?: VersionRow; onChange: () => void }) {
  const [v, setV] = useState<Version | null>(null);
  const [diff, setDiff] = useState<{ against: string | null; changes: Change[] } | null>(null);
  const [rejected, setRejected] = useState<Rejected | null>(null);
  useEffect(() => { get<Version>(`/api/ps-versions/${id}`).then(setV); }, [id, row?.status, row?.student_reviewed_on]);
  if (!v) return <Spin />;
  const run = async (path: string) => {
    setRejected(null);
    const [ok, data] = await post<Rejected>(`/api/ps-versions/${id}/${path}`);
    if (!ok) setRejected(data); else onChange();
  };
  const act = row?.actions ?? {};
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Descriptions size="small" column={3} items={[
        { key: "s", label: <MemberLabel object={VERSION} member="status" />, children: <MemberValue object={VERSION} member="status" value={v.status} tag /> },
        { key: "w", label: <MemberLabel object={VERSION} member="word_count" />, children: v.word_count },
        { key: "c", label: <MemberLabel object={VERSION} member="char_count" />, children: v.char_count },
        { key: "o", label: <ElementName id={OVER} />, children: v.over_limit ? v.over_limit.value : "检查中…" },
        { key: "r", label: <MemberLabel object={VERSION} member="student_reviewed_on" />,
          children: <MemberValue object={VERSION} member="student_reviewed_on" value={v.student_reviewed_on} /> },
      ]} />
      {v.status === "pending_check" && v.over_limit?.value === "不判定" &&
        <Alert type="warning" showIcon message="长度要求还不可用（未查明或待核对），版本停在待检查；到项目详情核对长度要求后会自动重查" />}
      <Basis basis={v.over_limit?.basis} />
      <Space wrap>
        {v.student_reviewed_on
          ? <ActivityButton id={A.unreview} actions={act} size="small" onClick={() => run("undo-student-review")} />
          : <ActivityButton id={A.review} actions={act} size="small" onClick={() => run("record-student-review")} />}
        {v.status === "student_final_confirmed"
          ? <ActivityButton id={A.unfinal} actions={act} size="small" onClick={() => run("undo-final-confirmation")} />
          : <ActivityButton id={A.final} actions={act} size="small" type="primary" onClick={() => run("record-final-confirmation")} />}
        <Button size="small" onClick={() => (diff ? setDiff(null) : get<typeof diff>(`/api/ps-versions/${id}/diff`).then(setDiff))}>
          {diff ? "看正文" : "与上一版比较"}
        </Button>
      </Space>
      <RejectionNote r={rejected} />
      {v.answers.length > 0 && !diff && <Answers answers={v.answers} />}
      {diff ? (diff.against === null ? <Typography.Text type="secondary">这是第一版，没有可比较的</Typography.Text> : (
        <Typography.Paragraph data-testid="diff" style={{ whiteSpace: "pre-wrap" }}>
          {diff.changes.map((c, i) => c.op === "equal" ? <span key={i}>{c.text} </span>
            : c.op === "delete" ? <del key={i} style={{ background: "#ffebe9" }}>{c.text} </del>
            : <ins key={i} style={{ background: "#dafbe1", textDecoration: "none" }}>{c.text} </ins>)}
        </Typography.Paragraph>))
        : v.answers.length === 0 && <Typography.Paragraph style={{ whiteSpace: "pre-wrap" }}>{v.body}</Typography.Paragraph>}
    </Space>
  );
}

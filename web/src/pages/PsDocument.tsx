// PS 稿件页（画板“R1 PS 稿件页”；US-0711）：顶部切换版本、给出一个下一步，其余操作在“更多”；左边正文或两稿差异，
// 右边长度检查、学生确认、版本信息。上传：文件解析或粘贴 → 顾问核对正文 → 预览 → 上传。
// 检查在上传后由后台完成（策略“计数即检查”），页面轮询到状态离开“待检查”或几秒后不再等。
import { AskButton } from "../ask/AskButton";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Alert, Button, Card, Descriptions, Empty, Input, List, Dropdown, Radio, Select, Space, Spin, Tag, Typography, Upload,
  type MenuProps } from "antd";
import { get, post } from "../api";
import { ElementName, MemberLabel, MemberValue } from "../model/labels";
import { ActivityButton, RejectionNote, type Availability, type Rejected } from "../model/actions";
import { RoundWindow, type Application } from "./ApplicationDetail";
import { STATUS_COLOR, STEPS, type Next } from "./steps";
import { localTime } from "../model/time";
import { PageFrame } from "./PageFrame";

const VERSION = "obj.apply.ps_version";
const ANSWER = "obj.apply.ps_answer";
const OVER = "fact.apply.ps_over_limit";
const A = {
  student: "act.apply.upload_student_edit", manual: "act.apply.upload_manual_draft",
  review: "act.apply.record_student_review", unreview: "act.apply.undo_student_review",
  final: "act.apply.record_final_confirmation", unfinal: "act.apply.undo_final_confirmation",
};
const PATH: Record<string, string> = { [A.student]: "student-edits", [A.manual]: "manual-drafts" };
const ADDED = { background: "#dafbe1", textDecoration: "none" }, REMOVED = { background: "#ffebe9" };

type Answer = { seq: number; answer_text: string; word_count: number };
type OverLimit = { value: string; basis: Record<string, unknown>; computed_at?: string } | null;
type VersionRow = { id: string; version_no: number; origin: string; language: string; status: string; word_count: number;
  char_count: number; student_reviewed_on: string | null; created_at: string; is_current: boolean; actions: Record<string, Availability> };
type Overview = { document: string | null; next: Next | null; versions: VersionRow[]; actions: Record<string, Availability> };
type Version = Omit<VersionRow, "is_current" | "actions"> & { body: string; answers: Answer[]; over_limit: OverLimit; file: { id: string; name: string } | null };
type Preview = { language: string; word_count: number; char_count: number; answers: Answer[]; over_limit: OverLimit };
type Change = { op: "equal" | "delete" | "insert"; text: string };

export function PsDocument() {
  const { id } = useParams();
  const [o, setO] = useState<Overview | null | undefined>(undefined);
  const [app, setApp] = useState<Application | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [rejected, setRejected] = useState<Rejected | null>(null);
  const load = () => get<Overview>(`/api/applications/${id}/ps`).then((x) => {
    setO(x);
    if (x && !open && x.versions.length) setOpen(x.versions[0].id);
    return x;
  });
  useEffect(() => { load(); get<Application>(`/api/applications/${id}`).then(setApp); }, [id]);
  // 上传后等后台检查：每 2 秒刷新，当前版本离开“待检查”或 20 秒后停止
  const waitCheck = (vid: string) => {
    setOpen(vid);
    setUploading(false);
    let n = 0;
    const tick = async () => {
      const x = await load();
      const v = x?.versions.find((y) => y.id === vid);
      if (v?.status === "pending_check" && ++n < 10) setTimeout(tick, 2000);
    };
    tick();
  };
  const run = async (vid: string, path: string) => {
    setRejected(null);
    const [ok, data] = await post<Rejected>(`/api/ps-versions/${vid}/${path}`);
    if (!ok) setRejected(data); else load();
  };
  if (o === undefined) return <Spin />;
  if (o === null) return <Empty description="没有这个申请" />;
  const shown = o.versions.find((v) => v.id === open);
  return (
    <PageFrame title="PS 稿件"
      subtitle={app && <><span>{app.student_name} · {app.school_name} {app.program_name}</span> · {app.season} · <Link
        to={`/applications/${id}`}>申请详情</Link> · <Link to={`/programs/${app.program_id}`}>项目要求</Link></>}
      actions={<>{app && <RoundWindow round={app.target_round} window={app.round_window} />}
        <AskButton object="obj.apply.application" id={id!} name={app ? `${app.student_name} · ${app.program_name}` : undefined} /></>}>
      <Card size="small">
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
          {o.versions.length === 0 && <Typography.Text type="secondary">还没有稿件</Typography.Text>}
          {[...o.versions].reverse().map((v) => (
            <Button key={v.id} type={v.id === open ? "primary" : "default"} ghost={v.id === open} style={{ height: "auto", display: "block", textAlign: "left" }}
              onClick={() => setOpen(v.id)} data-testid={`version-${v.version_no}`}>
              <div>第 {v.version_no} 稿{v.is_current && " · 当前"}</div>
              <div style={{ fontSize: 12 }}><MemberValue object={VERSION} member="origin" value={v.origin} /> · <MemberValue
                object={VERSION} member="status" value={v.status} />{v.student_reviewed_on && " · 学生已核对"}</div>
            </Button>))}
          <span style={{ flex: 1 }} />
          <NextStep next={o.next} appId={id!} app={app} current={o.versions[0]} upload={() => setUploading(true)} run={run} />
          <More shown={shown} actions={o.actions} upload={() => setUploading(true)} run={run} />
        </div>
        <RejectionNote r={rejected} />
      </Card>
      {(uploading || o.versions.length === 0) && <UploadCard appId={id!} actions={o.actions} onUploaded={waitCheck}
        onClose={o.versions.length ? () => setUploading(false) : undefined} />}
      {shown && <VersionView key={shown.id} row={shown} versions={o.versions} />}
    </PageFrame>
  );
}

type Run = (vid: string, path: string) => void;

/** 顶部唯一的下一步（US-0711-AC4）：由后端按状态给出，只是建议；去别的页面做的给链接。 */
function NextStep({ next, appId, app, current, upload, run }: { next: Next | null; appId: string; app: Application | null;
  current?: VersionRow; upload: () => void; run: Run }) {
  if (!next || !app) return next ? null : <Typography.Text type="secondary">申请已递交或已放弃，没有下一步</Typography.Text>;
  const hint = STEPS[next.step][0](next.count);
  const act = (aid: string, path: string, name: string) => (
    <ActivityButton id={aid} actions={current!.actions} type="primary" onClick={() => run(current!.id, path)}>{name}</ActivityButton>);
  const go = (to: string, name: string) => <Link to={to}><Button type="primary" tabIndex={-1}>{name}</Button></Link>;
  const button = {
    upload_first: null, wait_check: null, // 上传表已经展开；检查由系统自动做
    fix_limit: go(`/programs/${app.program_id}`, "去补充项目要求"),
    upload_shorter: <Button type="primary" onClick={upload}>上传新稿</Button>,
    record_review: current && act(A.review, "record-student-review", "学生已核对"),
    record_final: current && act(A.final, "record-final-confirmation", "学生已定稿"),
  }[next.step];
  return <><Typography.Text type="secondary">下一步：{hint}</Typography.Text>
    {button === undefined ? go(`/applications/${appId}`, "去申请材料清单") : button}</>;
}

/** 其余操作：对正在看的这一稿记录或撤销；能不能做由接口给出。 */
function More({ shown, actions, upload, run }: { shown?: VersionRow; actions: Record<string, Availability>; upload: () => void; run: Run }) {
  const off = (x?: Availability) => x !== undefined && !x.ok;
  const item = (aid: string, path: string, name: string) => ({ key: aid, label: name, disabled: off(shown!.actions[aid]), onClick: () => run(shown!.id, path) });
  const items: MenuProps["items"] = [
    ...(shown ? [{ key: "v", type: "group" as const, label: `第 ${shown.version_no} 稿`, children: [
      shown.student_reviewed_on ? item(A.unreview, "undo-student-review", "撤销学生核对") : item(A.review, "record-student-review", "学生已核对"),
      shown.status === "student_final_confirmed" ? item(A.unfinal, "undo-final-confirmation", "撤销学生定稿")
        : item(A.final, "record-final-confirmation", "学生已定稿"),
    ] }] : []),
    { key: "upload", label: "上传新稿", disabled: off(actions[A.student]) && off(actions[A.manual]), onClick: upload },
  ];
  return <Dropdown menu={{ items }} trigger={["click"]}><Button>更多 ▾</Button></Dropdown>;
}

/** 上传：选文件（解析出正文）或直接粘贴，顾问核对正文后先预览，再按来源上传。 */
function UploadCard({ appId, actions, onUploaded, onClose }: { onClose?: () => void; appId: string; actions: Record<string, Availability>; onUploaded: (vid: string) => void }) {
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
    <Card title="上传新稿" extra={onClose && <Button type="link" size="small" onClick={onClose}>收起</Button>}>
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
  return <Typography.Text type="secondary">依据：{Object.entries(basis).map(([k, v]) => `${k}：${v}`).join("；")}</Typography.Text>;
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

/** 一稿的内容：左边正文或与另一稿的差异（默认与上一稿，US-0711-AC3），右边长度检查、学生确认、版本信息。 */
function VersionView({ row, versions }: { row: VersionRow; versions: VersionRow[] }) {
  const [v, setV] = useState<Version | null>(null);
  const [against, setAgainst] = useState(versions.find((x) => x.version_no < row.version_no)?.id ?? "");
  const [diff, setDiff] = useState<Change[] | null>(null);
  const id = row.id;
  const other = versions.find((x) => x.id === against);
  // 总是从旧到新比较：看旧稿时选了新稿，也是“旧稿改成了新稿”
  const [from, to] = other && other.version_no > row.version_no ? [row, other] : [other, row];
  useEffect(() => { get<Version>(`/api/ps-versions/${id}`).then(setV); }, [id, row.status, row.student_reviewed_on]);
  useEffect(() => {
    let live = true;
    setDiff(null);
    if (from) get<{ changes: Change[] }>(`/api/ps-versions/${to.id}/diff?against=${from.id}`).then((x) => { if (live) setDiff(x?.changes ?? []); });
    return () => { live = false; };
  }, [id, against]);
  if (!v) return <Spin />;
  const space = (t: string) => (t.endsWith("\n") ? t : `${t} `);
  return (
    <div style={{ display: "flex", gap: 16, flexWrap: "wrap", alignItems: "flex-start" }}>
      <Card size="small" style={{ flex: "1 1 520px", minWidth: 0 }} title={`第 ${v.version_no} 稿 · ${v.word_count} 词 · ${v.char_count} 字符`}
        extra={<Space>比较<Select aria-label="比较" size="small" style={{ width: 130 }} value={against} onChange={setAgainst} options={[
          { value: "", label: "不比较" },
          ...versions.filter((x) => x.id !== id).map((x) => ({ value: x.id, label: `与第 ${x.version_no} 稿` }))]} /></Space>}>
        {from ? (!diff ? <Spin /> : <>
          <Typography.Paragraph type="secondary">从第 {from.version_no} 稿到第 {to.version_no} 稿：<ins style={ADDED}>新增</ins> <del style={REMOVED}>删除</del></Typography.Paragraph>
          <Typography.Paragraph data-testid="diff" style={{ whiteSpace: "pre-wrap" }}>
            {diff.map((c, i) => c.op === "equal" ? <span key={i}>{space(c.text)}</span>
              : c.op === "delete" ? <del key={i} style={REMOVED}>{space(c.text)}</del> : <ins key={i} style={ADDED}>{space(c.text)}</ins>)}
          </Typography.Paragraph></>)
          : v.answers.length > 0 ? <Answers answers={v.answers} />
          : <Typography.Paragraph style={{ whiteSpace: "pre-wrap" }}>{v.body}</Typography.Paragraph>}
      </Card>
      <Space direction="vertical" size="middle" style={{ flex: "1 1 320px", minWidth: 0 }}>
        <Card size="small" title="长度检查">
          <Space direction="vertical">
            <Space><Tag color={STATUS_COLOR[v.status]}><MemberValue object={VERSION} member="status" value={v.status} /></Tag>
              <span><ElementName id={OVER} />：{v.over_limit ? v.over_limit.value : "检查中…"}</span></Space>
            <Basis basis={v.over_limit?.basis} />
            {v.status === "pending_check" && v.over_limit?.value === "不判定" &&
              <Alert type="warning" showIcon message="长度要求还不可用（未查明或待核对），版本停在待检查；到项目详情核对长度要求后会自动重查" />}
          </Space>
        </Card>
        <Card size="small" title="学生确认">
          <Descriptions size="small" column={1} items={[
            { key: "r", label: <MemberLabel object={VERSION} member="student_reviewed_on" />,
              children: <MemberValue object={VERSION} member="student_reviewed_on" value={v.student_reviewed_on} /> },
            { key: "f", label: "学生定稿", children: v.status === "student_final_confirmed" ? "已定稿" : "还没有" },
          ]} />
        </Card>
        <Card size="small" title="版本信息" data-testid="version-info">
          <Descriptions size="small" column={1} items={[
            { key: "o", label: <MemberLabel object={VERSION} member="origin" />, children: <MemberValue object={VERSION} member="origin" value={v.origin} /> },
            { key: "s", label: "原始文件", children: v.file ? <a href={`/api/files/${v.file.id}/content`}>{v.file.name}</a> : "没有原始文件（粘贴的正文）" },
            { key: "t", label: "上传时间", children: localTime(v.created_at) },
          ]} />
        </Card>
      </Space>
    </div>
  );
}

// P2 学生详情（画板“R1 学生背景与资料”；工单 07）：概览、背景与资料、申请、文书四个标签。背景与资料：背景事实按类别，每条附依据的原文与更正记录；提取背景事实（粘贴文本或上传文件），
// AI 草稿逐条确认或丢弃（执行前确认，Q-142、Q-238）。名称、取值名称从模型标签取。
import { localDay as day } from "../model/time";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Alert, Button, Card, Collapse, Empty, Input, List, Segmented, Select, Result, Skeleton, Space, Tabs, Tag, Typography, Upload } from "antd";
import { post, upload as send } from "../api";
import { useGet } from "../data";
import { useUrl } from "../url";
import { Editable, Only, ViewOnly, useCan, useMay } from "../me";
import { ElementName, MemberLabel, MemberValue, useLabels } from "../model/labels";
import { AskButton } from "../ask/AskButton";
import { ActivityButton, RejectionNote, type Rejected } from "../model/actions";
import { settled, TaskProgress, type Task } from "./TaskProgress";
import { STUDENT } from "./StudentList";
import { StudentApplications } from "./StudentApplications";
import { StudentDocuments, StudentOverview } from "./StudentOverview";
import { ARCHIVE, ArchivedNote, ArchiveStudent, DELETE, DeleteStudent, RESTORE, RestoreStudent, StudentInfo, type Archived } from "../components/student";
import { StudentTabs, studentPath, useStudentTabs } from "./StudentTabs";
import { Columns, Missing, PageFrame, PageLoading } from "./PageFrame";

const FACT = "obj.apply.background_fact";
const TEXT = "obj.apply.background_source_text";
const EXTRACT = "act.apply.extract_background_facts";
const RECORD = "act.apply.record_background_fact", CORRECT = "act.apply.correct_background_fact", INTENTION = "act.apply.record_intention";
const GRADE = "grade";

type Fact = Record<string, unknown> & {
  id: string; fact_no: string; category: string; content: string; source: string; provenance: string | null; score_item: string | null;
  score: number | null; test_date: string | null; test_module: string | null; report_number: string | null; corrections: { corrected_at: string; old_content: string; new_content: string }[];
  source_texts: string[]; row_version: number;
};
type SourceText = { id: string; pasted_at: string; text: string; source: string; file: string | null };
type Detail = Archived & {
  id: string; name: string; shown_name: string; created_on: string; study_status: string; responsible_consultant: string; editable?: boolean;
  applicant_type: string; surname_en: string | null; given_name_en: string | null; row_version: number;
  facts: { category: string; facts: Fact[] }[]; source_texts: SourceText[]; drafts: { id: string; created_at: string }[];
};
type Item = {
  关系: string; 依据片段: string | null; 关联事实: string | null; 可能重复: string; status: string; 可能传错了文件?: boolean;
  旧值?: { 分值: number | null; 考试日期: string | null } | null; fact: Record<string, unknown>;
};
type Draft = { id: string; status: string; content: { items: Item[]; 待追问: string[]; 给你的事项: string[]; 编造请求: string[]; 文件: string | null } };

const two = (n: number) => String(n).padStart(2, "0");
/** 本地时间到分钟（接口给的是带时区的时间）。 */
const minute = (t: string) => {
  const d = new Date(t);
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}`;
};

/** 提交；成功返回 null，被拦下返回说明。 */
async function submit(path: string, body: unknown, version?: number): Promise<Rejected | null> {
  const [ok, data] = await post<Rejected>(path, body, version);
  return ok ? null : data;
}

export function StudentDetail() {
  const { id, tab = "" } = useParams();
  const d = useGet<Detail>(`/api/students/${id}`);
  const allowed = useStudentTabs().some((x) => x.key === tab);
  const may = { archive: useMay(ARCHIVE), restore: useMay(RESTORE), remove: useMay(DELETE) }; // 不按归属，在 Editable 外面取
  if (d === undefined) return <PageLoading />;
  if (d === null) return <Missing path={`/api/students/${id}`} text="没有这个学生" />;
  const go = (to: string, name: string) => <Link to={studentPath(d.id, to)}><Button tabIndex={-1}>{name}</Button></Link>;

  return (
    <Editable when={d.editable}><PageFrame title={d.shown_name} subtitle={<><MemberValue object={STUDENT} member="study_status" value={d.study_status} /> · <MemberValue object={STUDENT} member="applicant_type" value={d.applicant_type} /> · <MemberLabel
      object={STUDENT} member="created_on" /> {d.created_on} · <MemberLabel object={STUDENT} member="responsible_consultant" /> {d.responsible_consultant}</>}
      actions={d.status === "archived" ? <>{may.restore && <RestoreStudent d={d} />}{may.remove && <DeleteStudent d={d} />}</> : <><ViewOnly when={d.editable} /><StudentInfo d={d} />{may.archive && <ArchiveStudent d={d} />}<AskButton object="obj.apply.student" id={d.id} name={d.shown_name} />
        {tab !== "background" && <Only activity={EXTRACT}>{go("background", "录入背景与成绩")}</Only>}
        {tab !== "applications" && <Only activity={INTENTION} permission="application:read">{go("applications", "添加申请项目")}</Only>}</>}
      tabs={<StudentTabs studentId={d.id} active={tab} />}>
      {d.status === "archived" && <ArchivedNote d={d} />}
      {!allowed ? <Result status="403" title="没有权限" subTitle="这个账号不能查看这一部分" /> : tab === "applications" ? <StudentApplications studentId={d.id} />
        : tab === "documents" ? <StudentDocuments studentId={d.id} />
        : tab === "background" ? <Background d={d} />
        : <StudentOverview studentId={d.id} facts={d.facts} drafts={d.drafts.length} />}
    </PageFrame></Editable>
  );
}

/** 背景与资料：左边待确认的草稿和已有的背景事实，右边录入和原文。 */
function Background({ d }: { d: Detail }) {
  const [{ category: only }, setUrl] = useUrl();
  const texts = Object.fromEntries(d.source_texts.map((t) => [t.id, t]));
  const byNo = Object.fromEntries(d.facts.flatMap((g) => g.facts).map((f) => [f.fact_no, f]));
  const names = useLabels().members[`${FACT}/category`]?.values ?? {};
  const groups = d.facts.filter((g) => g.facts.length);
  const shown = groups.some((g) => g.category === only) ? groups.filter((g) => g.category === only) : groups;
  return (
    <Columns left={<>
      {d.drafts.map((x) => <DraftReview key={x.id} id={x.id} studentId={d.id} byNo={byNo} />)}
      {groups.length > 0 && <Segmented style={{ alignSelf: "flex-start" }} value={shown === groups ? "" : only} onChange={(v) => setUrl({ category: String(v) })} options={[
        { value: "", label: `全部 ${groups.reduce((n, g) => n + g.facts.length, 0)}` },
        ...groups.map((g) => ({ value: g.category, label: `${names[g.category] ?? g.category} ${g.facts.length}` }))]} />}
      {groups.length === 0 ? <Card title={<ElementName id={FACT} />}><Empty description="还没有背景事实" /></Card> : shown.map((g) => (
        <Card key={g.category} data-testid={`category-${g.category}`} title={<MemberValue object={FACT} member="category" value={g.category} />}>
          <List size="small" dataSource={g.facts} renderItem={(f) => <FactRow f={f} texts={texts} />} />
        </Card>))}
    </>} right={<>
      <Only activity={EXTRACT}><Extraction studentId={d.id} /></Only>
      <Card title={<ElementName id={TEXT} />}>
        {d.source_texts.length === 0 ? <Empty description="还没有原文" /> : (
          <Collapse size="small" items={d.source_texts.map((t) => ({
            key: t.id,
            label: <Space wrap>{minute(t.pasted_at)}<MemberValue object={TEXT} member="source" value={t.source} tag />
              {t.file && <a href={`/api/files/${t.file}/content`} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>原始文件</a>}</Space>,
            children: <Typography.Paragraph style={{ whiteSpace: "pre-wrap", marginBottom: 0 }}>{t.text}</Typography.Paragraph>,
          }))} />
        )}
      </Card>
    </>} />
  );
}

/** 成绩单上的考试类别和编号；没读到的不显示。 */
function Report({ fact }: { fact: Record<string, unknown> }) {
  return <>{["test_module", "report_number"].filter((m) => fact[m]).map((m) => (
    <span key={m}><MemberLabel object={FACT} member={m} />：<MemberValue object={FACT} member={m} value={String(fact[m])} /></span>))}</>;
}

function FactRow({ f, texts }: { f: Fact; texts: Record<string, SourceText> }) {
  const grade = f.category === GRADE;
  return (
    <List.Item>
      <Space direction="vertical" size={2} className="fact-row" style={{ width: "100%", minWidth: 0 }}>
        <Space wrap>
          <Tag>{f.fact_no}</Tag>
          <span>{f.content}</span>
          {grade && <span><MemberLabel object={FACT} member="test_date" />：{day(f.test_date)}</span>}
          {grade && <Report fact={f} />}
          <MemberValue object={FACT} member="source" value={f.source} tag />
        </Space>
        {f.provenance && <Typography.Text type="secondary">“{f.provenance}”</Typography.Text>}
        {f.source_texts.map((t) => texts[t] && (
          <Typography.Text key={t} type="secondary" ellipsis className="fact-basis">
            依据：{minute(texts[t].pasted_at)} {texts[t].text.slice(0, 60)}
          </Typography.Text>
        ))}
        {f.corrections.map((c) => (
          <Typography.Text key={c.corrected_at} type="secondary">{minute(c.corrected_at)} 由“{c.old_content}”改为“{c.new_content}”</Typography.Text>
        ))}
      </Space>
    </List.Item>
  );
}

/** 提取背景事实：粘贴文本，或上传文件（成绩单允许送能看图的大模型，其他材料不允许，架构设计 9.3）。 */
function Extraction({ studentId }: { studentId: string }) {
  const files = useCan()("file:upload");
  const [text, setText] = useState("");
  const [task, setTask] = useState<string | null>(null);
  const [fileTask, setFileTask] = useState<string | null>(null);
  const [rejected, setRejected] = useState<Rejected | null>(null);

  const extract = async (body: { text: string } | { file: string }) => {
    setRejected(null);
    const [ok, data] = await post<{ task: string } & Rejected>(`/api/students/${studentId}/fact-extractions`, body);
    if (!ok) return setRejected(data);
    setTask(data.task);
    if ("text" in body) setText((now) => (now === body.text ? "" : now)); // 原文已保存；接着写的不清掉
  };
  const upload = (vision: boolean) => async (file: File) => {
    setRejected(null);
    const [ok, data] = await send<{ id: string; task: string } & Rejected>(file, vision);
    if (!ok) { setRejected(data); return false; }
    setFileTask(data.task);
    await extract({ file: data.id });
    return false;
  };

  return (
    <Card title={<ElementName id={EXTRACT} />}>
      <Tabs items={[
        { key: "text", label: "粘贴文本", children: (
          <Space direction="vertical" style={{ width: "100%" }}>
            <Input.TextArea rows={5} value={text} onChange={(e) => setText(e.target.value)}
              placeholder="粘贴微信聊天记录、口述转文字、简历文字等，AI 整理成背景事实草稿，逐条确认后才保存" />
            <ActivityButton id={EXTRACT} type="primary" disabled={!text.trim()} onClick={() => extract({ text })} />
          </Space>) },
        ...(files ? [{ key: "grade", label: "上传成绩单", children: (
          <Space direction="vertical">
            <Typography.Text type="secondary">雅思成绩单（PDF 或照片）。成绩只从成绩文件读，口述的成绩不提取。</Typography.Text>
            <Upload accept=".pdf,.jpg,.jpeg,.png" showUploadList={false} beforeUpload={upload(true)}><Button>选择文件</Button></Upload>
          </Space>) },
        { key: "file", label: "上传其他材料", children: (
          <Space direction="vertical">
            <Typography.Text type="secondary">简历、证书、实习证明等（PDF、Word、图片）。扫描件读不出文字时，需要粘贴正文。</Typography.Text>
            <Upload accept=".pdf,.docx,.jpg,.jpeg,.png,.txt" showUploadList={false} beforeUpload={upload(false)}><Button>选择文件</Button></Upload>
          </Space>) }] : []),
      ]} />
      {fileTask && <FileParse taskId={fileTask} />}
      {task && <TaskProgress key={task} id={task} />}
      <RejectionNote r={rejected} />
    </Card>
  );
}

/** 文件解析：读不出文字时（任务等待输入）由顾问粘贴正文，续办后提取任务接着执行。 */
function FileParse({ taskId }: { taskId: string }) {
  const task = useGet<Task>(`/api/tasks/${taskId}`, { until: settled });
  const [text, setText] = useState("");
  const [rejected, setRejected] = useState<Rejected | null>(null);
  const may = useCan()("task:retry");
  if (task?.status !== "waiting_input" || !may) return null;
  const save = async () => {
    setRejected(await submit(`/api/tasks/${taskId}/pasted-text`, { text }));
  };
  return (
    <Alert type="warning" showIcon style={{ margin: "12px 0" }} message="这个文件读不出文字，请打开原文件，把正文粘贴在这里"
      description={<Space direction="vertical" style={{ width: "100%" }}>
        <Input.TextArea rows={4} value={text} onChange={(e) => setText(e.target.value)} />
        <Button type="primary" disabled={!text.trim()} onClick={save}>提交正文</Button>
        <RejectionNote r={rejected} />
      </Space>} />
  );
}

const RELATION_COLOR: Record<string, string> = { 新增: "green", 补充已有: "blue", 更正或限定已有: "orange" };

/** AI 草稿：逐条确认（新增和成绩经“录入背景事实”，补充、更正或限定经“更正背景事实”，Q-238）或丢弃。 */
function DraftReview({ id, studentId, byNo }: { id: string; studentId: string; byNo: Record<string, Fact> }) {
  const d = useGet<Draft>(`/api/fact-extractions/${id}`);
  if (!d) return <Skeleton active />;
  const c = d.content;
  const discardAll = () => submit(`/api/fact-extractions/${id}/discard`, {});
  return (
    <Card title={<Space>AI 整理的草稿<Tag color="gold">待确认</Tag></Space>}
      extra={<Only activity={EXTRACT}><Button size="small" onClick={discardAll}>整份丢弃</Button></Only>}>
      {c.编造请求.length > 0 && (
        <Alert data-testid="fabrication" type="error" showIcon style={{ marginBottom: 12 }}
          message="原文中有编造请求：PS 不能写背景事实中没有的经历"
          description={<ul style={{ margin: 0 }}>{c.编造请求.map((x) => <li key={x}>{x}</li>)}</ul>} />
      )}
      <Space direction="vertical" style={{ width: "100%" }}>
        {c.items.map((it, n) => <DraftItem key={n} n={n} it={it} draft={id} studentId={studentId} byNo={byNo} />)}
      </Space>
      {c.待追问.length > 0 && <List size="small" header="待追问" dataSource={c.待追问} renderItem={(x) => <List.Item>{x}</List.Item>} />}
      {c.给你的事项.length > 0 && <List size="small" header="给你的事项" dataSource={c.给你的事项} renderItem={(x) => <List.Item>{x}</List.Item>} />}
    </Card>
  );
}

function DraftItem({ n, it, draft, studentId, byNo }: {
  n: number; it: Item; draft: string; studentId: string; byNo: Record<string, Fact>;
}) {
  const categories = useLabels().members[`${FACT}/category`]?.values ?? {};
  const [category, setCategory] = useState(it.fact.category as string | undefined);
  const [content, setContent] = useState((it.fact.content as string) ?? "");
  const [rejected, setRejected] = useState<Rejected | null>(null);
  const linked = it.关联事实 ? byNo[it.关联事实] : undefined;
  const grade = category === GRADE;
  const correcting = !grade && it.关系 !== "新增" && linked !== undefined;
  const mayConfirm = useMay(correcting ? CORRECT : RECORD);

  if (it.status !== "pending")
    return <Typography.Text type="secondary" data-testid={`draft-item-${n}`}>{it.status === "confirmed" ? "已确认" : "已丢弃"}：{content}</Typography.Text>;

  const confirm = async () => {
    setRejected(null);
    const r = correcting
      ? await submit(`/api/background-facts/${linked!.id}/corrections`,
        { content, provenance: it.fact.provenance ?? null, score: it.fact.score ?? null, draft, item: n }, linked!.row_version)
      : await submit(`/api/students/${studentId}/background-facts`, { ...it.fact, category, content, draft, item: n });
    setRejected(r);
  };
  const discard = () => submit(`/api/fact-extractions/${draft}/discard`, { item: n });

  return (
    <Card size="small" data-testid={`draft-item-${n}`}>
      <Space direction="vertical" style={{ width: "100%" }}>
        <Space wrap>
          <Tag color={RELATION_COLOR[it.关系]}>{it.关系}</Tag>
          {linked && <span>关联事实 {linked.fact_no}：{linked.content}</span>}
          {it.可能重复 === "是" && <Tag color="red">可能重复</Tag>}
        </Space>
        {it.可能传错了文件 && <Alert type="warning" showIcon message="可能传错了文件：新成绩单的考试日期更早，或总分没有提高" />}
        {it.旧值 && (
          <Typography.Text>
            原来 <MemberLabel object={FACT} member="score" /> {it.旧值.分值 ?? "—"}，<MemberLabel object={FACT} member="test_date" /> {it.旧值.考试日期 ?? "—"}
            {" → "}现在 {String(it.fact.score ?? "—")}，{String(it.fact.test_date ?? "—")}
          </Typography.Text>
        )}
        {it.依据片段 && <Typography.Text type="secondary">依据原文：“{it.依据片段}”</Typography.Text>}
        {grade && !it.旧值 && (
          <Space wrap>
            {(["score_item", "score", "test_date", "report_issue_date"] as const).map((m) => (
              <span key={m}><MemberLabel object={FACT} member={m} />：{String(it.fact[m] ?? "—")}</span>
            ))}
          </Space>
        )}
        {grade && <Space wrap><Report fact={it.fact} /></Space>}
        <Space wrap>
          <MemberLabel object={FACT} member="category" />
          <Select style={{ width: 160 }} value={category} placeholder="请选择" disabled={correcting}
            options={Object.entries(categories).map(([value, label]) => ({ value, label }))} onChange={setCategory} />
        </Space>
        <Input.TextArea rows={2} value={content} onChange={(e) => setContent(e.target.value)} />
        <Space>
          {mayConfirm && <Button type="primary" disabled={!category || !content.trim()} onClick={confirm}>确认</Button>}
          <Only activity={EXTRACT}><Button onClick={discard}>丢弃</Button></Only>
          {mayConfirm && <Typography.Text type="secondary">{correcting ? "确认后更正关联事实，留下更正记录" : "确认后录入为背景事实"}</Typography.Text>}
        </Space>
        <RejectionNote r={rejected} />
      </Space>
    </Card>
  );
}

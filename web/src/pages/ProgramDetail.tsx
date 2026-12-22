// P6 项目详情（设计稿“R1 · 项目详情”）：按申请季、分支显示要求，每项附出处；待核对项、冲突、手动修正、变化记录。
// 名称、取值名称、为空时的说法都从模型标签取；按钮可不可用由接口的 actions 给出。
import { localDay as day } from "../model/time";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { Button, Card, Checkbox, Descriptions, Empty, Form, Input, InputNumber, List, Modal, Radio, Segmented, Select, Space, Table, Tag, Typography } from "antd";
import { api, post } from "../api";
import { ElementName, MemberLabel, MemberValue, useLabels } from "../model/labels";
import { ActivityButton, RejectionNote, type Availability, type Rejected } from "../model/actions";
import { ProgramTable, type ListData } from "./ProgramList";
import { Columns, PageFrame, PageLoading } from "./PageFrame";

const REQ = "obj.apply.program_requirement";
const ROUND = "obj.apply.application_round";
const CONFLICT = "obj.apply.requirement_conflict";
const PENDING = "obj.apply.pending_requirement_item";
const CORRECTION = "obj.apply.manual_correction";
const CHANGE = "obj.apply.requirement_change";
const A = {
  correct: "act.apply.record_manual_correction", verifyItem: "act.apply.verify_requirement_item",
  verifyAi: "act.apply.verify_ai_requirement", confirm: "act.apply.confirm_conflict",
};
const PROGRAM = "obj.apply.program";
const SCORE = "obj.apply.language_score_requirement";
const DOCUMENT = "obj.apply.document_requirement";
const SOURCE = "obj.apply.requirement_item_source";
// 显示顺序：概况与费用；门槛、文书；写 PS 用的介绍。取得方式单独放在标题旁
const OVERVIEW = ["study_mode", "teaching_language", "credits", "tuition_fee", "application_fee", "admission_deposit", "scholarships",
  "non_local_limits", "contact_email"];
const ITEMS = ["min_requirements", "general_requirements", "pre_entry_courses", "language_need", "language_requirement", "language_exemption", "interview",
  "ps_answer_mode", "ps_points", "ps_point_word_limit", "ps_word_limit", "ps_char_limit", "ps_limit_certainty", "ps_submission", "ps_extra"];
const INTRODUCTION = ["programme_features", "career_prospects", "curriculum"];
const DETAILS = new Set([...OVERVIEW, "language_need", "language_exemption", "interview", "pre_entry_courses", "programme_features", "career_prospects"]);
const LIMITS = ["ps_word_limit", "ps_char_limit"];
const NO_LIMIT = "没有限制"; // 网申系统没有限制时的修正值（Q-254）

type Acts = Record<string, Availability>;
type Round = { id: string; round_name: string; opens_on: string | null; closes_on: string | null; results_on: string | null; rolling: boolean | null; applicant_scope?: string | null };
type Material = { material: string; category: string; necessity?: string | null; copies?: number | null; note?: string | null };
type Score = { exam: string; min_score: string; validity: string | null; not_accepted: string | null };
type Doc = { document_name: string; necessity: string | null; points: string | null; length_limit: string | null; format: string | null; submission: string | null };
type Pending = { id: string; item: string; reason: string; source_page: string | null; found_at: string; actions: Acts };
type Conflict = { id: string; item: string; found_at: string; official_value: string; manual_value: string; sources_and_times: string; human_confirmation: string | null; actions: Acts };
type Req = Record<string, unknown> & {
  id: string; season: string; stream: string; obtained_by: string; materials: Material[]; language_scores?: Score[]; documents?: Doc[]; rounds: Round[];
  min_conditions?: { score_item: string; min_value: number }[]; sources: { item: string; source_page: string; source_scope?: string | null; quote?: string | null; verified_at: string | null }[]; pending: Pending[]; conflicts: Conflict[];
  manual_corrections: { id: string; corrected_item: string; corrected_value: string; source: string; corrected_at: string }[];
  changes: { item: string; old_value: string | null; new_value: string | null; synced_at: string }[]; actions: Acts;
};
type Detail = { id: string; program_name: string; program_name_en?: string; programme_code?: string | null; offering_unit?: string | null; school_name: string; region: string; program_page: string[]; streams: string[]; requirements: Req[] };

const show = (v: unknown) => (v == null || v === "" ? null : Array.isArray(v) ? v.join("、") : String(v));

// 不在项目要求表上的要求项（同步按子对象比较），名称取子对象或成员的名称
const SUB: Record<string, [string, string?]> = {
  rounds: [ROUND], min_conditions: ["obj.apply.min_condition_item"], materials: [REQ, "required_materials"],
  language_scores: [SCORE], documents: [DOCUMENT], programme_code: [PROGRAM, "programme_code"], offering_unit: [PROGRAM, "offering_unit"],
};

/** 要求项的名称：项目要求的成员，或批次、最低申请条件项等子项。 */
export function ItemName({ item }: { item: string }) {
  const [base, sub_] = item.split(/:(.*)/s);
  if (sub_) return <><ItemName item={base} />（{sub_}）</>;
  const m = useLabels().members[`${REQ}/${item}`];
  if (m) return <MemberLabel object={REQ} member={item} />;
  const sub = SUB[item];
  if (sub) return sub[1] ? <MemberLabel object={sub[0]} member={sub[1]} /> : <ElementName id={sub[0]} />;
  return <span>{item}</span>;
}

/** 提交；成功返回 null，被拦下返回说明。 */
async function submit(path: string, body: unknown, version?: number): Promise<Rejected | null> {
  const [ok, data] = await post<Rejected>(path, body, version);
  return ok ? null : data;
}

export function ProgramDetail() {
  const { id } = useParams();
  const [d, setD] = useState<Detail | null | undefined>(undefined);
  const [season, setSeason] = useState<string>();
  const [stream, setStream] = useState<string>();
  const [correcting, setCorrecting] = useState(false);
  const [siblings, setSiblings] = useState<ListData | null>(null);
  const load = () => api.GET("/api/programs/{id}", { params: { path: { id: id! } } }).then(({ data, response }) => {
    setD(response.ok ? (data as unknown as Detail) : null);
  });
  useEffect(() => { setCorrecting(false); load(); }, [id]);
  useEffect(() => {
    if (d) api.GET("/api/programs", { params: { query: { school: d.school_name } } }).then(({ data }) => setSiblings(data as unknown as ListData));
  }, [d?.school_name]);

  if (d === undefined) return <PageLoading />;
  if (d === null) return <Empty description="没有这个项目" />;
  const seasons = [...new Set(d.requirements.map((q) => q.season))];
  const s = season && seasons.includes(season) ? season : seasons[0];
  const streams = d.requirements.filter((q) => q.season === s).map((q) => q.stream);
  const st = stream !== undefined && streams.includes(stream) ? stream : streams[0];
  const q = d.requirements.find((x) => x.season === s && x.stream === st);
  const school = (siblings?.groups ?? []).flatMap((g) => g.schools.flatMap((x) => x.programs));
  const own = school.find((p) => p.id === d.id)?.college;
  const others = own ? school.filter((p) => p.id !== d.id && p.college === own) : [];  // 没写学院的不列

  return (
    <PageFrame title={`${d.school_name} · ${d.program_name}`}
      subtitle={<><Link to="/programs">项目知识库</Link> › {d.region}{q && ` › ${q.season} · ${q.stream || "不分方向"} · ${q.rounds.length} 个批次`}</>}
      actions={<>
        {seasons.length > 0 && <Segmented options={seasons} value={s} onChange={(v) => setSeason(String(v))} />}
        {streams.length > 1 && <Segmented options={streams.map((x) => ({ label: x || "不分方向", value: x }))} value={st} onChange={(v) => setStream(String(v))} />}
        {(q && byAi(q) ? d.program_page.slice(0, 1) : d.program_page).map((u) => <Typography.Link key={u} href={u} target="_blank" rel="noreferrer">官网页面</Typography.Link>)}
        {q && <ActivityButton id={A.correct} actions={q.actions} type="primary" onClick={() => setCorrecting(true)} />}
      </>}>
      {!q ? <Empty description="还没有取得这个项目的要求" /> : (
        <Columns left={<>
          <Rounds q={q} />
          <Overview d={d} q={q} />
          <Requirement q={q} />
          <Card size="small" title="项目介绍"><Items q={q} items={INTRODUCTION} /></Card>
          <Changes q={q} />
        </>} right={<>
          {correcting && <Correction key={q.id} q={q} reload={load} onClose={() => setCorrecting(false)} />}
          {byAi(q) && <VerifyAi key={`ai-${q.id}`} q={q} reload={load} />}
          <PendingItems q={q} reload={load} />
          <Conflicts q={q} reload={load} />
          {others.length > 0 && (
            <Card size="small" title="同一学院的其他项目"><ProgramTable brief rows={others} /></Card>
          )}
        </>} />
      )}
    </PageFrame>
  );
}

function Rounds({ q }: { q: Req }) {
  const quote = q.sources.find((x) => x.item === "rounds")?.quote;
  return (
    <Card size="small" title={<ElementName id={ROUND} />} extra={<Source q={q} item="rounds" quote={false} />}>
      <Table<Round> size="small" rowKey="id" pagination={false} dataSource={q.rounds} locale={{ emptyText: byAi(q) ? "AI 没找到，以官网为准" : "官网没写" }} columns={[
        { title: <MemberLabel object={ROUND} member="round_name" />, dataIndex: "round_name" },
        ...(q.rounds.some((r) => r.applicant_scope) ? [{ title: <MemberLabel object={ROUND} member="applicant_scope" />, key: "a",
          render: (_: unknown, r: Round) => <MemberValue object={ROUND} member="applicant_scope" value={r.applicant_scope} /> }] : []),
        { title: <MemberLabel object={ROUND} member="opens_on" />, dataIndex: "opens_on", render: day },
        { title: <MemberLabel object={ROUND} member="closes_on" />, key: "c", render: (_, r) => (r.rolling ? <>{day(r.closes_on)} <Tag>滚动录取</Tag></> : day(r.closes_on)) },
        { title: <MemberLabel object={ROUND} member="results_on" />, dataIndex: "results_on", render: day },
      ]} />
      {quote && <Quote text={quote} />}
    </Card>
  );
}

const plain = (s: string) => s.replace(/\s+/g, " ").trim();

/** AI 抽取的依据：官网原文，与值并排。 */
function Quote({ text }: { text: string }) {
  return <div className="source-quote"><MemberLabel object={SOURCE} member="quote" /><Long>{text}</Long></div>;
}

function Source({ q, item, value, quote: withQuote = true }: { q: Req; item: string; value?: string | null; quote?: boolean }) {
  const src = q.sources.find((x) => x.item === item);
  if (!src) return null;
  const quote = withQuote && src.quote && plain(src.quote) !== plain(value ?? show(q[item]) ?? "") ? src.quote : null;  // 原文照录的项，值就是引文，不重复
  return <>
    {quote && <Quote text={quote} />}
    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
      <Typography.Link href={src.source_page} target="_blank" rel="noreferrer">出处</Typography.Link> · {src.verified_at ? <>核实 {day(src.verified_at)}</> : "尚未核实"}
      {src.source_scope === "school" && <> · <MemberValue object={SOURCE} member="source_scope" value="school" /></>}</Typography.Text>
  </>;
}

/** 由 AI 抽取的：没有值只说明 AI 没找到，不等于官网没写。 */
const byAi = (q: Req) => q.obtained_by.startsWith("ai_");

/** 官网原文可能很长：超过几行先收起。 */
function Long({ children }: { children: string }) {
  const [open, setOpen] = useState(false);
  const long = children.length > 360 || children.split("\n").length > 6;
  return <div><div className={long && !open ? "clamp-6" : undefined} style={{ whiteSpace: "pre-wrap" }}>{children}</div>
    {long && <Typography.Link onClick={() => setOpen(!open)}>{open ? "收起" : "展开全文"}</Typography.Link>}</div>;
}

function Items({ q, items, children }: { q: Req; items: string[]; children?: ReactNode }) {
  const pending = new Set(q.pending.map((p) => p.item));
  const corrections = (item: string) => q.manual_corrections.filter((m) => m.corrected_item === item);
  const known = (item: string) => q.sources.some((x) => x.item === item);
  const rows = (children ? [children] : []).flat();
  return (
    <Descriptions column={1} size="small" bordered labelStyle={{ width: 150 }}>
      {rows}
      {items.filter((item) => item !== "general_requirements" || show(q[item]) || pending.has(item)).map((item) => (
        <Descriptions.Item key={item} label={<MemberLabel object={REQ} member={item} />}>
          <Space direction="vertical" size={2} style={{ width: "100%" }}>
            <div>
              {show(q[item]) && !labelled(item) ? <Long>{show(q[item])!}</Long>
                : !show(q[item]) && (pending.has(item) || (DETAILS.has(item) && !known(item) && !byAi(q))) ? <span className="value-empty">还没取得</span>  // 没读到，不等于官网没写
                  : !show(q[item]) && byAi(q) ? <span className="value-empty">AI 没找到，以官网为准</span>
                    : <MemberValue object={REQ} member={item} value={show(q[item])} />}
              {pending.has(item) && show(q[item]) && <Tag color="orange" style={{ marginLeft: 8 }}>本次未核实</Tag>}
              {pending.has(item) && <Tag color="orange" style={{ marginLeft: 8 }}><ElementName id={PENDING} /></Tag>}
            </div>
            {corrections(item).map((m) => (
              <span key={m.id}><Tag color="gold"><ElementName id={CORRECTION} /></Tag>{m.corrected_value}
                <Typography.Text type="secondary" style={{ fontSize: 12 }}> · <MemberValue object={CORRECTION} member="source" value={m.source} /> · {day(m.corrected_at)}</Typography.Text></span>
            ))}
            <Source q={q} item={item} />
          </Space>
        </Descriptions.Item>
      ))}
    </Descriptions>
  );
}

/** 取值是编号、要换成名称显示的。 */
const labelled = (item: string) => ["language_need", "ps_answer_mode", "ps_limit_certainty", "ps_submission"].includes(item);

function Overview({ d, q }: { d: Detail; q: Req }) {
  return (
    <Card size="small" title="项目概况">
      <Items q={q} items={OVERVIEW}>
        {(["program_name_en", "offering_unit", "programme_code"] as const).map((k) => (
          <Descriptions.Item key={k} label={<MemberLabel object={PROGRAM} member={k} />}>
            {!d[k] && byAi(q) ? <span className="value-empty">AI 没找到，以官网为准</span> : <MemberValue object={PROGRAM} member={k} value={d[k]} />} <Source q={q} item={k} value={d[k]} /></Descriptions.Item>))}
      </Items>
    </Card>
  );
}

function Requirement({ q }: { q: Req }) {
  const scores = q.language_scores ?? [], documents = q.documents ?? [];
  return (
    <Card size="small" title={<ElementName id={REQ} />} extra={<Space><MemberLabel object={REQ} member="obtained_by" /><MemberValue object={REQ} member="obtained_by" value={q.obtained_by} tag /></Space>}>
      <Space direction="vertical" size={12} style={{ width: "100%" }}>
        <Items q={q} items={ITEMS} />
        {scores.length > 0 && (
          <Table<Score> size="small" rowKey="exam" pagination={false} dataSource={scores} title={() => <><ElementName id={SCORE} /> <Source q={q} item="language_scores" /></>}
            columns={(["exam", "min_score", "validity", "not_accepted"] as const).map((k) => ({ key: k, width: k === "exam" ? 80 : undefined,
              title: <MemberLabel object={SCORE} member={k} />, render: (_, x) => <MemberValue object={SCORE} member={k} value={x[k]} /> }))} />)}
        {documents.length > 0 && (
          <Table<Doc> size="small" rowKey="document_name" pagination={false} dataSource={documents} title={() => <><ElementName id={DOCUMENT} /> <Source q={q} item="documents" /></>}
            columns={(["document_name", "necessity", "length_limit", "format", "points"] as const).map((k) => ({ key: k, width: k === "points" ? "45%" : undefined,
              title: <MemberLabel object={DOCUMENT} member={k} />, render: (_, x) => (k === "points" && x[k] ? <Long>{x[k]!}</Long> : <MemberValue object={DOCUMENT} member={k} value={x[k]} />) }))} />)}
        <Descriptions column={1} size="small" bordered labelStyle={{ width: 150 }}>
          {(q.min_conditions ?? []).length > 0 && (
            <Descriptions.Item label={<ElementName id="obj.apply.min_condition_item" />}>
              <div>{q.min_conditions!.map((x) => `${x.score_item} ≥ ${x.min_value}`).join("；")}</div>
              <Source q={q} item="min_conditions" />
            </Descriptions.Item>)}
          <Descriptions.Item label={<MemberLabel object={REQ} member="required_materials" />}>
            {q.materials.length
              ? <Space direction="vertical" size={6}>{q.materials.map((m) => (
                <div key={m.material}>
                  {m.category === "ps" && <Tag color="blue">PS</Tag>}{m.category === "document" && <Tag color="purple"><ElementName id={DOCUMENT} /></Tag>}
                  {m.material}{m.copies ? ` × ${m.copies}` : ""} {m.necessity && <Tag><MemberValue object={DOCUMENT} member="necessity" value={m.necessity} /></Tag>}
                  {m.note && m.note !== m.material && <Typography.Paragraph type="secondary" ellipsis={{ rows: 2, expandable: true, symbol: "展开" }} style={{ fontSize: 12, margin: 0 }}>{m.note}</Typography.Paragraph>}
                  <Source q={q} item={`materials:${m.material}`} />
                </div>))}</Space>
              : byAi(q) ? <span className="value-empty">AI 没找到，以官网为准</span> : <MemberValue object={REQ} member="required_materials" value={null} />}
            <div><Source q={q} item="materials" /></div>
          </Descriptions.Item>
        </Descriptions>
      </Space>
    </Card>
  );
}

function Changes({ q }: { q: Req }) {
  return (
    <Card size="small" title={<ElementName id={CHANGE} />}>
      <List size="small" dataSource={q.changes} locale={{ emptyText: "没有变化" }} renderItem={(c) => (
        <List.Item><Typography.Text type="secondary" style={{ width: 96 }}>{day(c.synced_at)}</Typography.Text>
          <span style={{ flex: 1 }}><ItemName item={c.item} />：{c.old_value ?? "—"} → {c.new_value ?? "—"}</span></List.Item>
      )} />
    </Card>
  );
}

function PendingItems({ q, reload }: { q: Req; reload: () => void }) {
  const [open, setOpen] = useState<Pending | null>(null);
  const [err, setErr] = useState<Rejected | null>(null);
  const [form] = Form.useForm();
  const labels = useLabels();
  const values = open ? labels.members[`${REQ}/${open.item}`]?.values : undefined; // 有固定取值的项从中选
  const save = async () => {
    const v = await form.validateFields();
    const r = await submit(`/api/requirements/${q.id}/pending-items/verify`, { item: open!.item, ...v, value: v.value ?? null });
    setErr(r);
    if (!r) { setOpen(null); reload(); }
  };
  return (
    <Card size="small" title={<ElementName id={PENDING} />}>
      <List size="small" dataSource={q.pending} locale={{ emptyText: "没有待核对项" }} renderItem={(p) => (
        <List.Item actions={[<ActivityButton key="v" id={A.verifyItem} actions={p.actions} size="small"
          onClick={() => { setErr(null); form.resetFields(); form.setFieldsValue({ page: p.source_page ?? "" }); setOpen(p); }} />]}>
          <List.Item.Meta title={<ItemName item={p.item} />} description={<>{p.reason}<div>发现于 {day(p.found_at)}{p.source_page && <> · <Typography.Link
            href={p.source_page} target="_blank" rel="noreferrer">来源页面</Typography.Link></>}</div></>} />
        </List.Item>
      )} />
      <Modal open={!!open} title={open && <><ElementName id={A.verifyItem} />：<ItemName item={open.item} /></>} onOk={save} onCancel={() => setOpen(null)} okText="保存" cancelText="取消">
        <Form form={form} layout="vertical" initialValues={{ mode: "确认原值" }}>
          <Form.Item name="mode" label="核对方式"><Radio.Group options={["确认原值", "更正"]} /></Form.Item>
          <Form.Item name="value" label="核实后的值">
            {values ? <Select options={Object.entries(values).map(([value, label]) => ({ value, label }))} /> : <Input.TextArea autoSize />}
          </Form.Item>
          <Form.Item name="page" label="官网依据" rules={[{ required: true }]}><Input /></Form.Item>
        </Form>
        <RejectionNote r={err} />
      </Modal>
    </Card>
  );
}

/** 一次核对整个项目：左边逐项是值、引文和出处，这里填要改的项，其余视为核对无误。 */
function VerifyAi({ q, reload }: { q: Req; reload: () => void }) {
  const [err, setErr] = useState<Rejected | null>(null);
  const [form] = Form.useForm();
  const labels = useLabels();
  const values = (item?: string) => (item ? labels.members[`${REQ}/${item}`]?.values : undefined);
  const save = async () => {
    const { fixes = [] } = await form.validateFields();
    const r = await submit(`/api/requirements/${q.id}/verify`, { fixes: Object.fromEntries(fixes.map((x: { item: string; value?: string }) => [x.item, x.value || null])) });
    setErr(r);
    if (!r) { form.resetFields(); reload(); }
  };
  if (!q.actions[A.verifyAi]?.ok) return null;  // 已核对过
  return (
    <Card size="small" title={<ElementName id={A.verifyAi} />}>
      <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
        对照左边每一项的原文和出处。有错的在这里改，没列出的视为核对无误；待核对项仍在下面逐项处理。
      </Typography.Paragraph>
      <Form form={form} layout="vertical">
        <Form.List name="fixes">{(rows, { add, remove }) => <>
          {rows.map(({ key, name }) => (
            <div key={key}>
              <Form.Item name={[name, "item"]} label="要更正的项" rules={[{ required: true, message: "请选择要更正的项" }]}>
                <Select showSearch optionFilterProp="label" onChange={(item) => form.setFieldValue(["fixes", name, "value"], show(q[item]) ?? undefined)}
                  options={[...ITEMS, ...OVERVIEW, ...INTRODUCTION].map((x) => ({ value: x, label: labels.members[`${REQ}/${x}`]?.name ?? x }))} />
              </Form.Item>
              <Form.Item noStyle dependencies={[["fixes", name, "item"]]}>{() => {
                const v = values(form.getFieldValue(["fixes", name, "item"]));
                return <Form.Item name={[name, "value"]} label="更正为">
                  {v ? <Select options={Object.entries(v).map(([value, label]) => ({ value, label }))} /> : <Input.TextArea autoSize={{ maxRows: 10 }} />}</Form.Item>;
              }}</Form.Item>
              <Button type="link" size="small" onClick={() => remove(name)}>不改这项</Button>
            </div>))}
          <Button size="small" onClick={() => add()} style={{ marginBottom: 12 }}>更正一项</Button>
        </>}</Form.List>
        <ActivityButton id={A.verifyAi} actions={q.actions} type="primary" onClick={save}>核对完成</ActivityButton>
        <RejectionNote r={err} />
      </Form>
    </Card>
  );
}

function Conflicts({ q, reload }: { q: Req; reload: () => void }) {
  const [open, setOpen] = useState<Conflict | null>(null);
  const [err, setErr] = useState<Rejected | null>(null);
  const [form] = Form.useForm();
  const save = async () => {
    const v = await form.validateFields();
    const r = await submit(`/api/conflicts/${open!.id}/confirm`, { plan: v.plan, value: v.none ? NO_LIMIT : v.value ?? null });
    setErr(r);
    if (!r) { setOpen(null); reload(); }
  };
  if (q.conflicts.length === 0) return null;
  return (
    <Card size="small" title={<ElementName id={CONFLICT} />}>
      <List size="small" dataSource={q.conflicts} renderItem={(c) => (
        <List.Item actions={c.human_confirmation ? [] : [<ActivityButton key="c" id={A.confirm} actions={c.actions} size="small"
          onClick={() => { setErr(null); form.resetFields(); setOpen(c); }} />]}>
          <List.Item.Meta title={<><ItemName item={c.item} />：<MemberLabel object={CONFLICT} member="official_value" /> {c.official_value}，<MemberLabel object={CONFLICT} member="manual_value" /> {c.manual_value}</>}
            description={<><MemberValue object={CONFLICT} member="human_confirmation" value={c.human_confirmation} /> · {day(c.found_at)}</>} />
        </List.Item>
      )} />
      <Modal open={!!open} title={<ElementName id={A.confirm} />} onOk={save} onCancel={() => setOpen(null)} okText="保存" cancelText="取消">
        <Form form={form} layout="vertical" initialValues={{ plan: "保留冲突，暂不裁决" }}>
          <Form.Item name="plan" label="选定方案"><Radio.Group options={["保留冲突，暂不裁决", "核实后更新手动修正"]} /></Form.Item>
          <Form.Item name="value" label="网申系统中核实的值"><InputNumber min={0} /></Form.Item>
          <Form.Item name="none" valuePropName="checked"><Checkbox>网申系统没有限制</Checkbox></Form.Item>
        </Form>
        <RejectionNote r={err} />
      </Modal>
    </Card>
  );
}

/** 依据网申系统修正或补充：由顶栏按钮打开，在右栏最上面。 */
function Correction({ q, reload, onClose }: { q: Req; reload: () => void; onClose: () => void }) {
  const [err, setErr] = useState<Rejected | null>(null);
  const [form] = Form.useForm();
  const labels = useLabels();
  const save = async () => {
    const v = form.getFieldsValue();
    const r = await submit(`/api/requirements/${q.id}/manual-corrections`, { item: v.item, value: v.none ? NO_LIMIT : v.value == null ? null : Number(v.value) });
    setErr(r);
    if (!r) { onClose(); reload(); }
  };
  return (
    <Card size="small" title={<ElementName id={A.correct} />} extra={<Button type="link" size="small" onClick={onClose}>收起</Button>}>
      <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
        依据网申系统修正或补充长度上限；与官网值不同时记为冲突，同步不覆盖修正。
      </Typography.Paragraph>
      <Form form={form} layout="vertical" initialValues={{ item: LIMITS[0] }}>
        <Form.Item name="item" label="要求项">
          <Select options={LIMITS.map((x) => ({ value: x, label: labels.members[`${REQ}/${x}`]?.name ?? x }))} />
        </Form.Item>
        <Form.Item name="value" label="值" htmlFor="correction-value"><Input id="correction-value" inputMode="numeric" autoFocus /></Form.Item>
        <Form.Item name="none" valuePropName="checked"><Checkbox>网申系统没有限制</Checkbox></Form.Item>
        <ActivityButton id={A.correct} actions={q.actions} onClick={save} type="primary">保存</ActivityButton>
        <RejectionNote r={err} />
      </Form>
    </Card>
  );
}

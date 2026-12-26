// 项目要求的业务组件（前端架构第 3 节）：项目页和对话共用，只接收数据，不查询。每项附出处；名称、取值名称、为空时的说法都从模型标签取。
import { useState, type ReactNode } from "react";
import { Card, Descriptions, Space, Table, Tag, Typography } from "antd";
import { ElementName, MemberLabel, MemberValue, useLabels } from "../model/labels";
import type { Availability } from "../model/actions";
import { localDay as day } from "../model/time";

export const REQ = "obj.apply.program_requirement";
const ROUND = "obj.apply.application_round";
export const PENDING = "obj.apply.pending_requirement_item";
export const CORRECTION = "obj.apply.manual_correction";
type Acts = Record<string, Availability>;
const PROGRAM = "obj.apply.program";
const SCORE = "obj.apply.language_score_requirement";
const DOCUMENT = "obj.apply.document_requirement";
const SOURCE = "obj.apply.requirement_item_source";
// 显示顺序：概况与费用；门槛、文书；写 PS 用的介绍。取得方式单独放在标题旁
export const OVERVIEW = ["study_mode", "teaching_language", "credits", "tuition_fee", "application_fee", "admission_deposit", "scholarships",
  "non_local_limits", "contact_email"];
export const ITEMS = ["min_requirements", "general_requirements", "pre_entry_courses", "language_need", "language_requirement", "language_exemption", "interview",
  "ps_answer_mode", "ps_points", "ps_point_word_limit", "ps_word_limit", "ps_char_limit", "ps_limit_certainty", "ps_submission", "ps_extra"];
export const INTRODUCTION = ["programme_features", "career_prospects", "curriculum"];
const DETAILS = new Set([...OVERVIEW, "language_need", "language_exemption", "interview", "pre_entry_courses", "programme_features", "career_prospects"]);
type Round = { id: string; round_name: string; opens_on: string | null; closes_on: string | null; results_on: string | null; rolling: boolean | null; applicant_scope?: string | null };
type Material = { material: string; category: string; necessity?: string | null; copies?: number | null; note?: string | null };
type Score = { exam: string; min_score: string; validity: string | null; not_accepted: string | null };
type ByApplicant = { item: string; applicant_scope: string | null; content: string | null };
type Doc = { document_name: string; necessity: string | null; points: string | null; length_limit: string | null; format: string | null; submission: string | null };
/** 待核对项由谁处理，按原因类别。 */
export const HANDLER: Record<string, string> = { unreadable: "由后台维护人员处理", unclear: "请顾问核对", not_modeled: "由模型负责人处理" };
export type Pending = { id: string; item: string; reason: string; cause?: string; source_page: string | null; found_at: string; actions: Acts };
export type Conflict = { id: string; item: string; found_at: string; official_value: string; manual_value: string; sources_and_times: string; human_confirmation: string | null; actions: Acts };
export type Req = Record<string, unknown> & {
  id: string; season: string; stream: string; obtained_by: string; materials: Material[]; language_scores?: Score[]; documents?: Doc[]; by_applicant?: ByApplicant[]; rounds: Round[];
  min_conditions?: { score_item: string; min_value: number }[]; sources: { item: string; source_page: string; source_scope?: string | null; quote?: string | null; verified_at: string | null }[]; pending: Pending[]; conflicts: Conflict[];
  manual_corrections: { id: string; corrected_item: string; corrected_value: string; source: string; corrected_at: string }[];
  changes: { item: string; old_value: string | null; new_value: string | null; synced_at: string }[]; actions: Acts;
};
export type Detail = { id: string; program_name: string; program_name_en?: string; programme_code?: string | null; offering_unit?: string | null; school_name: string; region: string; program_page: string[]; streams: string[]; requirements: Req[] };

export const show = (v: unknown) => (v == null || v === "" ? null : Array.isArray(v) ? v.join("、") : String(v));

// 不在项目要求表上的要求项（同步按子对象比较），名称取子对象或成员的名称
const SUB: Record<string, [string, string?]> = {
  rounds: [ROUND], min_conditions: ["obj.apply.min_condition_item"], materials: ["obj.apply.requirement_material"],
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

/** 这一项适用哪一类申请人：两类不同的各列一行，只适用一类或不限的标在原文前。 */
function Applicants({ q, item }: { q: Req; item: string }) {
  const rows = (q.by_applicant ?? []).filter((x) => x.item === item);
  if (!rows.length) return null;
  return <div className="by-applicant">{rows.map((x) => (
    <div key={x.applicant_scope ?? ""}><Tag>{x.applicant_scope ? <MemberValue object={ROUND} member="applicant_scope" value={x.applicant_scope} /> : "不限"}</Tag><span>{x.content}</span></div>))}</div>;
}

/** 由 AI 抽取的：没有值只说明 AI 没找到，不等于官网没写。 */
export const byAi = (q: Req) => q.obtained_by.startsWith("ai_");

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
            <Applicants q={q} item={item} />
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

function Overview({ d, q, has }: { d: Detail; q: Req; has: Has }) {
  const own = (["program_name_en", "offering_unit", "programme_code"] as const).filter(has), items = OVERVIEW.filter(has);
  if (own.length + items.length === 0) return null;
  return (
    <Card size="small" title="项目概况">
      <Items q={q} items={items}>
        {own.map((k) => (
          <Descriptions.Item key={k} label={<MemberLabel object={PROGRAM} member={k} />}>
            {!d[k] && byAi(q) ? <span className="value-empty">AI 没找到，以官网为准</span> : <MemberValue object={PROGRAM} member={k} value={d[k]} />} <Source q={q} item={k} value={d[k]} /></Descriptions.Item>))}
      </Items>
    </Card>
  );
}

function Requirement({ q, has }: { q: Req; has: Has }) {
  const scores = has("language_scores") ? q.language_scores ?? [] : [], documents = has("documents") ? q.documents ?? [] : [];
  const items = ITEMS.filter(has), conditions = has("min_conditions") ? q.min_conditions ?? [] : [], materials = has("materials");
  if (!items.length && !materials && !has("documents")) return null;
  return (
    <Card size="small" title={<ElementName id={REQ} />} extra={<Space><MemberLabel object={REQ} member="obtained_by" /><MemberValue object={REQ} member="obtained_by" value={q.obtained_by} tag /></Space>}>
      <Space direction="vertical" size={12} style={{ width: "100%" }}>
        {items.length > 0 && <Items q={q} items={items} />}
        {scores.length > 0 && (
          <Table<Score> size="small" rowKey="exam" pagination={false} dataSource={scores} title={() => <><ElementName id={SCORE} /> <Source q={q} item="language_scores" /></>}
            columns={(["exam", "min_score", "validity", "not_accepted"] as const).map((k) => ({ key: k, width: k === "exam" ? 80 : undefined,
              title: <MemberLabel object={SCORE} member={k} />, render: (_, x) => <MemberValue object={SCORE} member={k} value={x[k]} /> }))} />)}
        {documents.length > 0 && (
          <Table<Doc> size="small" rowKey="document_name" pagination={false} dataSource={documents} title={() => <><ElementName id={DOCUMENT} /> <Source q={q} item="documents" /></>}
            columns={(["document_name", "necessity", "length_limit", "format", "points"] as const).map((k) => ({ key: k, width: k === "points" ? "45%" : undefined,
              title: <MemberLabel object={DOCUMENT} member={k} />, render: (_, x) => (k === "points" && x[k] ? <Long>{x[k]!}</Long> : <MemberValue object={DOCUMENT} member={k} value={x[k]} />) }))} />)}
        {(conditions.length > 0 || materials) && <Descriptions column={1} size="small" bordered labelStyle={{ width: 150 }}>
          {conditions.length > 0 && (
            <Descriptions.Item label={<ElementName id="obj.apply.min_condition_item" />}>
              <div>{conditions.map((x) => `${x.score_item} ≥ ${x.min_value}`).join("；")}</div>
              <Source q={q} item="min_conditions" />
            </Descriptions.Item>)}
          {materials && <Descriptions.Item label={<ElementName id="obj.apply.requirement_material" />}>
            {q.materials.length
              ? <Space direction="vertical" size={6}>{q.materials.map((m) => (
                <div key={m.material}>
                  {m.category === "ps" && <Tag color="blue">PS</Tag>}{m.category === "document" && <Tag color="purple"><ElementName id={DOCUMENT} /></Tag>}
                  {m.material}{m.copies ? ` × ${m.copies}` : ""} {m.necessity && <Tag><MemberValue object={DOCUMENT} member="necessity" value={m.necessity} /></Tag>}
                  <Applicants q={q} item={`materials:${m.material}`} />
                  {m.note && m.note !== m.material && <Typography.Paragraph type="secondary" ellipsis={{ rows: 2, expandable: true, symbol: "展开" }} style={{ fontSize: 12, margin: 0 }}>{m.note}</Typography.Paragraph>}
                  <Source q={q} item={`materials:${m.material}`} />
                </div>))}</Space>
              : byAi(q) ? <span className="value-empty">AI 没找到，以官网为准</span> : <span className="value-empty">还没取得</span>}
            <div><Source q={q} item="materials" /></div>
          </Descriptions.Item>}
        </Descriptions>}
      </Space>
    </Card>
  );
}

type Has = (item: string) => boolean;

/** 一个分支的全部要求；only 只显示其中几项（对话中按问的内容给）。 */
export function Requirements({ d, q, only }: { d: Detail; q: Req; only?: string[] }) {
  const has: Has = (item) => !only || only.includes(item);
  const introduction = INTRODUCTION.filter(has);
  return <>
    {has("rounds") && <Rounds q={q} />}
    <Overview d={d} q={q} has={has} />
    <Requirement q={q} has={has} />
    {introduction.length > 0 && <Card size="small" title="项目介绍"><Items q={q} items={introduction} /></Card>}
  </>;
}

/** 对话中的“项目要求”：最新一季，各分支依次显示。 */
export function RequirementCard({ data }: { data: Detail & { sections: { name: string; items: string[] }[] } }) {
  const only = data.sections.flatMap((s) => s.items);
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Typography.Text strong>{data.school_name} · {data.program_name}</Typography.Text>
      {data.requirements.length === 0 && <span className="value-empty">还没有取得这个项目的要求</span>}
      {data.requirements.map((q) => (
        <Space key={q.id} direction="vertical" style={{ width: "100%" }}>
          <Typography.Text type="secondary">{q.season} · {q.stream || "不分方向"}</Typography.Text>
          <Requirements d={data} q={q} only={only} />
        </Space>))}
    </Space>
  );
}

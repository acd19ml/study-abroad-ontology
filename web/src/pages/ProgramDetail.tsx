// P6 项目详情（设计稿“R1 · 项目详情”）：按申请季、分支显示要求，每项附出处；待核对项、冲突、手动修正、变化记录。
// 名称、取值名称、为空时的说法都从模型标签取；按钮可不可用由接口的 actions 给出。
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Card, Checkbox, Descriptions, Empty, Form, Input, InputNumber, List, Modal, Radio, Segmented, Select, Space, Spin, Table, Tag, Typography } from "antd";
import { api } from "../api";
import { ElementName, MemberLabel, MemberValue, useLabels } from "../model/labels";
import { ActivityButton, RejectionNote, type Availability, type Rejected } from "../model/actions";
import { ProgramTable, type ListData } from "./ProgramList";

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
// 显示顺序：先门槛、再文书、最后课程；取得方式单独放在标题旁
const ITEMS = ["min_requirements", "language_requirement", "ps_answer_mode", "ps_points", "ps_point_word_limit", "ps_word_limit",
  "ps_char_limit", "ps_limit_certainty", "ps_submission", "ps_extra", "curriculum"];
const LIMITS = ["ps_word_limit", "ps_char_limit"];
const NO_LIMIT = "没有限制"; // 网申系统没有限制时的修正值（Q-254）

type Acts = Record<string, Availability>;
type Round = { id: string; round_name: string; opens_on: string | null; closes_on: string | null; results_on: string | null; rolling: boolean | null };
type Pending = { id: string; item: string; reason: string; source_page: string | null; found_at: string; actions: Acts };
type Conflict = { id: string; item: string; found_at: string; official_value: string; manual_value: string; sources_and_times: string; human_confirmation: string | null; actions: Acts };
type Req = Record<string, unknown> & {
  id: string; season: string; stream: string; obtained_by: string; materials: { material: string; category: string }[]; rounds: Round[];
  sources: { item: string; source_page: string; verified_at: string }[]; pending: Pending[]; conflicts: Conflict[];
  manual_corrections: { id: string; corrected_item: string; corrected_value: string; source: string; corrected_at: string }[];
  changes: { item: string; old_value: string | null; new_value: string | null; synced_at: string }[]; actions: Acts;
};
type Detail = { id: string; program_name: string; program_name_en?: string; school_name: string; region: string; program_page: string[]; streams: string[]; requirements: Req[] };

const day = (t?: string | null) => (t ? t.slice(0, 10) : "—");
const show = (v: unknown) => (v == null || v === "" ? null : Array.isArray(v) ? v.join("、") : String(v));

// 不在项目要求表上的要求项（同步按子对象比较），名称取子对象或成员的名称
const SUB: Record<string, [string, string?]> = {
  rounds: [ROUND], min_conditions: ["obj.apply.min_condition_item"], materials: [REQ, "required_materials"],
};

/** 要求项的名称：项目要求的成员，或批次、最低申请条件项等子项。 */
export function ItemName({ item }: { item: string }) {
  const m = useLabels().members[`${REQ}/${item}`];
  if (m) return <MemberLabel object={REQ} member={item} />;
  const sub = SUB[item];
  if (sub) return sub[1] ? <MemberLabel object={sub[0]} member={sub[1]} /> : <ElementName id={sub[0]} />;
  return <span>{item}</span>;
}

async function post(path: string, body: unknown): Promise<Rejected | null> {
  const r = await fetch(new Request(new URL(path, window.location.origin), { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) }));
  return r.ok ? null : ((await r.json().catch(() => ({}))) as Rejected);
}

export function ProgramDetail() {
  const { id } = useParams();
  const [d, setD] = useState<Detail | null | undefined>(undefined);
  const [season, setSeason] = useState<string>();
  const [stream, setStream] = useState<string>();
  const [siblings, setSiblings] = useState<ListData | null>(null);
  const load = () => api.GET("/api/programs/{id}", { params: { path: { id: id! } } }).then(({ data, response }) => {
    setD(response.ok ? (data as unknown as Detail) : null);
  });
  useEffect(() => { load(); }, [id]);
  useEffect(() => {
    if (d) api.GET("/api/programs", { params: { query: { school: d.school_name } } }).then(({ data }) => setSiblings(data as unknown as ListData));
  }, [d?.school_name]);

  if (d === undefined) return <Spin />;
  if (d === null) return <Empty description="没有这个项目" />;
  const seasons = [...new Set(d.requirements.map((q) => q.season))];
  const s = season && seasons.includes(season) ? season : seasons[0];
  const streams = d.requirements.filter((q) => q.season === s).map((q) => q.stream);
  const st = stream !== undefined && streams.includes(stream) ? stream : streams[0];
  const q = d.requirements.find((x) => x.season === s && x.stream === st);

  return (
    <Space direction="vertical" style={{ width: "100%" }} size="middle">
      <div>
        <Typography.Text type="secondary"><Link to="/programs">项目知识库</Link> › {d.region}</Typography.Text>
        <Typography.Title level={4} style={{ margin: "4px 0" }}>{d.school_name} · {d.program_name}</Typography.Title>
        <Space wrap>
          {seasons.length > 0 && <Segmented options={seasons} value={s} onChange={(v) => setSeason(String(v))} />}
          {streams.length > 1 && <Segmented options={streams.map((x) => ({ label: x || "不分方向", value: x }))} value={st} onChange={(v) => setStream(String(v))} />}
          {d.program_page.map((u) => <Typography.Link key={u} href={u} target="_blank" rel="noreferrer">官网页面</Typography.Link>)}
        </Space>
      </div>
      {!q ? <Empty description="还没有取得这个项目的要求" /> : (
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap", alignItems: "flex-start" }}>
          <Space direction="vertical" style={{ flex: "1.5 1 520px", minWidth: 0 }} size="middle">
            <Rounds q={q} />
            <Requirement q={q} />
            <Changes q={q} />
          </Space>
          <Space direction="vertical" style={{ flex: "1 1 340px", minWidth: 0 }} size="middle">
            <PendingItems q={q} reload={load} />
            <Conflicts q={q} reload={load} />
            <Correction q={q} reload={load} />
            {siblings && (
              <Card size="small" title="同一学校的其他项目">
                <ProgramTable rows={(siblings.groups ?? []).flatMap((g) => g.schools.flatMap((x) => x.programs)).filter((p) => p.id !== d.id)} />
              </Card>
            )}
          </Space>
        </div>
      )}
    </Space>
  );
}

function Rounds({ q }: { q: Req }) {
  return (
    <Card size="small" title={<ElementName id={ROUND} />} extra={<Source q={q} item="rounds" />}>
      <Table<Round> size="small" rowKey="id" pagination={false} dataSource={q.rounds} locale={{ emptyText: "官网没写" }} columns={[
        { title: <MemberLabel object={ROUND} member="round_name" />, dataIndex: "round_name" },
        { title: <MemberLabel object={ROUND} member="opens_on" />, dataIndex: "opens_on", render: day },
        { title: <MemberLabel object={ROUND} member="closes_on" />, key: "c", render: (_, r) => (r.rolling ? <>{day(r.closes_on)} <Tag>滚动录取</Tag></> : day(r.closes_on)) },
        { title: <MemberLabel object={ROUND} member="results_on" />, dataIndex: "results_on", render: day },
      ]} />
    </Card>
  );
}

function Source({ q, item }: { q: Req; item: string }) {
  const src = q.sources.find((x) => x.item === item);
  return src ? <Typography.Text type="secondary" style={{ fontSize: 12 }}>
    <Typography.Link href={src.source_page} target="_blank" rel="noreferrer">出处</Typography.Link> · 核实 {day(src.verified_at)}</Typography.Text> : null;
}

function Requirement({ q }: { q: Req }) {
  const pending = new Set(q.pending.map((p) => p.item));
  const corrections = (item: string) => q.manual_corrections.filter((m) => m.corrected_item === item);
  return (
    <Card size="small" title={<ElementName id={REQ} />} extra={<Space><MemberLabel object={REQ} member="obtained_by" /><MemberValue object={REQ} member="obtained_by" value={q.obtained_by} tag /></Space>}>
      <Descriptions column={1} size="small" bordered labelStyle={{ width: 150 }}>
        {ITEMS.map((item) => (
          <Descriptions.Item key={item} label={<MemberLabel object={REQ} member={item} />}>
            <Space direction="vertical" size={2} style={{ width: "100%" }}>
              <span style={{ whiteSpace: "pre-wrap" }}>
                <MemberValue object={REQ} member={item} value={show(q[item])} />
                {pending.has(item) && <Tag color="orange" style={{ marginLeft: 8 }}><ElementName id={PENDING} /></Tag>}
              </span>
              {corrections(item).map((m) => (
                <span key={m.id}><Tag color="gold"><ElementName id={CORRECTION} /></Tag>{m.corrected_value}
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}> · <MemberValue object={CORRECTION} member="source" value={m.source} /> · {day(m.corrected_at)}</Typography.Text></span>
              ))}
              <Source q={q} item={item} />
            </Space>
          </Descriptions.Item>
        ))}
        <Descriptions.Item label={<MemberLabel object={REQ} member="required_materials" />}>
          {q.materials.length
            ? <Space direction="vertical" size={2}>{q.materials.map((m) => (
              <span key={m.material}>{m.category === "ps" && <Tag color="blue">PS</Tag>}{m.material}</span>))}</Space>
            : <MemberValue object={REQ} member="required_materials" value={null} />}
        </Descriptions.Item>
      </Descriptions>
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
  const submit = async () => {
    const v = await form.validateFields();
    const r = await post(`/api/requirements/${q.id}/pending-items/verify`, { item: open!.item, ...v, value: v.value ?? null });
    setErr(r);
    if (!r) { setOpen(null); reload(); }
  };
  return (
    <Card size="small" title={<ElementName id={PENDING} />}>
      <List size="small" dataSource={q.pending} locale={{ emptyText: "没有待核对项" }} renderItem={(p) => (
        <List.Item actions={[<ActivityButton key="v" id={A.verifyItem} actions={p.actions} size="small"
          onClick={() => { setErr(null); form.resetFields(); form.setFieldsValue({ page: p.source_page ?? "" }); setOpen(p); }} />]}>
          <List.Item.Meta title={<ItemName item={p.item} />} description={p.reason} />
        </List.Item>
      )} />
      <Modal open={!!open} title={open && <><ElementName id={A.verifyItem} />：<ItemName item={open.item} /></>} onOk={submit} onCancel={() => setOpen(null)} okText="保存" cancelText="取消">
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

function Conflicts({ q, reload }: { q: Req; reload: () => void }) {
  const [open, setOpen] = useState<Conflict | null>(null);
  const [err, setErr] = useState<Rejected | null>(null);
  const [form] = Form.useForm();
  const submit = async () => {
    const v = await form.validateFields();
    const r = await post(`/api/conflicts/${open!.id}/confirm`, { plan: v.plan, value: v.none ? NO_LIMIT : v.value ?? null });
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
      <Modal open={!!open} title={<ElementName id={A.confirm} />} onOk={submit} onCancel={() => setOpen(null)} okText="保存" cancelText="取消">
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

function Correction({ q, reload }: { q: Req; reload: () => void }) {
  const [open, setOpen] = useState(false);
  const [err, setErr] = useState<Rejected | null>(null);
  const [form] = Form.useForm();
  const labels = useLabels();
  const submit = async () => {
    const v = form.getFieldsValue();
    const r = await post(`/api/requirements/${q.id}/manual-corrections`, { item: v.item, value: v.none ? NO_LIMIT : v.value == null ? null : Number(v.value) });
    setErr(r);
    if (!r) { setOpen(false); reload(); }
  };
  return (
    <Card size="small">
      <ActivityButton id={A.correct} actions={q.actions} type="primary" onClick={() => { setErr(null); form.resetFields(); setOpen(true); }} />
      <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "8px 0 0" }}>
        依据网申系统修正或补充长度上限；与官网值不同时记为冲突，同步不覆盖修正。
      </Typography.Paragraph>
      {open && (
        <Form form={form} layout="vertical" style={{ marginTop: 12 }} initialValues={{ item: LIMITS[0] }}>
          <Form.Item name="item" label="要求项">
            <Select options={LIMITS.map((x) => ({ value: x, label: labels.members[`${REQ}/${x}`]?.name ?? x }))} />
          </Form.Item>
          <Form.Item name="value" label="值" htmlFor="correction-value"><Input id="correction-value" inputMode="numeric" /></Form.Item>
          <Form.Item name="none" valuePropName="checked"><Checkbox>网申系统没有限制</Checkbox></Form.Item>
          <Space><ActivityButton id={A.correct} actions={q.actions} onClick={submit} type="primary">保存</ActivityButton></Space>
          <RejectionNote r={err} />
        </Form>
      )}
    </Card>
  );
}

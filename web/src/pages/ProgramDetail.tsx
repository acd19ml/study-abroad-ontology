// P6 项目详情（设计稿“R1 · 项目详情”）：按申请季、分支显示要求，每项附出处；待核对项、冲突、手动修正、变化记录。
// 名称、取值名称、为空时的说法都从模型标签取；按钮可不可用由接口的 actions 给出。
import { localDay as day } from "../model/time";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { Button, Card, Checkbox, Descriptions, Empty, Form, Input, InputNumber, List, Modal, Radio, Segmented, Select, Space, Table, Tag, Typography } from "antd";
import { post } from "../api";
import { useGet } from "../data";
import { useUrl } from "../url";
import { ElementName, MemberLabel, MemberValue, useLabels } from "../model/labels";
import { ActivityButton, RejectionNote, type Availability, type Rejected } from "../model/actions";
import { ProgramTable, type ListData } from "../components/programs";
import { byAi, CORRECTION, HANDLER, INTRODUCTION, ItemName, ITEMS, OVERVIEW, PENDING, REQ, Requirements, show, type Conflict, type Detail, type Pending, type Req } from "../components/requirement";
import { Columns, PageFrame, PageLoading } from "./PageFrame";

const CONFLICT = "obj.apply.requirement_conflict";
const CHANGE = "obj.apply.requirement_change";
const A = {
  correct: "act.apply.record_manual_correction", verifyItem: "act.apply.verify_requirement_item",
  verifyAi: "act.apply.verify_ai_requirement", confirm: "act.apply.confirm_conflict",
};
const LIMITS = ["ps_word_limit", "ps_char_limit"];
const NO_LIMIT = "没有限制"; // 网申系统没有限制时的修正值（Q-254）

type Acts = Record<string, Availability>;
/** 提交；成功返回 null，被拦下返回说明。 */
async function submit(path: string, body: unknown, version?: number): Promise<Rejected | null> {
  const [ok, data] = await post<Rejected>(path, body, version);
  return ok ? null : data;
}

export function ProgramDetail() {
  const { id } = useParams();
  const d = useGet<Detail>(`/api/programs/${id}`);
  const [{ season, stream }, setUrl] = useUrl();
  const [correcting, setCorrecting] = useState(false);
  const siblings = useGet<ListData>(d ? `/api/programs?school=${encodeURIComponent(d.school_name)}` : null);
  useEffect(() => { setCorrecting(false); }, [id]);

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
        {seasons.length > 0 && <Segmented options={seasons} value={s} onChange={(v) => setUrl({ season: String(v), stream: null })} />}
        {streams.length > 1 && <Segmented options={streams.map((x) => ({ label: x || "不分方向", value: x }))} value={st} onChange={(v) => setUrl({ stream: String(v) })} />}
        {(q && byAi(q) ? d.program_page.slice(0, 1) : d.program_page).map((u) => <Typography.Link key={u} href={u} target="_blank" rel="noreferrer">官网页面</Typography.Link>)}
        {q && <ActivityButton id={A.correct} actions={q.actions} type="primary" onClick={() => setCorrecting(true)} />}
      </>}>
      {!q ? <Empty description="还没有取得这个项目的要求" /> : (
        <Columns left={<>
          <Requirements d={d} q={q} />
          <Changes q={q} />
        </>} right={<>
          {correcting && <Correction key={q.id} q={q} onClose={() => setCorrecting(false)} />}
          {byAi(q) && <VerifyAi key={`ai-${q.id}`} q={q} />}
          <PendingItems q={q} />
          <Conflicts q={q} />
          {others.length > 0 && (
            <Card size="small" title="同一学院的其他项目"><ProgramTable brief rows={others} /></Card>
          )}
        </>} />
      )}
    </PageFrame>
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

/** 原因、页面和发现日期都相同的放在一起：一个页面取不到，由它给出的各项同时待核对。 */
function together(items: Pending[]): Pending[][] {
  const groups = new Map<string, Pending[]>();
  for (const x of items) {
    const key = JSON.stringify([x.reason, x.source_page, day(x.found_at)]);
    groups.set(key, [...(groups.get(key) ?? []), x]);
  }
  return [...groups.values()];
}

function PendingItems({ q }: { q: Req }) {
  const [open, setOpen] = useState<Pending | null>(null);
  const [err, setErr] = useState<Rejected | null>(null);
  const [form] = Form.useForm();
  const labels = useLabels();
  const values = open ? labels.members[`${REQ}/${open.item}`]?.values : undefined; // 有固定取值的项从中选
  const save = async () => {
    const v = await form.validateFields();
    const r = await submit(`/api/requirements/${q.id}/pending-items/verify`, { item: open!.item, ...v, value: v.value ?? null });
    setErr(r);
    if (!r) { setOpen(null); }
  };
  return (
    <Card size="small" title={<ElementName id={PENDING} />}>
      {q.pending.length === 0 && <Typography.Text type="secondary">没有待核对项</Typography.Text>}
      {together(q.pending).map(([p, ...more]) => (
        <div key={p.id} className="pending-group">
          <Typography.Text type="secondary">{p.reason}<div>{p.cause && <>{HANDLER[p.cause]} · </>}发现于 {day(p.found_at)}{p.source_page && <> · <Typography.Link
            href={p.source_page} target="_blank" rel="noreferrer">来源页面</Typography.Link></>}</div></Typography.Text>
          {[p, ...more].map((x) => (
            <div key={x.id} className="pending-item"><Typography.Text strong><ItemName item={x.item} /></Typography.Text>
              <ActivityButton id={A.verifyItem} actions={x.actions} size="small"
                onClick={() => { setErr(null); form.resetFields(); form.setFieldsValue({ page: x.source_page ?? "" }); setOpen(x); }} /></div>))}
        </div>))}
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
function VerifyAi({ q }: { q: Req }) {
  const [err, setErr] = useState<Rejected | null>(null);
  const [form] = Form.useForm();
  const labels = useLabels();
  const values = (item?: string) => (item ? labels.members[`${REQ}/${item}`]?.values : undefined);
  const save = async () => {
    const { fixes = [] } = await form.validateFields();
    const r = await submit(`/api/requirements/${q.id}/verify`, { fixes: Object.fromEntries(fixes.map((x: { item: string; value?: string }) => [x.item, x.value || null])) });
    setErr(r);
    if (!r) { form.resetFields(); }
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

function Conflicts({ q }: { q: Req }) {
  const [open, setOpen] = useState<Conflict | null>(null);
  const [err, setErr] = useState<Rejected | null>(null);
  const [form] = Form.useForm();
  const save = async () => {
    const v = await form.validateFields();
    const r = await submit(`/api/conflicts/${open!.id}/confirm`, { value: v.none ? NO_LIMIT : v.value ?? null });
    setErr(r);
    if (!r) { setOpen(null); }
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
        <Form form={form} layout="vertical">
          <Typography.Paragraph type="secondary">填写在网申系统核实到的值。与原来的手动修正值相同即为确认原值，不同则更新手动修正。</Typography.Paragraph>
          <Form.Item name="value" label="网申系统中核实的值"><InputNumber min={0} /></Form.Item>
          <Form.Item name="none" valuePropName="checked"><Checkbox>网申系统没有限制</Checkbox></Form.Item>
        </Form>
        <RejectionNote r={err} />
      </Modal>
    </Card>
  );
}

/** 依据网申系统修正或补充：由顶栏按钮打开，在右栏最上面。 */
function Correction({ q, onClose }: { q: Req; onClose: () => void }) {
  const [err, setErr] = useState<Rejected | null>(null);
  const [form] = Form.useForm();
  const labels = useLabels();
  const save = async () => {
    const v = form.getFieldsValue();
    const r = await submit(`/api/requirements/${q.id}/manual-corrections`, { item: v.item, value: v.none ? NO_LIMIT : v.value == null ? null : Number(v.value) });
    setErr(r);
    if (!r) { onClose(); }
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

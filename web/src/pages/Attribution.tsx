// 运行详情右栏：归因 → 考题 → 改正（US-1902；observe.md 3.4、3.5）。每步可以返回修改；人填的内容在提交前一直保留。
import { useState } from "react";
import { Link } from "react-router-dom";
import { Alert, Button, Card, Checkbox, Collapse, Input, Radio, Select, Space, Steps, Tag, Typography } from "antd";
import { Missed, type Why } from "./Missed";
import { post, put } from "../api";
import { useGet } from "../data";
import type { Me } from "../me";
import { STATES, type Named } from "./Attributions";
import { useTopic } from "./ObserveTabs";
import { STATUS } from "./observe-labels";

type Ask = { run_id: string; question: string | null };
type Written = { question: string; behavior: string; conclusion: string; must: string[]; must_not: string[]; variants: string[] };
export type Case = {
  state: string; layer: string | null; topic: string | null; impact: string | null; note: string | null; same_as: string | null; same: Ask[];
  draft: { layer: string; why: string; step: number | null; impact: string; business_fact: boolean; same: Ask[]; exam: Written } | null;
  exam: (Written & { settled: boolean; basis: string[] }) | null; recheck: { run_id: string; status: string } | null; change: string | null; fixed_model: string | null; fixed_app: string | null; missed: Why | null;
};
type Choices = { layers: Named[]; impacts: Named[]; behaviors: Named[]; types: string[] };
const EMPTY: Written = { question: "", behavior: "answer", conclusion: "", must: [""], must_not: [], variants: [] };

const Points = ({ title, list, onChange }: { title: string; list: string[]; onChange: (x: string[]) => void }) => <div><Typography.Text type="secondary">{title}</Typography.Text>
  {list.map((v, i) => <Space.Compact key={i} block style={{ marginTop: 4 }}><Input aria-label={`${title} ${i + 1}`} value={v} onChange={(e) => onChange(list.map((x, k) => (k === i ? e.target.value : x)))} />
    <Button aria-label={`去掉第 ${i + 1} 条`} onClick={() => onChange(list.filter((_, k) => k !== i))}>×</Button></Space.Compact>)}
  <div><Button size="small" type="link" style={{ paddingInline: 0 }} onClick={() => onChange([...list, ""])}>加一条</Button></div></div>;

export function Attribution({ run, question, topic: found, choices, expired, x }: { run: string; question: string | null; topic: string | null; choices: Choices; expired: boolean; x: Case }) {
  const named = useTopic(), may = useGet<Me>("/api/me")?.permissions?.includes("run:improve") ?? true;
  const at0 = x.state === "open" || x.state === "invalid" || x.same_as ? 0 : x.exam ? 2 : 1;
  const [at, setAt] = useState(at0), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const [f, setF] = useState({ layer: x.layer ?? x.draft?.layer ?? null, impact: x.impact ?? x.draft?.impact ?? null, topic: x.topic ?? found, note: x.note ?? "", want: x.missed?.want ?? null });
  const [joined, setJoined] = useState<string[]>([]);
  const [exam, setExam] = useState<Written>(x.exam ?? x.draft?.exam ?? EMPTY), [settled, setSettled] = useState(x.exam?.settled ?? false), [change, setChange] = useState(x.change ?? "");
  const again = useGet<{ status?: string; outcome: string | null; parts?: { type: string; markdown?: string }[] }>(x.recheck ? `/api/runs/${x.recheck.run_id}` : null, { until: (d) => d.outcome !== null });
  const send = async (work: Promise<[boolean, { detail?: string }]>, then?: () => void) => {
    setBusy(true);
    const [ok, body] = await work;
    setBusy(false);
    setError(ok ? "" : body.detail ?? "没有保存，请再试一次");
    if (ok) then?.();
  };
  const layer = (k: string | null) => choices.layers.find((l) => l.key === k), fixed = x.state === "fixed";
  const head = <Tag color={STATES[x.state][1]}>{STATES[x.state][0]}</Tag>;
  if (x.same_as) return <Card size="small" title="归因" extra={head} data-testid="attribution">已归入同类，跟随 <Link to={`/observe/runs/${x.same_as}`}>那一条</Link> 处理。
    {may && !fixed && <div><Button size="small" type="link" style={{ paddingInline: 0 }} onClick={() => send(put(`/api/runs/${run}/attribution`, { ...f, layer: f.layer ?? "other", impact: f.impact ?? "medium", note: f.note || "从同类中移出，待归因" }))}>移出，单独处理</Button></div>}</Card>;
  const why = f.layer === "invalid" || f.layer === "other";
  const settle = () => send((async () => {
    const first = await put<{ detail?: string }>(`/api/runs/${run}/attribution`, { ...f, note: why ? f.note : null, impact: f.layer === "invalid" ? null : f.impact, want: f.layer === "retrieval" ? f.want : null });
    if (!first[0]) return first;
    for (const twin of joined) { const r = await put<{ detail?: string }>(`/api/runs/${twin}/attribution`, { same_as: run }); if (!r[0]) return r; }
    return first;
  })(), () => { setJoined([]); if (f.layer !== "invalid") setAt(1); });
  return (
    <Card size="small" title="归因" extra={head} data-testid="attribution">
      <Space direction="vertical" size="middle" style={{ width: "100%" }}>
        <Steps size="small" current={at} onChange={setAt} items={[{ title: "归因" }, { title: "考题", disabled: !x.layer || x.layer === "invalid" }, { title: "改正", disabled: !x.exam || x.layer === "invalid" }]} />
        {error && <Alert type="error" showIcon message={error} />}
        {fixed && at < 2 && <Alert type="info" message="已标为已改正，要修改先在“改正”中撤销。" />}
        {at === 0 && <>
          {x.draft ? <div><Tag color="purple">AI 初判</Tag><b>{layer(x.draft.layer)?.name}</b>{x.draft.step != null && <Typography.Text type="secondary">（第 {x.draft.step} 步）</Typography.Text>}<div>{x.draft.why}</div></div>
            : x.state === "open" && <Typography.Text type="secondary">AI 初判还没有，或没有完成，可以直接填写。</Typography.Text>}
          <Radio.Group aria-label="原因在哪一层" value={f.layer} onChange={(e) => setF({ ...f, layer: e.target.value })}><Space direction="vertical" size={4}>
            {choices.layers.map((l) => <Radio key={l.key} value={l.key}>{l.name} <Typography.Text type="secondary">{l.does}</Typography.Text></Radio>)}</Space></Radio.Group>
          {why && <Input.TextArea rows={2} aria-label="情况说明" placeholder={f.layer === "invalid" ? "理由，提问人会看到" : "写明是什么情况。同类多了，再单独列为一层"} value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} />}
          {f.layer === "retrieval" && <Missed run={run} question={question} want={f.want} kept={x.missed} onChange={(want) => setF({ ...f, want })} />}
          {f.layer !== "invalid" && <><div><Typography.Text type="secondary">影响</Typography.Text><br />
            <Radio.Group aria-label="影响" value={f.impact} onChange={(e) => setF({ ...f, impact: e.target.value })}><Space direction="vertical" size={4}>{choices.impacts.map((v) => <Radio key={v.key} value={v.key}><b>{v.name}</b> <Typography.Text type="secondary">{v.means}</Typography.Text></Radio>)}</Space></Radio.Group></div>
            <div className="form-grid"><Typography.Text type="secondary">问题类型</Typography.Text><Select aria-label="问题类型" allowClear placeholder="归不了类" value={f.topic} onChange={(topic) => setF({ ...f, topic: topic ?? null })} options={choices.types.map((value) => ({ value, label: named(value) }))} /></div></>}
          {(x.draft?.same ?? []).filter((s) => !x.same.some((y) => y.run_id === s.run_id)).length > 0 && <div><Typography.Text type="secondary">AI 找到的同类提问，勾选的一起处理：</Typography.Text>
            <Checkbox.Group value={joined} onChange={(v) => setJoined(v as string[])} options={x.draft!.same.map((s) => ({ value: s.run_id, label: s.question ?? s.run_id.slice(0, 8) }))} style={{ display: "flex", flexDirection: "column" }} /></div>}
          {x.same.length > 0 && <div><Typography.Text type="secondary">一起处理的同类：</Typography.Text>{x.same.map((s) => <div key={s.run_id}><Link to={`/observe/runs/${s.run_id}`}>{s.question ?? s.run_id.slice(0, 8)}</Link></div>)}</div>}
          {may && !fixed && <Button type="primary" loading={busy} disabled={!f.layer || (why && !f.note.trim()) || (f.layer === "retrieval" && !f.want) || (f.layer !== "invalid" && !f.impact)} onClick={settle}>{f.layer === "invalid" ? "确认，结案" : "确认，下一步写考题"}</Button>}
        </>}
        {at === 1 && <>
          <Alert type="info" message={x.draft ? "核对下面四项，都由 AI 起草，不对就改。人名和能认出具体人的内容要换成虚构的。" : "写下面四项。人名和能认出具体人的内容要换成虚构的。"} />
          <div><Typography.Text type="secondary">1. 问题</Typography.Text><Input.TextArea autoSize aria-label="问题" value={exam.question} onChange={(e) => setExam({ ...exam, question: e.target.value })} /></div>
          <div><Typography.Text type="secondary">2. AI 应该怎样回应</Typography.Text><br /><Radio.Group size="small" optionType="button" value={exam.behavior} onChange={(e) => setExam({ ...exam, behavior: e.target.value })} options={choices.behaviors.map((b) => ({ value: b.key, label: b.name }))} /></div>
          <div><Typography.Text type="secondary">3. 正确的结论</Typography.Text><Input.TextArea autoSize={{ minRows: 2 }} aria-label="正确的结论" value={exam.conclusion} onChange={(e) => setExam({ ...exam, conclusion: e.target.value })} /></div>
          <Points title="4. 必须说到" list={exam.must} onChange={(must) => setExam({ ...exam, must })} />
          <Points title="不能说" list={exam.must_not} onChange={(must_not) => setExam({ ...exam, must_not })} />
          {x.draft?.business_fact && <Checkbox checked={settled} onChange={(e) => setSettled(e.target.checked)}>涉及业务事实，已由业务方裁定</Checkbox>}
          <Collapse size="small" items={[{ key: "v", label: `其他问法（${exam.variants.length}）`, children: <Points title="其他问法" list={exam.variants} onChange={(variants) => setExam({ ...exam, variants })} /> }]} />
          {may && !fixed && <Space><Button onClick={() => setAt(0)}>上一步</Button>
            <Button type="primary" loading={busy} disabled={!exam.question.trim() || !exam.conclusion.trim() || !exam.must.some((v) => v.trim()) || (!!x.draft?.business_fact && !settled)}
              onClick={() => send(put(`/api/runs/${run}/exam`, { ...exam, settled }), () => setAt(2))}>确认为标准答案</Button></Space>}
        </>}
        {at === 2 && <>
          <div>要改的是：<b>{layer(x.layer)?.name}</b>（{x.layer === "other" ? x.note ?? "其他" : x.missed?.does ?? layer(x.layer)?.does}）。{expired ? "记录内容已到期删除，不能再问，改好后直接标记。" : "改好后，用原问题再问一次，看答得对不对。"}</div>
          {!expired && may && !fixed && <Space><Button onClick={() => setAt(1)}>上一步</Button><Button type={x.recheck ? "default" : "primary"} loading={busy || x.recheck?.status === "generating"} onClick={() => send(post(`/api/runs/${run}/recheck`))}>用原问题再问一次</Button></Space>}
          {x.recheck && again && <Card size="small" title="现在的回答" extra={<Link to={`/observe/runs/${x.recheck.run_id}`}>看这次运行</Link>}>
            {again.outcome === null ? "正在回答…" : again.outcome !== "ok" ? `没有答完：${STATUS[again.status ?? "failed"]?.[0]}` : again.parts?.filter((p) => p.type === "text").map((p, i) => <p key={i}>{p.markdown}</p>)}</Card>}
          {x.exam && <div><Typography.Text type="secondary">对照：</Typography.Text>{x.exam.must.map((v) => <div key={v}>必须说到：{v}</div>)}{x.exam.must_not.map((v) => <div key={v}>不能说：{v}</div>)}</div>}
          {fixed ? <><Alert type="success" showIcon message={`已改正：${x.change ?? ""}`} description={`从业务语义模型 ${x.fixed_model}、程序 ${x.fixed_app} 起`} />{may && <Button loading={busy} onClick={() => send(post(`/api/runs/${run}/fix`, { fixed: false }))}>撤销</Button>}</>
            : may && (expired || again?.outcome === "ok") && <><Input aria-label="改了什么" placeholder="改了什么，提问人会看到" value={change} onChange={(e) => setChange(e.target.value)} />
              <Button type="primary" loading={busy} disabled={!change.trim()} onClick={() => send(post(`/api/runs/${run}/fix`, { fixed: true, change }))}>答对了，标为已改正</Button></>}
        </>}
      </Space>
    </Card>
  );
}

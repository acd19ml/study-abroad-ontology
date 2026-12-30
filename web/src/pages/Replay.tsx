// 运行详情：逐步回看（US-1901-AC10）。一步是一次大模型调用或一次工具调用，看的是保存的记录，不重新执行。
import { Button, Slider, Space, Tag, Typography } from "antd";
import type { SavedStep } from "../ask/Inspector";
import type { GStep } from "../ask/Graph";
import { technical, useNames } from "../ask/steps";
import { took } from "./observe-labels";

export type Send = { attempt: number; outcome: string; fault: string | null; wait_ms: number | null; tokens_in: number; tokens_out: number; tokens_cached: number | null };
export type Kept = Omit<SavedStep, "sends"> & { said?: string | null; asked?: string[] | null; status?: string; sends?: Send[] };
const Box = ({ v }: { v: unknown }) => <pre className="run-json replay-box">{typeof v === "string" ? v : JSON.stringify(v, null, 2)}</pre>;

export function Replay({ steps, kept, upTo, onChange, returns, before }: { steps: GStep[]; kept: Kept[]; upTo?: number; onChange: (n?: number) => void; returns?: Record<string, unknown>; before: number }) {
  const name = useNames(), k = upTo === undefined ? -1 : steps.findIndex((s) => s.step === upTo), s = steps[k];
  const to = (i: number) => onChange(steps[i].step), own = kept.find((x) => x.step === s?.step), ai = own ? !own.tool : s?.actor === "AI", last = own?.sends?.at(-1);
  return (
    <div className="replay" data-testid="replay">
      <div className="replay-bar">
        <Button size="small" disabled={k <= 0} onClick={() => to(k - 1)}>上一步</Button>
        <Slider min={1} max={steps.length} value={k < 0 ? steps.length : k + 1} onChange={(v) => to(v - 1)} tooltip={{ formatter: (v) => `第 ${v} 步 · ${technical(steps[(v ?? 1) - 1], name)}` }} />
        <Button size="small" disabled={k === steps.length - 1} onClick={() => to(k + 1)}>{k < 0 ? "从第 1 步看" : "下一步"}</Button>
        <Button size="small" type={k < 0 ? "primary" : "default"} onClick={() => onChange(undefined)}>全部</Button>
      </div>
      {!s ? <Typography.Text type="secondary">共 {steps.length} 步。一步是一次大模型调用或一次工具调用。看的是当时的记录，不会重新执行。</Typography.Text> : <>
        <Space wrap><b>第 {k + 1} / {steps.length} 步</b><Tag color={ai ? "purple" : "blue"}>{ai ? "大模型调用" : "工具调用"}</Tag>{ai ? technical(s, name) : <code>{s.label}</code>}<Typography.Text type="secondary">{took(s.ms)}</Typography.Text>
          {own?.status && own.status !== "done" && <Tag color="red">{own.status === "running" ? "停在这一步" : own.status === "interrupted" ? "在这一步中断" : "这一步失败"}</Tag>}</Space>
        <div className="replay-io">
          <div><small>输入</small><Box v={ai ? `系统提示、前文 ${before} 问、这一问${k > 0 ? `，以及前 ${k} 步的输出` : ""}${last ? `\n共 ${last.tokens_in.toLocaleString()} token${last.tokens_cached == null ? "" : `，其中命中缓存 ${last.tokens_cached.toLocaleString()}`}` : ""}` : s.args ?? {}} /></div>
          {ai && own?.thinking && <div style={{ gridColumn: "1 / -1", order: 1 }}><small>思考</small><Box v={own.thinking} /></div>}
          <div><small>输出</small><Box v={ai ? [own?.said, own?.asked?.length ? `调用：${own.asked.map((t) => name(t) ?? t).join("、")}` : "", last ? `共 ${last.tokens_out.toLocaleString()} token` : ""].filter(Boolean).join("\n\n") || "没有记录" : returns?.[s.ret ?? ""] ?? "没有记录"} /></div>
        </div>
        {own?.sends?.filter((x) => x.outcome === "error").map((x) => <div key={x.attempt}><Typography.Text type="secondary">第 {x.attempt} 次发送失败：{x.fault ?? "出错"}{x.wait_ms != null && `，等 ${took(x.wait_ms)}后重试`}</Typography.Text></div>)}</>}
    </div>
  );
}

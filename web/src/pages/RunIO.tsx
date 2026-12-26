// 运行详情中按项显示的内容：业务活动与文件解析的输入和结果、大模型调用。
import { Descriptions, List, Space, Tag, Typography } from "antd";
import { ElementName, useLabels } from "../model/labels";
import { PARSE_STEP, REFUSED, TASK, took, when, yuan } from "./observe-labels";

export type LlmCall = { task: string; model: string; tokens_in: number; tokens_out: number; duration_ms: number; cost: number; attempt: number; tokens_cached?: number | null; fault?: string | null; outcome: string; error: string | null; at: string };
export type Request = { target?: [string, string] | null; inputs?: Record<string, unknown>; file?: string } | null;
export type Outcome = {
  refused?: string | null; rule_id?: string | null; failed?: unknown; missing?: unknown; message?: unknown; error?: string;
  transition?: [string | null, string | null] | null; events?: string[]; withheld?: [string, string][]; policies_disabled?: string[];
  tried?: { step: string; ok: boolean; reason?: string }[]; step?: string;
};

function Show({ v }: { v: unknown }) {
  if (v == null || v === "") return <span className="value-empty">空</span>;
  if (typeof v !== "object") return <span className="run-text">{String(v)}</span>;
  if (Array.isArray(v) && v.every((x) => typeof x !== "object")) return <>{v.join("、") || "无"}</>;
  return <pre className="run-json">{JSON.stringify(v, null, 2)}</pre>;
}

const Names = ({ ids }: { ids: string[] }) => <Space wrap size={[12, 0]}>{ids.map((id) => <ElementName key={id} id={id} />)}</Space>;
const empty = (v: unknown) => v == null || (Array.isArray(v) && v.length === 0);

/** 状态编号 -> 名称。运行记录没有写明是哪个对象的状态：各对象给出的名称一致才用，否则显示编号。 */
function useStateName() {
  const { members } = useLabels();
  return (code: string | null, other: string | null) => {
    if (code === null) return "（新建）";
    const names = new Set(Object.values(members).filter((m) => m.values?.[code] && (other === null || m.values[other])).map((m) => m.values![code]));
    return names.size === 1 ? [...names][0] : code;
  };
}

export function Input({ request }: { request: Request }) {
  const items = [
    ...(request?.target ? [{ key: "~target", label: "作用对象", children: `${request.target[0]} · ${request.target[1].slice(0, 8)}` }] : []),
    ...Object.entries(request?.inputs ?? {}).map(([k, v]) => ({ key: k, label: k, children: <Show v={v} /> })),
  ];
  return items.length ? <Descriptions size="small" column={1} items={items} /> : <Typography.Text type="secondary">没有输入</Typography.Text>;
}

export function Result({ d }: { d: Outcome }) {
  const state = useStateName();
  const [from, to] = d.transition ?? [null, null];
  const items = [
    ...(d.refused ? [{ key: "r", label: "拦下的原因", children: REFUSED[d.refused] ?? d.refused }] : []),
    ...(d.rule_id ? [{ key: "rule", label: "规则", children: <ElementName id={d.rule_id} /> }] : []),
    ...(!empty(d.failed) ? [{ key: "f", label: "不满足的条件", children: Array.isArray(d.failed) && d.failed.every((x) => typeof x !== "object") ? d.failed.join(" ") : <Show v={d.failed} /> }] : []),
    ...(!empty(d.missing) ? [{ key: "m", label: "缺少", children: <Show v={d.missing} /> }] : []),
    ...(d.error ? [{ key: "e", label: "错误", children: d.error }] : []),
    ...(d.message ? [{ key: "msg", label: "说明", children: <Show v={d.message} /> }] : []),
    ...(d.transition ? [{ key: "t", label: "状态变化", children: `${state(from, to)} → ${state(to, from)}` }] : []),
    ...(d.events?.length ? [{ key: "ev", label: "产生的事件", children: <Names ids={d.events} /> }] : []),
    ...(d.withheld?.length ? [{ key: "w", label: "没有写入的项", children: d.withheld.map(([rule, item]) => <div key={rule + item}>{item}：<ElementName id={rule} /></div>) }] : []),
    ...(d.policies_disabled?.length ? [{ key: "p", label: "没有启用的策略", children: <Names ids={d.policies_disabled} /> }] : []),
    ...(d.tried?.length ? [{ key: "tr", label: "尝试过的方式", children: <div>{d.tried.map((t) => (
      <div key={t.step}>{PARSE_STEP[t.step] ?? t.step}：{t.ok ? "成功" : "没有读到可用的文字"}{t.reason ? `（${t.reason}）` : ""}</div>))}</div> }] : []),
    ...(d.step ? [{ key: "st", label: "采用的方式", children: PARSE_STEP[d.step] ?? d.step }] : []),
  ];
  return items.length ? <Descriptions size="small" column={1} items={items} /> : <Typography.Text type="secondary">已执行，没有状态变化，也没有产生事件</Typography.Text>;
}

/** 一次调用一条，不用多列的表：右栏窄，表格会撑出去。 */
export function LlmCalls({ calls }: { calls: LlmCall[] }) {
  return (
    <div data-testid="llm-calls">
      <List size="small" dataSource={calls} locale={{ emptyText: "没有调用大模型" }} renderItem={(c) => (
        <List.Item>
          <Space direction="vertical" size={0} className="run-text">
            <span>{TASK[c.task] ?? c.task} · {c.model} {c.outcome === "error" && <Tag color="red">{c.fault ?? "出错"}</Tag>}{c.attempt > 1 && <Tag>第 {c.attempt} 次发送</Tag>}</span>
            <Typography.Text type="secondary">{when(c.at)} · {took(c.duration_ms)} · 输入 {c.tokens_in}{c.tokens_cached != null ? `（缓存命中 ${c.tokens_cached}）` : ""}，输出 {c.tokens_out} token · {yuan(c.cost)}</Typography.Text>
            {c.error && <Typography.Text type="danger">{c.error}</Typography.Text>}
          </Space>
        </List.Item>)} />
    </div>
  );
}

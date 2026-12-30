// 生成中的状态行、断线和失败的提示（界面约定 2.2；ask-ai-run.md 第 4.5、4.6 节）。
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Popover, Tooltip } from "antd";
import Markdown from "react-markdown";
import { get } from "../api";
import { instancesIn, type Part } from "./Answer";
import type { GNode, GStep } from "./Graph";
import { phrase, useNames } from "./steps";
import { Thinking } from "./Thought";

export type Failure = { step: string; at?: number; source: string; kind: string; tried?: number; actions: ("resume" | "rerun")[] };
export type Retry = { step: number; source: string; kind: string; attempt: number; wait: number };
export type Reconnect = { n: number; wait: number; lost: boolean; now: () => void };

const REASON: Record<string, string> = {
  限流: "大模型服务限流", 服务端错误: "大模型服务出错", 连不上: "连不上大模型服务", 超时: "大模型服务没有响应", 输出中断: "回答写到一半中断", 返回无效: "大模型返回的内容不完整",
  暂停调用: "大模型服务暂时用不了，约 1 分钟后恢复尝试", 时间用完: "大模型服务繁忙，到时限仍没有完成", 回答中断: "系统刚刚重启，回答中断", 出错: "查询出错",
  额度用完: "大模型账户余额不足，暂时不能回答，需要负责人处理", 密钥失效: "大模型服务的密钥失效，暂时不能回答，需要负责人处理", 上下文超长: "这次没能回答，需要负责人处理",
  内容不予回答: "大模型拒绝回答这段内容，换个问法再试", 请求错误: "大模型服务不接受这次请求",
};
const PLAIN = new Set(["暂停调用", "额度用完", "密钥失效", "上下文超长", "内容不予回答"]);  // 与停在哪一步无关

export function failedLine(f: Failure): string {
  const why = REASON[f.kind] ?? "系统出错", where = f.at && !PLAIN.has(f.kind) ? `，第 ${f.at} 步没有完成` : "";
  return `${why}${where}${f.tried ? `，已重试 ${f.tried} 次` : ""}。`;
}

/** 生成中的状态：一行，原地换字；需要说明原因时第二行用小字；大模型正在思考时，下面显示思考内容，开始写回答后收起。 */
export function Working({ steps, nodes, parts, names, writing, queued, compacting, retry, net, onOpen }: {
  steps: GStep[]; nodes?: GNode[]; parts: Part[]; names: Record<string, string>; writing?: boolean; queued?: string | null; compacting?: boolean; retry?: Retry | null; net?: Reconnect | null; onOpen: () => void;
}) {
  const name = useNames(nodes, { ...instancesIn(parts), ...names });
  const last = steps.at(-1), doing = last?.running ? `正在${phrase(last, name)}` : parts.length ? "正在写回答" : "正在思考";
  const thought = steps.filter((s) => s.thinking).at(-1)?.thinking;
  const [now, setNow] = useState(Date.now), began = useRef(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 250); return () => clearInterval(t); }, []);
  const key = net ? `n${net.n}` : retry ? `r${retry.step}-${retry.attempt}` : "", since = useRef({ key, at: began.current });
  if (since.current.key !== key) since.current = { key, at: Date.now() };
  const spent = (from: number) => `${Math.max(0, Math.floor((now - from) / 1000))} 秒`;
  const left = (wait: number) => { const s = Math.min(Math.ceil(wait), Math.ceil(wait - (now - since.current.at) / 1000)); return s > 0 ? `${s} 秒后` : ""; };
  const [head, meta, why] = net ? [`正在重新连接（第 ${net.n} 次）`, left(net.wait), "连接断开了，回答仍在后台继续"]
    : retry ? [`正在重试（第 ${retry.attempt} 次）`, left(retry.wait), `第 ${retry.step} 步 · ${REASON[retry.kind] ?? retry.kind}`]
    : queued ? ["正在排队", spent(new Date(queued).getTime()), "大模型服务繁忙，轮到后自动开始回答"]
    : compacting ? ["正在压缩较早的对话", spent(began.current), "完成后开始回答"]
    : [doing, spent(began.current), ""];
  return (
    <div className="run-row" role="status">
      <div><button type="button" className="ask-process ask-process-live" onClick={onOpen}><span>{head}</span></button>
        {meta && <small aria-hidden>{meta}</small>}{net && <button type="button" className="run-link" onClick={net.now}>立即重连</button>}</div>
      {why && <p>{why}</p>}
      {!why && !writing && thought && <Thinking text={thought} name={name} />}
    </div>
  );
}

export type Meter = { input: number; cached: number; known: number; output: number; output_ms: number; rounds: number; steps: number; used?: number; limit?: number };
const short = (x: number) => (x >= 999_950 ? `${+(x / 1e6).toFixed(1)}M` : x >= 1000 ? `${+(x / 1000).toFixed(1)}K` : String(x));

/** 输入框下方一行：本会话的 token 总数和缓存命中率，点开看明细；圆环是上下文已用占比。 */
export function MeterLine({ m }: { m: Meter }) {
  const hit = m.known ? `${Math.round((m.cached / m.known) * 100)}%` : null, total = `${short(m.input + m.output)} tok`;
  const rows: [string, string][] = [["Token 用量", total], ["缓存命中", hit ?? "未知"], ["未缓存输入", `${short(m.input - m.cached)} tok`], ["缓存读取", `${short(m.cached)} tok`],
    ["输出", `${short(m.output)} tok`], ["轮数", `${m.rounds} 轮`], ["步数", `${m.steps} 步`], ["输出速度", m.output_ms ? `${Math.round(m.output / (m.output_ms / 1000))} tok/s` : "未知"]];
  const p = m.limit ? (m.used ?? 0) / m.limit : null, pct = p === null ? "" : p < 0.01 ? "不到 1%" : `${Math.round(p * 100)}%`, c = 12 * Math.PI;
  return (
    <div className="ask-meter">
      <Popover trigger="click" placement="topLeft" title="本会话" overlayClassName="ask-usage" content={<dl>{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>}>
        <button type="button">{total}{hit && ` · 缓存命中 ${hit}`}</button></Popover>
      {p !== null && <Tooltip title={`上下文已用 ${pct}`}><span className="ask-ring" tabIndex={0} aria-label={`上下文已用 ${pct}`}>
        <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden><circle cx="8" cy="8" r="6" /><circle className="on" cx="8" cy="8" r="6" strokeDasharray={`${Math.min(1, p) * c} ${c}`} transform="rotate(-90 8 8)" /></svg>{pct}</span></Tooltip>}
    </div>
  );
}

/** 会话中的一行：较早的问答已压缩，点开看压缩后的内容（US-1804-AC20）。 */
export function Compacted({ conversation, id, count }: { conversation: string; id: string; count: number }) {
  const [open, setOpen] = useState(false), [body, setBody] = useState<{ asked: string[]; summary: string | null } | null>(null);
  const toggle = () => { setOpen(!open); if (!body) void get<{ asked: string[]; summary: string | null }>(`/api/conversations/${conversation}/compactions/${id}`).then(setBody); };
  return (
    <div data-testid="compacted">
      <div className="run-notice"><span>较早的 {count} 问已压缩<button type="button" aria-expanded={open} onClick={toggle}>{open ? "收起" : "查看"}</button></span></div>
      {open && body && <div className="ask-compacted">
        <p>AI 回答后面的问题时，读到的是下面的内容，不再读以上问答的全文。以上问答仍然完整保留。</p>
        <h4>你的提问<small>原话，由系统整理</small></h4>
        <ul>{body.asked.map((x) => <li key={x}>{x.split("｜").join(" · ")}</li>)}</ul>
        <h4>回答的要点<small>AI 归纳</small></h4>
        {body.summary ? <Markdown skipHtml>{body.summary}</Markdown> : <p>较早的回答没有归纳成功，后面会再试。</p>}
      </div>}
    </div>
  );
}

/** 系统的提示：在回答之外，两侧细线、灰字，与 AI 写的内容分开。 */
export function Notice({ children, title }: { children: ReactNode; title?: string }) {
  return (
    <div className="run-notice" role="alert"><span title={title}>
      <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden><circle cx="8" cy="8" r="6.5" /><path d="M8 4.6v4.2M8 11.2v.1" /></svg>{children}</span></div>
  );
}

export function Failed({ failure, onAct }: { failure: Failure; onAct: (action: "resume" | "rerun") => void }) {
  return (
    <Notice title={`${failure.source} · ${failure.step}：${failure.kind}`}>{failedLine(failure)}
      {failure.actions.includes("resume") && <button type="button" title="保留已完成的步骤，从没有完成的这一步接着做" onClick={() => onAct("resume")}>继续</button>}
      {failure.actions.includes("rerun") && <button type="button" title="重新读取最新数据，从头回答" onClick={() => onAct("rerun")}>重新回答</button>}</Notice>
  );
}

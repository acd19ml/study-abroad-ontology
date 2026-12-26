// 生成中的状态行、断线和失败的提示（界面约定 2.2；ask-ai-run.md 第 4.5、4.6 节）。
import { useEffect, useRef, useState, type ReactNode } from "react";
import { instancesIn, type Part } from "./Answer";
import type { GNode, GStep } from "./Graph";
import { phrase, useNames } from "./steps";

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

/** 生成中的状态，始终只有一行，原地换字；需要说明原因时第二行用小字。 */
export function Working({ steps, nodes, parts, names, queued, retry, net, onOpen }: {
  steps: GStep[]; nodes?: GNode[]; parts: Part[]; names: Record<string, string>; queued?: string | null; retry?: Retry | null; net?: Reconnect | null; onOpen: () => void;
}) {
  const name = useNames(nodes, { ...instancesIn(parts), ...names });
  const last = steps.at(-1), doing = last?.running ? `正在${phrase(last, name)}` : parts.length ? "正在写回答" : "正在思考";
  const [now, setNow] = useState(Date.now), began = useRef(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 250); return () => clearInterval(t); }, []);
  const key = net ? `n${net.n}` : retry ? `r${retry.step}-${retry.attempt}` : "", since = useRef({ key, at: began.current });
  if (since.current.key !== key) since.current = { key, at: Date.now() };
  const spent = (from: number) => `${Math.max(0, Math.floor((now - from) / 1000))} 秒`;
  const left = (wait: number) => { const s = Math.min(Math.ceil(wait), Math.ceil(wait - (now - since.current.at) / 1000)); return s > 0 ? `${s} 秒后` : ""; };
  const [head, meta, why] = net ? [`正在重新连接（第 ${net.n} 次）`, left(net.wait), "连接断开了，回答仍在后台继续"]
    : retry ? [`正在重试（第 ${retry.attempt} 次）`, left(retry.wait), `第 ${retry.step} 步 · ${REASON[retry.kind] ?? retry.kind}`]
    : queued ? ["正在排队", spent(new Date(queued).getTime()), "大模型服务繁忙，轮到后自动开始回答"]
    : [doing, spent(began.current), ""];
  return (
    <div className="run-row" role="status">
      <div><button type="button" className="ask-process ask-process-live" onClick={onOpen}><span>{head}</span></button>
        {meta && <small aria-hidden>{meta}</small>}{net && <button type="button" className="run-link" onClick={net.now}>立即重连</button>}</div>
      {why && <p>{why}</p>}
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

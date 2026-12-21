import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { askStream, getElement, getFocus, sendFeedback, type Answer, type Choice, type Focus, type StreamEvent } from "./api";

// 一轮的过程：每次调用大模型是一步，步内有思考、正文和工具调用
type Tool = { id: string; name: string; args: unknown; result?: string; chars?: number; ids?: string[] };
type Step = { thinking: string; text: string; tools: Tool[] };
type Turn = { question: string; focus?: Choice | null; steps: Step[]; answer?: Answer; error?: string;
  feedback?: "open" | "sent"; started: number };
// 页面里能打开的对象：由外壳（A 类）给出对象到页面的对应，这里不写业务内容
export type PageLink = (f: Focus) => string | undefined;

const ELEMENT_ID = /^[a-z]+\.[a-z_]+\.[a-z0-9_]+(\/\S+)?$/; // 模型元素编号的形状（如 act.x.y），只用来让编号可点

// “结论：”“说明：”“依据：”这类段首标题加粗，其余按 Markdown 显示
const emphasizeHeads = (t: string) => t.replace(/^(结论|说明|依据)([:：])/gm, "\n**$1**$2");

function MarkdownText({ text, open }: { text: string; open: (id: string) => void }) {
  return (
    <div className="md">
      <Markdown remarkPlugins={[remarkGfm]} components={{
        code: ({ children, className }) => {
          const s = String(children);
          return !className && ELEMENT_ID.test(s)
            ? <button className="link code" onClick={() => open(s)}>{s}</button>
            : <code className={className}>{children}</code>;
        },
        a: ({ href, children }) => <a href={href} target="_blank" rel="noreferrer">{children}</a>,
      }}>{emphasizeHeads(text)}</Markdown>
    </div>
  );
}

function ElementPanel({ id, onClose }: { id: string; onClose: () => void }) {
  const [data, setData] = useState<Record<string, unknown> | null>(null);
  useEffect(() => { getElement(id).then(setData); }, [id]);
  return (
    <aside className="panel">
      <div className="panel-head">
        <code>{id}</code>
        <button className="link" onClick={onClose}>关闭</button>
      </div>
      {data === null ? <p className="muted">读取中…</p> : (
        <dl>
          {Object.entries(data).filter(([k]) => k !== "模型版本").map(([k, v]) => (
            <div key={k}><dt>{k}</dt><dd>{typeof v === "string" ? v : JSON.stringify(v, null, 1)}</dd></div>
          ))}
        </dl>
      )}
    </aside>
  );
}

function Choices({ items, pick, pageLink }: { items: Choice[]; pick: (c: Choice) => void; pageLink?: PageLink }) {
  return (
    <div className="cited">
      {items[0]?.note && <h3>{items[0].note}</h3>}
      <ul>
        {items.map((c) => (
          <li key={c.id}>
            <button className="link" onClick={() => pick(c)}>{c.label}</button>
            <span className="muted"> {c.object_name}{c.status ? ` · ${c.status}` : ""}</span>
            {pageLink?.(c) && <> · <a href={pageLink(c)}>在页面中打开</a></>}
          </li>
        ))}
      </ul>
    </div>
  );
}

const argText = (a: unknown) => {
  if (a && typeof a === "object") {
    const e = Object.entries(a as Record<string, unknown>);
    return e.map(([k, v]) => `${k}: ${typeof v === "string" ? v : JSON.stringify(v)}`).join("，");
  }
  return String(a ?? "");
};

function ToolRow({ t, open }: { t: Tool; open: (id: string) => void }) {
  const [show, setShow] = useState(false);
  const pending = t.result === undefined;
  return (
    <div className={`tool${pending ? " pending" : ""}`}>
      <button className="tool-head" onClick={() => setShow(!show)}>
        <span className="caret">{show ? "▾" : "▸"}</span>
        <span className="tool-name">{t.name}</span>
        <span className="tool-args">{argText(t.args)}</span>
        <span className="tool-state">{pending ? "查询中…" : `${t.chars?.toLocaleString()} 字`}</span>
      </button>
      {show && (
        <div className="tool-body">
          <h4>参数</h4>
          <pre>{JSON.stringify(t.args, null, 2)}</pre>
          {!pending && (
            <>
              {t.ids && t.ids.length > 0 && (
                <p className="ids">涉及元素：{t.ids.map((i) => (
                  <button key={i} className="link code" onClick={() => open(i)}>{i}</button>))}</p>
              )}
              <h4>结果{(t.chars ?? 0) > (t.result?.length ?? 0) ? "（只显示前一部分）" : ""}</h4>
              <pre>{t.result}</pre>
            </>
          )}
        </div>
      )}
    </div>
  );
}

function Thinking({ text, live }: { text: string; live: boolean }) {
  const [show, setShow] = useState(false);
  const last = text.trim().split("\n").filter(Boolean).pop() ?? "";
  return (
    <div className="thinking">
      <button className="tool-head" onClick={() => setShow(!show)}>
        <span className="caret">{show ? "▾" : "▸"}</span>
        <span className="tool-name">{live ? "思考中…" : "思考"}</span>
        {!show && <span className="tool-args">{last.slice(-80)}</span>}
      </button>
      {show && <div className="thinking-body">{text}</div>}
    </div>
  );
}

// 过程时间线：作答时展开，答完收起为一行摘要
function Process({ turn, open }: { turn: Turn; open: (id: string) => void }) {
  const live = !turn.answer && !turn.error;
  const [show, setShow] = useState(true);
  useEffect(() => { if (!live) setShow(false); }, [live]);
  const final = turn.steps.length - 1;
  const tools = turn.steps.reduce((n, s) => n + s.tools.length, 0);
  if (turn.steps.every((s) => !s.thinking && !s.tools.length && !s.text)) return null;
  return (
    <div className="process">
      <button className="process-head" onClick={() => setShow(!show)}>
        <span className="caret">{show ? "▾" : "▸"}</span> 过程 · {turn.steps.length} 步 · {tools} 次工具调用
        {live && <span className="dot" />}
      </button>
      {show && turn.steps.map((s, i) => (
        <div key={i} className="step">
          {s.thinking && <Thinking text={s.thinking} live={live && i === final && !s.text && !s.tools.length} />}
          {/* 调了工具的一步，其中的正文是中间的说明；最后一步的正文是回答，在下面显示 */}
          {s.text && s.tools.length > 0 && <p className="interim">{s.text}</p>}
          {s.tools.map((t) => <ToolRow key={t.id} t={t} open={open} />)}
        </div>
      ))}
    </div>
  );
}

function TurnView({ turn, update, open, pick, pageLink }: { turn: Turn; update: (t: Partial<Turn>) => void; open: (id: string) => void;
  pick: (c: Choice) => void; pageLink?: PageLink }) {
  const [note, setNote] = useState("");
  const a = turn.answer;
  const last = turn.steps[turn.steps.length - 1];
  const text = a ? a.answer : last && !last.tools.length ? last.text : "";
  const live = !a && !turn.error;
  return (
    <section className="turn">
      <p className="question">{turn.question}</p>
      {turn.focus && <p className="muted">当时焦点：{turn.focus.object_name} · {turn.focus.label}</p>}
      <Process turn={turn} open={open} />
      {text && <MarkdownText text={text + (live ? " ▍" : "")} open={open} />}
      {live && !text && <p className="muted">正在查询模型并作答…</p>}
      {turn.error && <p className="error">出错了：{turn.error}</p>}
      {a && (
        <>
          {a.choices?.length > 0 && <Choices items={a.choices} pick={pick} pageLink={pageLink} />}
          {a.cited.length > 0 && (
            <div className="cited">
              <h3>引用的模型元素</h3>
              <ul>
                {a.cited.map((c) => (
                  <li key={c.id}>
                    <button className="link" onClick={() => open(c.id)}>{c.name}</button>
                    <span className="muted"> {c.kind} · {c.id}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div className="meta">
            <span>{a.llm} · 模型 {a.model_version} · {a.tool_calls} 次查询 · {a.seconds} 秒 · ¥{a.cost}</span>
            {turn.feedback === "sent" ? <span className="ok">已记录，谢谢</span> : turn.feedback === "open" ? (
              <span className="fb">
                <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="哪里错了（可不填）" />
                <button onClick={() => sendFeedback(a.run_id, note).then(() => update({ feedback: "sent" }))}>提交</button>
              </span>
            ) : (
              <button className="wrong" onClick={() => update({ feedback: "open" })}>答错了</button>
            )}
          </div>
        </>
      )}
    </section>
  );
}

// 把一个过程事件并入这一轮
function apply(t: Turn, e: StreamEvent): Turn {
  const steps = t.steps.slice();
  const cur = () => {
    if (!steps.length) steps.push({ thinking: "", text: "", tools: [] });
    const s = { ...steps[steps.length - 1] };
    steps[steps.length - 1] = s;
    return s;
  };
  switch (e.type) {
    case "step": steps.push({ thinking: "", text: "", tools: [] }); break;
    case "thinking": { const s = cur(); s.thinking += e.text; break; }
    case "text": { const s = cur(); s.text += e.text; break; }
    case "tool_call": { const s = cur(); s.tools = [...s.tools, { id: e.id, name: e.name, args: e.args }]; break; }
    case "tool_result": {
      const s = cur();
      s.tools = s.tools.map((x) => (x.id === e.id ? { ...x, result: e.result, chars: e.chars, ids: e.ids } : x));
      break;
    }
    case "done": { const { type: _, ...answer } = e; return { ...t, steps, answer }; }
    case "error": return { ...t, steps, error: e.error };
  }
  return { ...t, steps };
}

export default function App({ initialFocus, pageLink }: { initialFocus?: Focus | null; pageLink?: PageLink } = {}) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [focus, setFocus] = useState<Choice | null>(null);
  useEffect(() => {
    if (initialFocus) getFocus(initialFocus).then(setFocus);
  }, [initialFocus?.object, initialFocus?.id]);
  const [q, setQ] = useState("");
  const [panel, setPanel] = useState<string | null>(null);
  const busy = turns.some((t) => !t.answer && !t.error);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { if (busy) end.current?.scrollIntoView({ block: "end" }); }, [turns, busy]);

  const update = (i: number) => (patch: Partial<Turn>) =>
    setTurns((ts) => ts.map((t, j) => (j === i ? { ...t, ...patch } : t)));

  const submit = () => {
    const question = q.trim();
    if (!question || busy) return;
    const i = turns.length;
    setTurns((ts) => [...ts, { question, focus, steps: [], started: Date.now() }]);
    setQ("");
    const on = (e: StreamEvent) => setTurns((ts) => ts.map((t, j) => (j === i ? apply(t, e) : t)));
    askStream(question, focus, on).then(
      () => setTurns((ts) => ts.map((t, j) => (j === i && !t.answer && !t.error ? { ...t, error: "连接中断，没有收到完整回答" } : t))),
      (e: Error) => update(i)({ error: e.message }));
  };

  return (
    <div className="layout">
      <main>
        <h1>提问</h1>
        <p className="muted">回答依据业务语义模型和系统中的业务数据；过程中的思考和每次查询都可展开查看，回答中的元素编号点一下可看原文。AI 给出的选项点一下即成为当前焦点，“这、他、这一稿”按焦点理解。回答不对请点“答错了”。</p>
        {turns.map((t, i) => <TurnView key={i} turn={t} update={update(i)} open={setPanel} pick={setFocus} pageLink={pageLink} />)}
        <div ref={end} />
        {focus && (
          <p className="focus">
            当前：{focus.object_name} · {focus.label}
            {pageLink?.(focus) && <> · <a href={pageLink(focus)}>在页面中打开</a></>}
            <button className="link" onClick={() => setFocus(null)} title="清除焦点">×</button>
          </p>
        )}
        <div className="ask">
          <textarea value={q} onChange={(e) => setQ(e.target.value)} rows={3} placeholder="输入问题，Ctrl+Enter 发送"
            onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) submit(); }} />
          <button onClick={submit} disabled={busy || !q.trim()}>{busy ? "作答中…" : "提问"}</button>
        </div>
      </main>
      {panel && <ElementPanel key={panel} id={panel} onClose={() => setPanel(null)} />}
    </div>
  );
}

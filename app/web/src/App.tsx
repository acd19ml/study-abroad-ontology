import { useEffect, useState } from "react";
import { ask, getElement, getFocus, sendFeedback, type Answer, type Choice, type Focus } from "./api";

type Turn = { question: string; focus?: Choice | null; answer?: Answer; error?: string; feedback?: "open" | "sent" };
// 页面里能打开的对象：由外壳（A 类）给出对象到页面的对应，这里不写业务内容
export type PageLink = (f: Focus) => string | undefined;

// 回答按“结论 / 说明 / 依据”分段显示；没有这几个标题时整段显示
function sections(text: string): { title: string; body: string }[] {
  const parts = text.split(/^(结论|说明|依据)[:：]/m);
  if (parts.length < 3) return [{ title: "", body: text }];
  const out = [];
  for (let i = 1; i < parts.length; i += 2) out.push({ title: parts[i], body: parts[i + 1].trim() });
  return out;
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

function TurnView({ turn, update, open, pick, pageLink }: { turn: Turn; update: (t: Partial<Turn>) => void; open: (id: string) => void;
  pick: (c: Choice) => void; pageLink?: PageLink }) {
  const [note, setNote] = useState("");
  const a = turn.answer;
  return (
    <section className="turn">
      <p className="question">{turn.question}</p>
      {turn.focus && <p className="muted">当时焦点：{turn.focus.object_name} · {turn.focus.label}</p>}
      {turn.error && <p className="error">出错了：{turn.error}</p>}
      {!a && !turn.error && <p className="muted">正在查询模型并作答，通常需要半分钟到一分钟…</p>}
      {a && (
        <>
          {sections(a.answer).map((s, i) => (
            <div key={i} className="section">
              {s.title && <h3>{s.title}</h3>}
              <p className="body">{s.body}</p>
            </div>
          ))}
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

export default function App({ initialFocus, pageLink }: { initialFocus?: Focus | null; pageLink?: PageLink } = {}) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [focus, setFocus] = useState<Choice | null>(null);
  useEffect(() => {
    if (initialFocus) getFocus(initialFocus).then(setFocus);
  }, [initialFocus?.object, initialFocus?.id]);
  const [q, setQ] = useState("");
  const [panel, setPanel] = useState<string | null>(null);
  const busy = turns.some((t) => !t.answer && !t.error);

  const update = (i: number) => (patch: Partial<Turn>) =>
    setTurns((ts) => ts.map((t, j) => (j === i ? { ...t, ...patch } : t)));

  const submit = () => {
    const question = q.trim();
    if (!question || busy) return;
    const i = turns.length;
    setTurns((ts) => [...ts, { question, focus }]);
    setQ("");
    ask(question, focus).then((answer) => update(i)({ answer }), (e: Error) => update(i)({ error: e.message }));
  };

  return (
    <div className="layout">
      <main>
        <h1>提问</h1>
        <p className="muted">回答依据业务语义模型和系统中的业务数据；每条回答列出所依据的模型元素，点名称可查看原文。AI 给出的选项点一下即成为当前焦点，“这、他、这一稿”按焦点理解。回答不对请点“答错了”。</p>
        {turns.map((t, i) => <TurnView key={i} turn={t} update={update(i)} open={setPanel} pick={setFocus} pageLink={pageLink} />)}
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

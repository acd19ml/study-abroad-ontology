import { useEffect, useState } from "react";
import { ask, getElement, sendFeedback, type Answer } from "./api";

type Turn = { question: string; answer?: Answer; error?: string; feedback?: "open" | "sent" };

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

function TurnView({ turn, update, open }: { turn: Turn; update: (t: Partial<Turn>) => void; open: (id: string) => void }) {
  const [note, setNote] = useState("");
  const a = turn.answer;
  return (
    <section className="turn">
      <p className="question">{turn.question}</p>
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

export default function App() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [q, setQ] = useState("");
  const [panel, setPanel] = useState<string | null>(null);
  const busy = turns.some((t) => !t.answer && !t.error);

  const update = (i: number) => (patch: Partial<Turn>) =>
    setTurns((ts) => ts.map((t, j) => (j === i ? { ...t, ...patch } : t)));

  const submit = () => {
    const question = q.trim();
    if (!question || busy) return;
    const i = turns.length;
    setTurns((ts) => [...ts, { question }]);
    setQ("");
    ask(question).then((answer) => update(i)({ answer }), (e: Error) => update(i)({ error: e.message }));
  };

  return (
    <div className="layout">
      <main>
        <h1>提问</h1>
        <p className="muted">回答只依据业务语义模型；每条回答列出所依据的模型元素，点名称可查看原文。回答不对请点“答错了”。</p>
        {turns.map((t, i) => <TurnView key={i} turn={t} update={update(i)} open={setPanel} />)}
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

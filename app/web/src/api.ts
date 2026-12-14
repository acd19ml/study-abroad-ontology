// 页面只调用 app/agent/server.py 的三个接口；页面里不写业务内容（ADR 0003）
export type Cited = { id: string; name: string; kind: string };
export type Answer = {
  run_id: string;
  answer: string;
  cited: Cited[];
  model_version: string;
  llm: string;
  seconds: number;
  cost: number;
  tool_calls: number;
};

async function post<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await r.json();
  if (!r.ok) throw new Error(data.error ?? `HTTP ${r.status}`);
  return data as T;
}

export const ask = (question: string) => post<Answer>("/api/ask", { question });
export const sendFeedback = (run_id: string, note: string) => post("/api/feedback", { run_id, note });
export const getElement = async (id: string): Promise<Record<string, unknown>> =>
  (await fetch(`/api/element?id=${encodeURIComponent(id)}`)).json();

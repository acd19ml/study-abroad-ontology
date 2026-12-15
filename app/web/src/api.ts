// 页面只调用 app/agent/server.py 的三个接口；页面里不写业务内容（ADR 0003）
export type Cited = { id: string; name: string; kind: string };
// 对话焦点与可选组件（US-1805）：对象编号 + 实例 id，标识和状态由语义服务按模型读出
export type Focus = { object: string; id: string };
export type Choice = Focus & { object_name: string; label: string; status?: string | null; note?: string };
export type Answer = {
  run_id: string;
  answer: string;
  cited: Cited[];
  model_version: string;
  llm: string;
  seconds: number;
  cost: number;
  tool_calls: number;
  choices: Choice[];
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

export const ask = (question: string, focus?: Focus | null) => post<Answer>("/api/ask", { question, focus: focus ?? null });
export const getFocus = async (f: Focus): Promise<Choice | null> => {
  const r = await fetch(`/api/focus?object=${encodeURIComponent(f.object)}&id=${encodeURIComponent(f.id)}`);
  return r.ok ? r.json() : null;
};
export const sendFeedback = (run_id: string, note: string) => post("/api/feedback", { run_id, note });
export const getElement = async (id: string): Promise<Record<string, unknown>> =>
  (await fetch(`/api/element?id=${encodeURIComponent(id)}`)).json();

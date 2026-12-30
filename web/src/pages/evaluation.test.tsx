// 观测台：问题分析、抽查、归因、整段对话、通知，和“我的反馈”（US-1901-AC8、AC10、AC13、AC15，US-1902，US-1905，US-1907）。
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { LabelsProvider } from "../model/labels";
import { Attributions } from "./Attributions";
import { MyFeedback } from "./MyFeedback";
import { Questions } from "./Questions";
import { RunDetail } from "./RunDetail";
import { Spot } from "./Spot";
import { Thread } from "./Thread";

let calls: { method: string; path: string; body: any }[] = [];
function serve(handler: (method: string, path: string, body: any) => unknown) {
  calls = [];
  vi.stubGlobal("fetch", async (input: Request) => {
    const url = new URL(input.url), text = input.method === "GET" ? "" : await input.text(), body = text ? JSON.parse(text) : undefined;
    calls.push({ method: input.method, path: url.pathname + url.search, body });
    const out = handler(input.method, url.pathname + url.search, body);
    return new Response(JSON.stringify(out ?? {}), { status: out === undefined ? 404 : 200, headers: { "content-type": "application/json" } });
  });
}
const page = (path: string) => render(
  <LabelsProvider value={{ elements: { "cap.a": { name: "甲能力" } }, members: {} }}><MemoryRouter initialEntries={[path]}><Routes>
    <Route path="/observe/questions" element={<Questions />} /><Route path="/observe/spot" element={<Spot />} /><Route path="/observe/attributions" element={<Attributions />} />
    <Route path="/observe/runs/:id" element={<RunDetail />} /><Route path="/observe/runs/:id/thread" element={<Thread />} /><Route path="/feedback" element={<MyFeedback />} />
  </Routes></MemoryRouter></LabelsProvider>);
const at = "2026-12-21T08:00:00Z";

test("questions are listed by type, and the reasons AI could not answer narrow the list", async () => {
  serve((_, p) => p.startsWith("/api/questions") ? {
    topics: [{ topic: "cap.a", asked: 3, ms: 2000, first_ms: 900, cost: 0.02, slow: 1, costly: 0, unanswered: 2, wrong: 0, limits: { ms: 1000, cost: 0.05 } }, { topic: null, asked: 1, ms: null, first_ms: null, cost: null, slow: 0, costly: 0, unanswered: 0, wrong: 0, limits: { ms: 1, cost: 1 } }],
    unanswered: [{ run_id: "r1", question: "问一", topic: "cap.a", at, reason: "没有数据" }, { run_id: "r2", question: "问二", topic: "cap.a", at, reason: "查询故障" }],
    repeated: [], stopped: [{ run_id: "r3", question: null, topic: null, at }] } : { items: [{ kind: "cost", cost: 203.1, alert: 200 }] });
  page("/observe/questions");
  expect((await screen.findByRole("link", { name: "甲能力" })).getAttribute("href")).toContain("type=cap.a");
  expect(screen.getByRole("link", { name: "归不了类" }).getAttribute("href")).toContain("type=none");
  expect(screen.getByText(/本月大模型费用 ¥203.1000，已到告警线/)).toBeTruthy();
  expect(screen.getByText("（内容已到期删除）")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: /没有数据/ }));
  expect(screen.getByText("问一")).toBeTruthy();
  expect(screen.queryByText("问二")).toBeNull();
});

test("two alike questions are shown side by side, and are handled after reading the first one", async () => {
  let handled: string | null = null;
  serve((m, p, body: any) => {
    if (m === "PUT") handled = body.handling;
    return p.startsWith("/api/questions") ? { topics: [], unanswered: [], stopped: [], repeated: [{ run_id: "r1", question: "每学期学费多少", topic: null, at, answer: "**没有录入**", handled, then: { run_id: "r2", question: "全程学费多少", topic: null, at, answer: "也没有", status: "completed" } }] }
      : p.startsWith("/api/runs/r1") && m === "GET" ? { ...RUN, id: "r1", feedback: [], case: null } : { ok: true, items: [] };
  });
  page("/observe/questions?since=2026-12-20&until=2026-12-26");
  const link = await screen.findByRole("link", { name: "每学期学费多少" });
  expect(document.body.textContent).toContain("没有录入");
  expect(document.body.textContent).not.toContain("**");
  expect([...document.querySelectorAll("mark")].map((x) => x.textContent)).toEqual(["每学期", "全程"]);
  expect(screen.getByText("未处理")).toBeTruthy();
  expect(screen.queryByRole("radio")).toBeNull();
  await userEvent.click(link);
  const card = within(await screen.findByTestId("repeat"));
  await userEvent.click(card.getByText("缺数据"));
  await waitFor(() => expect(calls.find((c) => c.method === "PUT")).toMatchObject({ path: "/api/runs/r1/repeat", body: { handling: "没有数据" } }));
  await userEvent.click(card.getByText("回答有错"));
  await userEvent.type(card.getByLabelText("错在哪里"), "漏了一项");
  await userEvent.click(card.getByRole("button", { name: /确\s*定/ }));
  await waitFor(() => expect(calls.find((c) => c.method === "POST")).toMatchObject({ path: "/api/runs/r1/evaluation", body: { passed: false, note: "漏了一项" } }));
});

const ROWS = [{ id: "r1", question: "问一", topic: "cap.a", spot: null }, { id: "r2", question: "问二", topic: null, spot: { passed: false, note: "少一项" } }];

test("the spot-check list only shows results and leads to the run, where the answer can be read", async () => {
  serve((_, p) => p.startsWith("/api/runs?view=spot") ? { runs: ROWS } : { ok: true });
  page("/observe/spot?since=2026-12-20&until=2026-12-26&batch=2");
  expect(await screen.findByText("这一批还有 1 条")).toBeTruthy();
  const [one, two] = screen.getAllByTestId("spot");
  expect(one.textContent).toContain("未判断");
  expect(two.textContent).toContain("错在：少一项");
  expect(screen.queryByRole("radio")).toBeNull();
  expect(within(one).getByRole("link", { name: "问一" }).getAttribute("href")).toBe("/observe/runs/r1?spot=2&since=2026-12-20&until=2026-12-26");
});

test("an answer is judged on its run page, wrong ones with a reason, then the next one follows", async () => {
  let rows: any[] = ROWS;
  serve((m, p, body) => {
    if (m === "POST") rows = [{ ...ROWS[0], spot: body }, ROWS[1]];
    return p.startsWith("/api/runs?view=spot") ? { runs: rows } : p.startsWith("/api/runs/r") && m === "GET" ? { ...RUN, id: p.split("/").at(-1), feedback: [], case: null } : { ok: true };
  });
  page("/observe/runs/r1?spot=2&since=2026-12-20&until=2026-12-26");
  const card = within(await screen.findByTestId("judge"));
  expect(await card.findByText("第 1 / 2 条")).toBeTruthy();
  expect(calls.some((c) => c.path === "/api/runs?view=spot&since=2026-12-20&until=2026-12-26&batch=2")).toBe(true);
  await userEvent.click(card.getByText("答错"));
  expect(calls.some((c) => c.method === "POST")).toBe(false);
  expect(card.getByRole("button", { name: /确\s*定/ }).hasAttribute("disabled")).toBe(true);
  await userEvent.type(card.getByLabelText("错在哪里"), "应为两封");
  await userEvent.click(card.getByRole("button", { name: /确\s*定/ }));
  await waitFor(() => expect(calls.find((c) => c.method === "POST")).toMatchObject({ path: "/api/runs/r1/evaluation", body: { passed: false, note: "应为两封" } }));
  expect(await card.findByText(/错在：应为两封/)).toBeTruthy();
  await userEvent.click(card.getByRole("link", { name: "下一条" }));
  expect(await screen.findByText("第 2 / 2 条")).toBeTruthy();
  expect(screen.getByRole("link", { name: "回到这一批" }).getAttribute("href")).toBe("/observe/spot?since=2026-12-20&until=2026-12-26&batch=2");
});

test("a run opened from elsewhere is not up for judging", async () => {
  serve((_, p) => p === "/api/runs/r1" ? { ...RUN, feedback: [], case: null } : { ok: true });
  page("/observe/runs/r1");
  expect(await screen.findByText("不能。")).toBeTruthy();
  expect(screen.queryByTestId("judge")).toBeNull();
});

const CHOICES = { types: ["cap.a"], impacts: [{ key: "high", name: "高", means: "误事" }, { key: "low", name: "低", means: "不误事" }], behaviors: [{ key: "answer", name: "回答" }, { key: "decline", name: "说明答不了" }],
  layers: [{ key: "invalid", name: "反馈不成立", does: "结案" }, { key: "data", name: "业务数据", does: "改数据" }, { key: "retrieval", name: "AI 查找", does: "改提示" }] };
const EXAM = { question: "张三能办吗", behavior: "answer", conclusion: "能", must: ["能办"], must_not: ["不能"], variants: [] };
const CASE = { state: "open", layer: null, topic: null, impact: null, note: null, same_as: null, same: [], exam: null, missed: null, recheck: null, change: null, fixed_model: null, fixed_app: null,
  draft: { layer: "retrieval", why: "只查了一种", step: 2, impact: "high", business_fact: false, same: [{ run_id: "r7", question: "可以办吗" }], exam: EXAM } };
const RUN = { id: "r1", kind: "ask", activity_id: null, actor: "consultant", via: "page", outcome: "ok", status: "completed", model_version: "v1", started_at: at, duration_ms: 900, cost: 0.1, hidden: false, hidden_at: null,
  question: "能办吗", topic: "cap.a", first_ms: 500, checks: [{ criterion: "工具出错", note: "第 2 步" }], history: [], parts: [{ type: "text", para: 1, markdown: "不能。", refs: [] }], returns: {}, steps: [], llm_calls: [],
  feedback: [{ source: "asker", passed: false, note: "可以的", created_at: at }], conversation: [], choices: CHOICES, case: CASE };

test("cause, exam and fix are confirmed one after another, starting from the draft", async () => {
  let state: any = CASE;
  serve((m, p, body) => {
    if (p.startsWith("/api/definitions")) return { items: [{ id: "rule.max", name: "最大重量", kind: "规则", text: "一箱最重多少" }] };
    if (p.startsWith("/api/runs/r1/lookup")) return { want: "rule.max", name: "最大重量", cause: "alias", keywords: ["多重"], said: "缺少这种说法", does: "给它补别名" };
    if (m === "PUT" && p.endsWith("r1/attribution")) state = { ...state, ...body, state: "settled" };
    if (m === "PUT" && p.endsWith("/exam")) state = { ...state, exam: { ...body, basis: [] } };
    if (p.endsWith("/recheck")) state = { ...state, recheck: { run_id: "r9", status: "completed" } };
    if (p.endsWith("/fix")) state = { ...state, state: "fixed", change: body.change, fixed_model: "v2", fixed_app: "p2" };
    if (p === "/api/runs/r9") return { ...RUN, id: "r9", parts: [{ type: "text", para: 1, markdown: "能。", refs: [] }], case: null };
    return p === "/api/runs/r1" ? { ...RUN, case: state } : { ok: true };
  });
  page("/observe/runs/r1");
  const card = within(await screen.findByTestId("attribution"));
  expect(card.getByText("只查了一种")).toBeTruthy();
  expect(screen.getByText("工具出错（第 2 步）")).toBeTruthy();
  await userEvent.click(card.getByLabelText("可以办吗"));
  const next = card.getByRole("button", { name: "确认，下一步写考题" });
  expect(next.hasAttribute("disabled")).toBe(true);  // 还没有写明应该找到哪个定义
  await userEvent.click(card.getByRole("combobox", { name: "应该找到哪个定义" }));
  await userEvent.click(await screen.findByText("最大重量（规则）"));
  expect(await card.findByText("缺少这种说法")).toBeTruthy();
  expect(card.getByText("给它补别名")).toBeTruthy();
  expect(card.getByText("当时用的关键词：多重")).toBeTruthy();
  await userEvent.click(card.getByRole("button", { name: "确认，下一步写考题" }));
  await waitFor(() => expect(calls.filter((c) => c.method === "PUT").map((c) => [c.path, c.body])).toEqual([
    ["/api/runs/r1/attribution", { layer: "retrieval", impact: "high", topic: "cap.a", note: null, want: "rule.max" }], ["/api/runs/r7/attribution", { same_as: "r1" }]]));
  const answer = await card.findByLabelText("正确的结论");
  await userEvent.type(answer, "办");
  await userEvent.click(card.getByRole("button", { name: "上一步" }));
  await userEvent.click(card.getByText("考题"));
  expect((card.getByLabelText("正确的结论") as HTMLTextAreaElement).value).toBe("能办");  // 返回后填写的内容还在
  await userEvent.click(card.getByRole("button", { name: "确认为标准答案" }));
  await waitFor(() => expect(calls.at(-1) && calls.find((c) => c.path.endsWith("/exam"))!.body).toEqual({ ...EXAM, conclusion: "能办", settled: false }));
  await userEvent.click(await card.findByRole("button", { name: "用原问题再问一次" }));
  expect(await card.findByText("能。")).toBeTruthy();
  await userEvent.type(card.getByLabelText("改了什么"), "补了说明");
  await userEvent.click(card.getByRole("button", { name: "答对了，标为已改正" }));
  expect(await card.findByText("已改正：补了说明")).toBeTruthy();
});

test("closing a case as not valid needs a reason for the asker", async () => {
  serve((_, p) => (p === "/api/runs/r1" ? RUN : { ok: true }));
  page("/observe/runs/r1");
  const card = within(await screen.findByTestId("attribution"));
  await userEvent.click(card.getByRole("radio", { name: /反馈不成立/ }));
  const ok = card.getByRole("button", { name: "确认，结案" });
  expect(ok.hasAttribute("disabled")).toBe(true);
  await userEvent.type(card.getByLabelText("情况说明"), "原来是对的");
  await userEvent.click(ok);
  await waitFor(() => expect(calls.find((c) => c.method === "PUT")!.body).toEqual({ layer: "invalid", impact: null, topic: "cap.a", note: "原来是对的", want: null }));
});

test("the cases waiting for a cause are shown first", async () => {
  const item = (run_id: string, state: string, more = {}) => ({ run_id, state, question: run_id, layer: null, drafted: "data", impact: "high", topic: null, exam: false, notes: ["不对"], times: 2, ...more });
  serve((_, p) => (p === "/api/attributions" ? { items: [item("甲", "open"), item("乙", "settled", { layer: "data" })], counts: { open: 1, settled: 1, fixed: 0, invalid: 0 }, layers: CHOICES.layers } : { items: [] }));
  page("/observe/attributions");
  const row = within((await screen.findByRole("link", { name: "甲" })).closest("tr")!);
  expect(row.getByText("AI 初判")).toBeTruthy();
  expect(screen.queryByRole("link", { name: "乙" })).toBeNull();
  await userEvent.click(screen.getByRole("tab", { name: "已归因 1" }));
  expect(within((await screen.findByRole("link", { name: "乙" })).closest("tr")!).getByText("待确认")).toBeTruthy();
  expect(screen.getByRole("tab", { name: "归因 1" })).toBeTruthy();
});

test("the whole conversation marks the question being read and lists its earlier runs", async () => {
  const m = (seq: number, run_id: string, more = {}) => ({ seq, question: `问${seq}`, focus: null, status: "completed", answer: `答${seq}`, run_id, cost: 0.1, tokens_in: 100, cached: 80, wrong: false, earlier: [], ...more });
  serve(() => ({ messages: [m(1, "r1"), m(2, "r2", { earlier: ["r0"], wrong: true })], meter: { input: 200, cached: 150, known: 200, output: 9, rounds: 2 } }));
  page("/observe/runs/r2/thread");
  const second = (await screen.findByText(/第 2 问/)).closest(".ant-card") as HTMLElement;
  expect(second.textContent).toContain("正在看");
  expect(second.textContent).toContain("缓存命中 80%");
  expect(within(second).getByRole("link", { name: "第 1 次运行" }).getAttribute("href")).toBe("/observe/runs/r0");
  expect(screen.getByText("75%")).toBeTruthy();
});

test("the asker sees the state and the outcome of each feedback", async () => {
  serve(() => ({ items: [{ at, note: "不对", question: "问一", conversation: "c1", state: "settled", said: "AI 没有查到已有的依据" }, { at: "2026-12-20T08:00:00Z", note: null, question: "问二", conversation: "c1", state: "open", said: null }] }));
  page("/feedback");
  const row = (await screen.findByRole("link", { name: "问一" })).closest("tr")!;
  for (const text of ["你写的：不对", "正在改", "AI 没有查到已有的依据"]) expect(row.textContent).toContain(text);
  expect(screen.getByText("待处理")).toBeTruthy();
});

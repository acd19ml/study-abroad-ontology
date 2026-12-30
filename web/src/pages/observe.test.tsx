// 观测台页面（工单 10 第 4 段；US-1901、US-1906）：假的接口，看列表视图、详情回放、查看身份、“答错了”、按角色显示。
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { LabelsProvider, type Labels } from "../model/labels";
import { Observe } from "./Observe";
import { RunDetail } from "./RunDetail";
import { Ask } from "./Ask";
import { Shell } from "./Shell";

const labels: Labels = { elements: {}, members: {} };
type Handler = (method: string, path: string, body: any, headers: Headers) => [number, unknown];
let calls: { method: string; path: string; body: any; headers: Headers }[] = [];
function serve(handler: Handler) {
  calls = [];
  vi.stubGlobal("fetch", async (input: Request) => {
    const url = new URL(input.url);
    const text = input.method === "GET" ? "" : await input.text();
    const body = text ? JSON.parse(text) : undefined;
    calls.push({ method: input.method, path: url.pathname + url.search, body, headers: input.headers });
    const [status, data] = handler(input.method, url.pathname + url.search, body, input.headers);
    return new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
  });
}
const OP = { user_id: "u-op", login: "owner", roles: ["operator"], permissions: ["run:read"] };
const CONS = { user_id: "u-c", login: "c1", roles: ["consultant"], permissions: ["workspace:read", "program:read", "student:read", "application:read"] };
const page = (path: string) => render(
  <LabelsProvider value={labels}>
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/observe" element={<Observe />} />
        <Route path="/observe/runs/:id" element={<RunDetail />} />
        <Route path="/ask/:cid" element={<Ask />} />
      </Routes>
    </MemoryRouter>
  </LabelsProvider>,
);

const ROW = { id: "r1", kind: "ask", activity_id: null, actor: "consultant", via: "page", outcome: "ok", status: "completed",
  unsupported: 1, model_version: "v1", started_at: "2026-12-21T08:00:00Z", duration_ms: 900, cost: 0.25, costly: true, feedback: 1,
  question: "能递交吗", hidden: true, hidden_at: null };

test("the run list switches views and opens a run", async () => {
  serve((m, p) => (p === "/api/runs/r1" ? [200, DETAIL] : p.startsWith("/api/runs") ? [200, { runs: p.includes("view=overreach") ? [ROW] : [] }] : [200, { items: [] }]));
  page("/observe");
  await userEvent.click(await screen.findByRole("tab", { name: "越界" }));
  const row = await screen.findByText("能递交吗");
  expect(calls.some((c) => c.path.includes("view=overreach"))).toBe(true);
  const tr = row.closest("tr")!;
  expect(within(tr).getByText("¥0.2500")).toBeTruthy();
  expect(within(tr).getByText("偏高")).toBeTruthy();
  expect(within(tr).getByText("已删除会话")).toBeTruthy();
  expect(screen.getByRole("tab", { name: "答错了" })).toBeTruthy();
  await userEvent.click(within(tr).getByRole("link", { name: "能递交吗" }));
  expect(await screen.findByText("学校写错了")).toBeTruthy();  // 进入详情
});

const N = (id: string, step: number, used: boolean) => ({ id, kind: "业务对象", name: id, step, used });
const DETAIL = { ...ROW, cost: 0.03, question: "能递交吗", history: [{ question: "先问", answer: "先答" }],
  parts: [{ type: "text", para: 1, markdown: "答案。", refs: [] }], returns: {}, citations: [],
  graph: { nodes: [N("n1", 2, true), N("n2", 3, false)], edges: [] },
  steps: [{ step: 1, actor: "AI", tool: null, label: "决定下一步", ms: 10, cost: 0.01, elements: [] },
          { step: 2, actor: "系统", tool: "judge", label: "judge", ms: 5, elements: ["n1"], ret: "t1", args: {} },
          { step: 3, actor: "读取", tool: "look", label: "look", ms: 5, elements: ["n2"], ret: "t2", args: {} },
          { step: 4, actor: "AI", tool: null, label: "写回答", ms: 20, cost: 0.02, elements: [] }],
  llm_calls: [], feedback: [{ source: "asker", passed: false, note: "学校写错了", created_at: "2026-12-21T08:10:00Z" }],
  conversation: [{ question: "先问", status: "completed", run_id: "r0", created_at: "x" }, { question: "能递交吗", status: "completed", run_id: "r1", created_at: "y" }] };

test("a run detail shows unused nodes by default, costs per step, and replays up to a step", async () => {
  serve((m, p) => (p === "/api/runs/r1" ? [200, DETAIL] : [404, {}]));
  page("/observe/runs/r1");
  expect(await screen.findByTestId("gnode-n2")).toBeTruthy();  // 观测台默认显示没用上的节点
  expect(screen.getByTestId("gstep-4").textContent).toContain("¥0.0200");
  expect(screen.getByText("学校写错了")).toBeTruthy();
  expect(screen.getByText("先答")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "从第 1 步看" }));
  await userEvent.click(screen.getByRole("button", { name: "下一步" }));
  expect(screen.getByTestId("replay").textContent).toContain("第 2 / 4 步");
  expect(within(screen.getByTestId("replay")).getByText("judge")).toBeTruthy();  // 工具写它的名称
  expect(screen.queryByTestId("gnode-n2")).toBeNull();
  expect(screen.queryByTestId("gstep-3")).toBeNull();
});

test("the console names a tool by its own name, not by a description", async () => {
  serve((m, p) => (p === "/api/runs/r1" ? [200, { ...DETAIL, steps: [{ step: 1, actor: "读取", tool: "read_definition", label: "read_definition", ms: 10, elements: ["n1"], ret: "t1", args: { 编号: "n1" } }] }] : [404, {}]));
  page("/observe/runs/r1");
  await userEvent.click(await screen.findByRole("button", { name: "从第 1 步看" }));
  expect(screen.getByTestId("replay").textContent).toContain("工具调用read_definition10 毫秒");
  expect(screen.getByTestId("gstep-1").textContent).toContain("⌕read_definition");
});

test("the console shows the thinking of a step as it was written, in the list and in the replay", async () => {
  serve((m, p) => (p === "/api/runs/r1" ? [200, { ...DETAIL, steps: [{ step: 1, actor: "AI", tool: null, label: "决定下一步", ms: 10, elements: [], thinking: "先调 read_definition" }] }] : [404, {}]));
  page("/observe/runs/r1");
  await userEvent.click(await screen.findByRole("button", { name: "展开第 1 步" }));
  expect(screen.getByTestId("gstep-1").textContent).toContain("先调 read_definition");
  await userEvent.click(screen.getByRole("button", { name: "从第 1 步看" }));
  expect(screen.getByTestId("replay").textContent).toContain("思考先调 read_definition");
});

test("the original text and who asked are shown only after giving a reason", async () => {
  serve((m, p) => (p === "/api/runs/r1" ? [200, DETAIL] : p.endsWith("/reveal-advisor") ? [200, { actor: "c1", feedback_by: ["c1"], original: { ...DETAIL, question: "甲某能递交吗" } }] : [404, {}]));
  page("/observe/runs/r1");
  await userEvent.click(await screen.findByRole("button", { name: "查看原文和身份" }));
  const ok = screen.getByRole("button", { name: /确\s*定/ });
  expect(ok.hasAttribute("disabled")).toBe(true);
  await userEvent.type(screen.getByLabelText("查看原因"), "联系核实");
  await userEvent.click(ok);
  expect(await screen.findByText(/提问人：c1/)).toBeTruthy();
  expect(screen.getByRole("heading", { name: /甲某能递交吗/ })).toBeTruthy();  // 换成当时的原文
  expect(calls.find((c) => c.path.endsWith("/reveal-advisor"))!.body).toEqual({ reason: "联系核实" });
});

const MSG = { id: "m1", question: "能递交吗", status: "completed", focus: null, run_id: "r1", marked_wrong: false,
  parts: [{ type: "text", para: 1, markdown: "答案。", refs: [] }] };
function askApi(marked = false): Handler {
  return (m, p) => {
    if (p === "/api/conversations" && m === "GET") return [200, { conversations: [] }];
    if (p === "/api/conversations/c1/messages" && m === "GET") return [200, { focus: null, messages: [{ ...MSG, marked_wrong: marked }] }];
    if (p === "/api/runs/r1/feedback" && m === "POST") return [200, { id: "f1" }];
    return [404, {}];
  };
}

test("the asker marks an answer wrong with a note, once", async () => {
  serve(askApi());
  page("/ask/c1");
  await userEvent.click(await screen.findByRole("button", { name: "答错了" }));
  await userEvent.type(screen.getByLabelText("说明（可不填）"), "学校写错了");
  await userEvent.click(screen.getByRole("button", { name: /提\s*交/ }));
  expect(await screen.findByText("已反馈")).toBeTruthy();
  const post = calls.find((c) => c.method === "POST")!;
  expect(post.body).toEqual({ note: "学校写错了" });
});

test("an answer marked before still shows as marked", async () => {
  serve(askApi(true));
  page("/ask/c1");
  expect(await screen.findByText("已反馈")).toBeTruthy();
});

test("the model owner sees the observatory only, the consultant sees the work pages only", async () => {
  const shell = (me: typeof OP) => render(<LabelsProvider value={labels}>
    <MemoryRouter initialEntries={["/x"]}><Shell me={me} logout={() => {}} /></MemoryRouter></LabelsProvider>);
  serve(() => [200, { items: [], missing_sources: [] }]);
  serve((_, p) => [200, p.startsWith("/api/applications?") ? { applications: [1, 2].map((n) => ({ id: `a${n}`, student_id: "s1", student_name: "林晓", title: `申请${n}`,
    link: `/applications/a${n}`, status: "preparing", ready_to_submit: "否", target_round: null, round_window: "未知", next: { text: "上传第 1 稿", object: "obj.apply.application", id: "a1", part: "ps" } })) } : { items: [], missing_sources: [] }]);
  const a = shell(CONS);
  expect((await screen.findByRole("link", { name: "林晓" })).getAttribute("href")).toBe("/students/s1"); // 侧边栏“进行中的学生”，一人一行
  expect(a.container.textContent).not.toContain("运营");
  expect(a.container.textContent).toContain("学生");
  a.unmount();
  // 运营账号没有“工作”组，没有对应页面的地址回到观测台（Q-256）
  calls.length = 0;
  const b = shell(OP);
  expect(await screen.findByRole("link", { name: "观测台" })).toBeTruthy();
  for (const name of ["工作台", "学生", "项目知识库", "问 AI"]) expect(screen.queryByRole("link", { name })).toBeNull();
  expect(calls.every((c) => ["/api/runs", "/api/notices", "/api/attributions"].some((p) => c.path.startsWith(p)))).toBe(true);
});

test("the sidebar counts the pending rows of the workbench, one per object and category", async () => {
  const item = (record: string, link: string) => ({ source: "s", category: "requirement_pending", kind: "k", record, item: "x", title: link, link, data: { reason: "r", where: "site" } });
  serve((_, p) => [200, p === "/api/workbench-items" ? { items: [item("1", "/programs/a"), item("2", "/programs/a"), item("3", "/programs/b")], missing_sources: [] } : null]);
  render(<LabelsProvider value={labels}><MemoryRouter initialEntries={["/programs/none"]}><Shell me={CONS} logout={() => {}} /></MemoryRouter></LabelsProvider>);
  expect((await screen.findByRole("link", { name: /工作台\s*2/ })).getAttribute("href")).toBe("/");
});

test("runs can be narrowed to a model version and to a business activity", async () => {
  serve(() => [200, { runs: [ROW], options: { model_versions: ["v2", "v1"], activities: ["act.t.close"] } }]);
  page("/observe");
  await screen.findByText("能递交吗");
  await userEvent.click(screen.getByRole("combobox", { name: "模型版本" }));
  await userEvent.click(await screen.findByTitle("v2"));
  await userEvent.click(screen.getByRole("combobox", { name: "业务活动" }));
  await userEvent.click(await screen.findByTitle("act.t.close"));
  await waitFor(() => expect(calls.some((c) => c.path === "/api/runs?view=ai&activity=act.t.close&model_version=v2")).toBe(true));
});

const SUMMARY = { runs: 863, ai_runs: 4, wrong: 1, overreach: 2, cost: 2.6858,
  calls: [{ task: "extract_requirement", model: "m1", calls: 150, tokens_in: 1000, tokens_out: 200, avg_ms: 21000, max_ms: 122000, cost: 2.6, errors: 3, retries: 5 }] };

test("the list opens on the AI runs, and its figures come from the server for every matching run", async () => {
  serve(() => [200, { runs: [ROW], summary: SUMMARY }]);
  const { container } = page("/observe");
  await screen.findByText("能递交吗");
  expect(calls.find((c) => c.path.startsWith("/api/runs"))!.path).toBe("/api/runs?view=ai");
  const kpis = container.querySelector(".kpis")!.textContent!;
  expect(kpis).toContain("863");
  expect(kpis).toContain("¥2.6858");
  expect(kpis).toContain("平均每次 AI 运行 ¥0.6714");
  const row = screen.getByText("提取项目要求").closest("tr")!;
  for (const text of ["150", "¥2.6000", "21.0 秒", "122.0 秒"]) expect(within(row).getByText(text)).toBeTruthy();
  await userEvent.click(screen.getByRole("tab", { name: "业务操作" }));
  await waitFor(() => expect(calls.at(-1)!.path).toBe("/api/runs?view=other"));
});

const CALL = { task: "ask_ai", model: "m1", tokens_in: 40, tokens_out: 9, duration_ms: 1427, cost: 0.0034, attempt: 1, fault: null, outcome: "ok", error: null, at: "2026-12-21T08:00:01Z" };

test("a run detail shows what each tool returned and which model calls failed or were retried", async () => {
  const d = { ...DETAIL, returns: { t1: { 数据: { 结果: "不能执行" } } }, llm_calls: [CALL, { ...CALL, attempt: 2, outcome: "error", fault: "服务端错误", error: "HTTP 503" }] };
  serve(() => [200, d]);
  page("/observe/runs/r1");
  const step = await screen.findByTestId("gstep-2");
  expect(step.textContent).not.toContain("不能执行");
  await userEvent.click(within(step).getByText("judge", { exact: false, selector: "span" }));  // 点这一行就展开，再点收起
  expect(step.textContent).toContain("不能执行");
  const toggle = within(step).getByRole("button", { name: "收起第 2 步" });
  await userEvent.click(toggle);
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  expect(step.querySelector(".fold")!.hasAttribute("inert")).toBe(true);  // 收起后内容仍在，读屏和 Tab 键跳过
  await userEvent.click(screen.getByText("模型调用（2）"));
  const list = await screen.findByTestId("llm-calls");
  expect(list.querySelector("table")).toBeNull();  // 右栏窄，一次调用一条，不用多列的表
  expect(list.textContent).toContain("HTTP 503");
  expect(list.textContent).toContain("服务端错误第 2 次发送");
  expect(screen.getByText("顾问 · 页面")).toBeTruthy();
});

test("a business activity run shows its input and result item by item, under names instead of codes", async () => {
  const act = { ...DETAIL, kind: "activity", activity_id: "act.t.close", question: undefined, parts: undefined, graph: undefined, history: undefined, conversation: [], steps: [],
    actor: "system", via: "schedule", status: undefined, outcome: "rejected", feedback: [], refused: "constraint", rule_id: "rule.t.one",
    request: { target: ["甲单", "0d6726bc-9fbe-4a71"], inputs: { 学校: "某校", 名单: ["a", "b"] } } };
  serve(() => [200, act]);
  render(<LabelsProvider value={{ elements: { "act.t.close": { name: "关闭" }, "rule.t.one": { name: "只关一次" } }, members: {} }}>
    <MemoryRouter initialEntries={["/observe/runs/r1"]}><Routes><Route path="/observe/runs/:id" element={<RunDetail />} /></Routes></MemoryRouter></LabelsProvider>);
  expect(await screen.findByRole("heading", { name: "关闭" })).toBeTruthy();
  const body = document.body.textContent!;
  for (const text of ["甲单 · 0d6726bc", "某校", "a、b", "违反规则", "只关一次", "系统 · 后台任务"]) expect(body).toContain(text);
  for (const text of ["推理与时间轴", "越界"]) expect(body).not.toContain(text);
});

test("a file parse run is named after the file and lists the ways it was tried", async () => {
  serve((_, p) => [200, p.startsWith("/api/runs/") ? { ...DETAIL, kind: "file_parse", question: undefined, parts: undefined, graph: undefined, history: undefined, conversation: [], steps: [], feedback: [],
    actor: null, via: null, status: undefined, file_name: "成绩单.pdf", step: "ocr", tried: [{ step: "text_layer", ok: false, chars: 3 }, { step: "ocr", ok: true }], request: { file: "f1" } }
    : { runs: [{ ...ROW, id: "r9", kind: "file_parse", question: null, file_name: "成绩单.pdf" }], summary: SUMMARY }]);
  const first = page("/observe");
  expect(await screen.findByRole("link", { name: "成绩单.pdf" })).toBeTruthy();
  first.unmount();
  page("/observe/runs/r9");
  expect(await screen.findByRole("heading", { name: "成绩单.pdf" })).toBeTruthy();
  expect(document.body.textContent).toContain("读取文字层：没有读到可用的文字");
  expect(document.body.textContent).toContain("文字识别：成功");
});

test("an expired run shows its figures and says the content is gone", async () => {
  const { question: _q, parts: _p, history: _h, returns: _r, ...left } = DETAIL;
  serve(() => [200, { ...left, expired_at: "2027-06-20T08:00:00Z", conversation: [{ question: null, status: "completed", run_id: "r0", created_at: "" }] }]);
  page("/observe/runs/r1");
  expect(await screen.findByText(/到期删除，只保留指标/)).toBeTruthy();
  expect(screen.getByText("¥0.0300")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "查看原文和身份" })).toBeNull();
});

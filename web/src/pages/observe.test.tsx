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
  serve((m, p) => (p === "/api/runs/r1" ? [200, DETAIL] : [200, { runs: p.includes("view=overreach") ? [ROW] : [] }]));
  page("/observe");
  await userEvent.click(await screen.findByRole("tab", { name: "越界" }));
  const row = await screen.findByText("能递交吗");
  expect(calls.some((c) => c.path.includes("view=overreach"))).toBe(true);
  const tr = row.closest("tr")!;
  expect(within(tr).getByText("¥0.2500")).toBeTruthy();
  expect(within(tr).getByText("偏高")).toBeTruthy();
  expect(within(tr).getByText("已删除会话")).toBeTruthy();
  expect(screen.getByRole("tab", { name: "答错了（归因在线下）" })).toBeTruthy();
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
  llm_calls: [], feedback: [{ verdict: "wrong", note: "学校写错了", created_at: "2026-12-21T08:10:00Z" }],
  conversation: [{ question: "先问", status: "completed", run_id: "r0", created_at: "x" }, { question: "能递交吗", status: "completed", run_id: "r1", created_at: "y" }] };

test("a run detail shows unused nodes by default, costs per step, and replays up to a step", async () => {
  serve((m, p) => (p === "/api/runs/r1" ? [200, DETAIL] : [404, {}]));
  page("/observe/runs/r1");
  expect(await screen.findByTestId("gnode-n2")).toBeTruthy();  // 观测台默认显示没用上的节点
  expect(screen.getByTestId("gstep-4").textContent).toContain("¥0.0200");
  expect(screen.getByText("学校写错了")).toBeTruthy();
  expect(screen.getByText("先答")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "回放到第 2 步" }));
  expect(screen.queryByTestId("gnode-n2")).toBeNull();
  expect(screen.queryByTestId("gstep-3")).toBeNull();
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
  expect(post.headers.get("idempotency-key")).toBeTruthy();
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
  serve((_, p) => [200, p === "/api/active-applications" ? { applications: [1, 2].map((n) => ({ id: `a${n}`, student_id: "s1", student_name: "林晓", title: `申请${n}`,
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
  expect(b.container.textContent).toContain("归因在线下");
  expect(calls.every((c) => c.path.startsWith("/api/runs"))).toBe(true);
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
  await waitFor(() => expect(calls.at(-1)!.path).toBe("/api/runs?activity=act.t.close&model_version=v2"));
});

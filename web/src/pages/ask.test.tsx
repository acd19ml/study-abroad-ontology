// 问 AI 页面（工单 09 第 4 段）：假的接口和事件流，看页面怎样显示卡片、比较表、点选、文字引用，以及发问、停止。
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { LabelsProvider, type Labels } from "../model/labels";
import { Ask } from "./Ask";

const labels: Labels = { elements: { "act.t.close": { name: "关闭甲" }, "obj.t.order": { name: "甲单" } }, members: { "obj.apply.program_requirement/season": { name: "申请季" } } };

type Reply = [number, unknown] | Response;
type Handler = (method: string, path: string, body: any) => Reply;
let calls: { method: string; path: string; body: any }[] = [];
function serve(handler: Handler) {
  calls = [];
  vi.stubGlobal("fetch", async (input: Request) => {
    const url = new URL(input.url);
    const text = input.method === "GET" ? "" : await input.text();
    const body = text && text.startsWith("{") ? JSON.parse(text) : undefined;
    calls.push({ method: input.method, path: url.pathname + url.search, body });
    const r = handler(input.method, url.pathname + url.search, body);
    if (r instanceof Response) return r;
    return new Response(JSON.stringify(r[1]), { status: r[0], headers: { "content-type": "application/json" } });
  });
}
const sse = (events: [string, unknown][]) => events.map(([k, d]) => `event: ${k}\ndata: ${JSON.stringify(d)}\n\n`).join("");
const page = (path: string) => render(
  <StrictMode><LabelsProvider value={labels}>
    <MemoryRouter initialEntries={[path]}>
      <Routes><Route path="/ask" element={<Ask />} /><Route path="/ask/:cid" element={<Ask />} /></Routes>
    </MemoryRouter>
  </LabelsProvider></StrictMode>,
);

const CARD = { type: "card", card: "c1", category: "判定", metric: "act.t.close", object: { 类型: "obj.t.order", id: "o1" },
  value: "拒绝", basis: { 前置条件: { 结果: "不满足" } }, return: "t1" };
const TEXT = { type: "text", para: 1, markdown: "结论是[[1]]，另见[[2]]。[[3]]不能关。", refs: [
  { n: 3, ref: "f1", ok: true, source: "focus", value: { 类型: "obj.t.order", id: "o1", 名称: "一号" } },
  { n: 1, ref: "t1.判定", ok: true, source: "tool", value: "拒绝" }, { n: 2, ref: "t1.编的", ok: false, source: "tool", value: null }] };
const CONVS = { conversations: [{ id: "c1", title: "甲单能关吗", updated_at: "2026-12-21T00:00:00Z" }] };

function saved(messages: unknown[], focus: unknown = null): Handler {
  return (m, p) => {
    if (p === "/api/conversations" && m === "GET") return [200, CONVS];
    if (p === "/api/conversations/c1/messages" && m === "GET") return [200, { focus, messages }];
    return [404, {}];
  };
}

test("a saved answer shows its card and text with citations, unsupported ones marked", async () => {
  serve(saved([{ id: "m1", question: "甲单能关吗", status: "completed", parts: [CARD, TEXT], focus: null, run_id: "r1" }]));
  page("/ask/c1");
  const card = await screen.findByTestId("card-c1");
  expect(within(card).getByText("关闭甲")).toBeTruthy();
  expect(within(card).getByText("拒绝")).toBeTruthy();
  expect(within(card).getByText(/甲单/)).toBeTruthy();
  expect(screen.getByText("甲单能关吗", { selector: ".ask-question" })).toBeTruthy();
  expect(screen.getByTestId("cite-1").textContent).toBe("拒绝");  // 引用处显示引用到的值（协议第 3 节）
  expect(screen.getByTestId("cite-2").textContent).toBe("无依据");
  expect(screen.getByTestId("cite-3").textContent).toBe("一号");
});

const CARD2 = { ...CARD, card: "c2", object: { 类型: "obj.t.order", id: "o2" }, value: "允许" };
const CARD3 = { ...CARD, card: "c3", object: { 类型: "obj.t.order", id: "o3" }, value: "允许" };
const TABLE = { type: "table", table: "tb1", category: "判定", metric: "act.t.close", rows: [{ card: "c1", object: CARD.object }, { card: "c2", object: CARD2.object }] };

function asking(events: [string, unknown][], after: unknown[] = []): Handler {
  let asked = false;
  return (m, p, body) => {
    if (p === "/api/conversations/c1/messages" && m === "POST") {
      asked = true;
      return new Response(sse(events), { headers: { "content-type": "text/event-stream" } });
    }
    if (p === "/api/conversations/c1/messages" && m === "GET") return [200, { focus: null, messages: asked ? after : [] }];
    if (p === "/api/conversations/c1/focus" && m === "PUT") return [200, { ok: true }];
    if (p === "/api/conversations" && m === "GET") return [200, CONVS];
    return [404, { body }];
  };
}

test("sending a question streams steps, cards, a comparison table with appended rows, then saves", async () => {
  const msg = { message: "m1" };
  serve(asking([
    ["step", { ...msg, step: 1, actor: "AI", node: "理解问题", status: "running" }],
    ["card", { ...CARD, ...msg }], ["card", { ...CARD2, ...msg }], ["table", { ...TABLE, ...msg }],
    ["card", { ...CARD3, ...msg }], ["table", { ...TABLE, rows: [{ card: "c3", object: CARD3.object }], ...msg }],
    ["text", { ...TEXT, ...msg }], ["end", { ...msg, run_id: "r1", status: "completed" }],
  ], [{ id: "m1", question: "三张能关吗", status: "completed", focus: null, run_id: "r1",
        parts: [CARD, CARD2, { ...TABLE, rows: [...TABLE.rows, { card: "c3", object: CARD3.object }] }, CARD3, TEXT] }]));
  page("/ask/c1");
  await userEvent.type(await screen.findByLabelText("问题"), "三张能关吗");
  await userEvent.click(screen.getByRole("button", { name: /发\s*送/ }));
  const table = await screen.findByTestId("table-tb1");
  expect(within(table).getAllByRole("row")).toHaveLength(4);  // 表头 + 三行
  expect(calls.find((c) => c.method === "POST")!.body).toMatchObject({ question: "三张能关吗", focus: null });
  expect(calls.find((c) => c.method === "POST")!.body.idempotency_key).toBeTruthy();
  expect(screen.getByTestId("cite-1")).toBeTruthy();
});

test("choosing an offered instance makes it the focus of the next question", async () => {
  serve(saved([{ id: "m1", question: "哪张", status: "completed", focus: null, run_id: "r1", parts: [
    { type: "choices", object_type: "obj.t.order", note: "选一张", instances: [{ 类型: "obj.t.order", id: "o1" }, { 类型: "obj.t.order", id: "o2" }] }] }]));
  const base = saved([]);
  page("/ask/c1");
  const choices = await screen.findByTestId("choices");
  serve((m, p, b) => (p.endsWith("/focus") ? [200, { ok: true }] : base(m, p, b)));
  expect(within(choices).getAllByRole("radio").map((x) => (x as HTMLInputElement).checked)).toEqual([false, false]);
  await userEvent.click(within(choices).getByText(/o2/));
  expect((within(choices).getAllByRole("radio")[1] as HTMLInputElement).checked).toBe(true);  // 看得出选了哪个
  expect((screen.getByLabelText("问题") as HTMLTextAreaElement).value).toBe("哪张");  // 原问题放回输入框，由提问人发送
  expect(calls.some((c) => c.method === "POST")).toBe(false);  // 点选不自动发问
  expect(calls).toContainEqual({ method: "PUT", path: "/api/conversations/c1/focus", body: { focus: [{ 类型: "obj.t.order", id: "o2" }] } });
});

test("stopping posts stop for the message being generated", async () => {
  let push: (s: string) => void = () => {};
  const body = new ReadableStream<Uint8Array>({ start(c) { push = (s) => c.enqueue(new TextEncoder().encode(s)); } });
  serve((m, p) => {
    if (p === "/api/conversations/c1/messages" && m === "POST") return new Response(body, { headers: { "content-type": "text/event-stream" } });
    if (p.endsWith("/stop")) return [200, { ok: true }];
    return saved([])(m, p, undefined);
  });
  page("/ask/c1");
  await userEvent.type(await screen.findByLabelText("问题"), "说说");
  await userEvent.click(screen.getByRole("button", { name: /发\s*送/ }));
  push(sse([["step", { message: "m9", step: 1, actor: "AI", node: "理解问题", status: "running" }]]));
  await userEvent.click(await screen.findByRole("button", { name: /停\s*止/ }));
  expect(calls.map((c) => c.path)).toContain("/api/conversations/c1/messages/m9/stop");
});

test("without a configured model or while busy, the page says so and keeps the question", async () => {
  serve((m, p) => (p === "/api/conversations/c1/messages" && m === "POST" ? [503, { kind: "unavailable" }] : saved([])(m, p, undefined)));
  page("/ask/c1");
  await userEvent.type(await screen.findByLabelText("问题"), "能问吗");
  await userEvent.click(screen.getByRole("button", { name: /发\s*送/ }));
  expect(await screen.findByText("问 AI 还没配置大模型")).toBeTruthy();
  expect((screen.getByLabelText("问题") as HTMLTextAreaElement).value).toBe("能问吗");
});

test("coming from an object page starts a conversation focused on that object", async () => {
  serve((m, p, b) => (p === "/api/conversations" && m === "POST" ? [200, { id: "c1" }] : saved([], b?.focus)(m, p, b)));
  page("/ask?focus=obj.t.order:o1&name=一号");
  await screen.findByLabelText("问题");
  await vi.waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toEqual({ focus: [{ 类型: "obj.t.order", id: "o1", 名称: "一号" }] }));
  expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);  // 开发模式下效果会跑两次，也只建一个会话
});

// ---------- 推理侧栏（US-1803） ----------
const N1 = { id: "act.t.close", kind: "业务活动", name: "关闭甲", step: 2 };
const N2 = { id: "obj.t.order/status", kind: "状态", name: "甲单.状态甲", step: 2 };
const N3 = { id: "obj.t.other", kind: "业务对象", name: "乙物", step: 1 };
const EDGE = ["act.t.close", "条件引用", "pre_check", "被引用于前置条件", "obj.t.order/status"];

function live(): [Handler, (e: [string, unknown][]) => void, () => void] {
  let push: (s: string) => void = () => {};
  let close = () => {};
  const body = new ReadableStream<Uint8Array>({ start(c) { push = (s) => c.enqueue(new TextEncoder().encode(s)); close = () => c.close(); } });
  const h: Handler = (m, p) => {
    if (p === "/api/conversations/c1/messages" && m === "POST") return new Response(body, { headers: { "content-type": "text/event-stream" } });
    return saved([])(m, p, undefined);
  };
  return [h, (e) => push(sse(e)), () => close()];
}
async function sendQuestion(q = "能关吗") {
  await userEvent.type(await screen.findByLabelText("问题"), q);
  await userEvent.click(screen.getByRole("button", { name: /发\s*送/ }));
}
const msg = { message: "m1" };

test("the reasoning sidebar pops up when the first graph node arrives and shows it", async () => {
  const [h, push] = live();
  serve(h);
  page("/ask/c1");
  await sendQuestion();
  push([["step", { ...msg, step: 1, actor: "AI", node: "理解问题", status: "running" }]]);
  await screen.findByRole("button", { name: /停\s*止/ });
  expect(screen.queryByTestId("inspector")).toBeNull();  // 还没有图节点，不弹出
  push([["step", { ...msg, step: 2, actor: "系统", node: "judge", status: "running" }],
        ["step", { ...msg, step: 2, actor: "系统", node: "judge", status: "done", ret: "t1", nodes: [N1, N2], edges: [EDGE] }]]);
  const side = await screen.findByTestId("inspector");
  expect(within(side).getByTestId("gnode-act.t.close").textContent).toContain("关闭甲");
});

test("the graph grows in place: nodes already shown stay visible and are not rebuilt, also when the answer ends", async () => {
  const [h, push, end] = live();
  let done = false;
  serve((m, p, b) => (done && m === "GET" ? saved([SAVED_GRAPH]) : h)(m, p, b));
  page("/ask/c1");
  await sendQuestion();
  push([["step", { ...msg, step: 1, actor: "系统", node: "judge", status: "done", ret: "t1", nodes: [N1], edges: [] }]]);
  const node = () => screen.getByTestId("gnode-act.t.close").closest(".react-flow__node") as HTMLElement;
  await screen.findByTestId("gnode-act.t.close");
  const first = node();
  expect(first.style.visibility).toBe("visible");
  push([["step", { ...msg, step: 2, actor: "系统", node: "judge", status: "done", ret: "t2", nodes: [N2], edges: [EDGE] }]]);
  await screen.findByTestId("gnode-obj.t.order");
  expect(node()).toBe(first);
  expect(first.style.visibility).toBe("visible");
  done = true;
  push([["end", { ...msg, status: "completed", run_id: "r1" }]]);
  end();
  await waitFor(() => expect(screen.queryByRole("button", { name: /停\s*止/ })).toBeNull());
  expect(node()).toBe(first);
});

test("closing the sidebar while generating keeps it closed for that question", async () => {
  const [h, push] = live();
  serve(h);
  page("/ask/c1");
  await sendQuestion();
  push([["step", { ...msg, step: 1, actor: "系统", node: "judge", status: "done", ret: "t1", nodes: [N1], edges: [] }]]);
  await userEvent.click(within(await screen.findByTestId("inspector")).getByRole("button", { name: "关闭侧栏" }));
  push([["step", { ...msg, step: 2, actor: "读取", node: "lookup", status: "done", ret: "t2", nodes: [N3], edges: [] }]]);
  await new Promise((r) => setTimeout(r, 50));
  expect(screen.queryByTestId("inspector")).toBeNull();
});

const SAVED_GRAPH = { id: "m1", question: "能关吗", status: "completed", focus: null, run_id: "r1", parts: [CARD, TEXT],
  steps: [{ step: 1, actor: "读取", tool: "lookup", args: {}, ret: "t0", elements: ["obj.t.other"] },
          { step: 2, actor: "系统", tool: "judge", args: { 对象: "o1" }, ret: "t1", elements: ["act.t.close", "obj.t.order/status"] }],
  graph: { nodes: [{ ...N3, used: false }, { ...N1, used: true }, { ...N2, used: true }], edges: [EDGE] } };

test("a saved answer's graph hides unused elements until expanded, and steps and nodes highlight each other", async () => {
  serve(saved([SAVED_GRAPH]));
  page("/ask/c1");
  await userEvent.click(await screen.findByRole("button", { name: /^查了/ }));
  const side = await screen.findByTestId("inspector");
  expect(within(side).queryByTestId("gnode-obj.t.other")).toBeNull();
  await userEvent.click(within(side).getByText("另读了 1 个未用到的元素"));
  expect(within(side).getByTestId("gnode-obj.t.other")).toBeTruthy();
  await userEvent.click(within(side).getByTestId("gstep-2"));
  expect(within(side).getByTestId("gnode-act.t.close").dataset.hl).toBe("true");
  expect(within(side).getByTestId("gnode-obj.t.other").dataset.hl).toBe("false");
  // 状态收在所属对象里；选中一个元素，下面列出它的属性和关系
  expect(within(side).getByTestId("gnode-obj.t.order").textContent).toContain("读了 1 个属性");
  fireEvent.click(within(side).getByTestId("gnode-obj.t.order"));
  const detail = within(side).getByTestId("gdetail");
  expect(within(detail).getByText("状态甲")).toBeTruthy();
  expect(detail.textContent).toContain("条件引用");
  expect(detail.textContent).toContain("关闭甲");
  fireEvent.click(within(side).getByTestId("gnode-obj.t.other"));  // 图在 d3-zoom 中，jsdom 下只发 click，不发 mousedown
  expect(within(side).getByTestId("gstep-1").dataset.hl).toBe("true");
});

test("clicking a citation opens the basis tab on that reference", async () => {
  serve(saved([SAVED_GRAPH]));
  page("/ask/c1");
  await userEvent.click(await screen.findByTestId("cite-1"));
  const side = await screen.findByTestId("inspector");
  const basis = within(side).getByTestId("basis-1-1");
  expect(basis.dataset.active).toBe("true");
  expect(basis.textContent).toContain("judge");  // 来源：第几步、哪个工具
});

const LONG = "这一段说明很长，讲的是什么时候可以关闭、谁来关闭、关闭以后还能不能再打开，不应该整段插进句子里。";
test("the process is one line above the answer, in plain words; tool names never show", async () => {
  serve(saved([{ ...SAVED_GRAPH, steps: [
    { step: 1, actor: "AI", tool: null, label: "决定下一步", ret: null, elements: [], ms: 1500 },
    { step: 2, actor: "读取", tool: "search", args: { 关键词: "关闭" }, ret: "t0", elements: [], ms: 4 },
    { step: 3, actor: "读取", tool: "get", args: { id: "act.t.close" }, ret: "t1", elements: ["act.t.close"], ms: 2 },
    { step: 4, actor: "AI", tool: null, label: "写回答", ret: null, elements: [], ms: 2600 }] }]));
  page("/ask/c1");
  const line = await screen.findByRole("button", { name: /^查了/ });
  expect(line.textContent).toContain("查了 2 项");
  expect(line.textContent).toContain("4 秒");
  expect(screen.queryByText(/决定下一步/)).toBeNull();
  await userEvent.click(line);
  const side = await screen.findByTestId("inspector");
  expect(within(side).getByTestId("gstep-2").textContent).toContain("查找“关闭”");
  expect(within(side).getByTestId("gstep-3").textContent).toContain("读取“关闭甲”");
  expect(side.textContent).not.toMatch(/search|\{"|act\.t/);
});

test("a step says which definition was read", async () => {
  serve(saved([{ ...SAVED_GRAPH, steps: [
    { step: 1, actor: "读取", tool: "read_definition", args: { 编号: "act.t.close" }, ret: "t0", elements: ["act.t.close"], ms: 2 },
    { step: 2, actor: "读取", tool: "explore_relations", args: { 编号: "act.t.close", 方向: "全部" }, ret: "t1", elements: ["act.t.close"], ms: 2 }] }]));
  page("/ask/c1");
  await userEvent.click(await screen.findByRole("button", { name: /^查了/ }));
  const side = await screen.findByTestId("inspector");
  expect(within(side).getByTestId("gstep-1").textContent).toContain("读取“关闭甲”");
  expect(within(side).getByTestId("gstep-2").textContent).toContain("查看“关闭甲”的关联");
});

test("a long or structured citation is a short label named after its source; the full content opens on the side", async () => {
  serve(saved([{ ...SAVED_GRAPH, parts: [{ type: "text", para: 1, markdown: "按规定办理[[1]]。现状[[2]]。可以“关闭甲”[[3]]。", refs: [
    { n: 1, ref: "t1.effect", ok: true, source: "tool", value: LONG },
    { n: 2, ref: "t2.事实", ok: true, source: "tool", value: { 可关闭: "是", 超重: "否" } },
    { n: 3, ref: "t1.name", ok: true, source: "tool", value: "关闭甲" }] }],
    steps: [{ step: 1, actor: "读取", tool: "get", args: { id: "act.t.close" }, ret: "t1", elements: ["act.t.close"] },
            { step: 2, actor: "读取", tool: "get_instance", args: { 对象: "甲单", id: "o1" }, ret: "t2", elements: [] }] }]));
  page("/ask/c1");
  expect((await screen.findByTestId("cite-1")).textContent).toBe("关闭甲");
  expect(screen.getByTestId("cite-2").textContent).toBe("事实");
  expect(screen.getByTestId("cite-3").closest("p")!.textContent).toMatch(/可以“关闭甲”。$/);  // 文字已写出引用的值，不重复一遍
  await userEvent.click(screen.getByTestId("cite-1"));
  expect((await screen.findByTestId("basis-1-1")).textContent).toContain(LONG);
  expect(screen.getByTestId("basis-1-2").textContent).toContain("可关闭");
  expect(screen.getByTestId("basis-1-2").textContent).not.toContain("{");
});

test("object names are not said twice, and a long name in brackets becomes a label; steps say which object was read", async () => {
  const S1 = { 类型: "学生甲", id: "s1", 名称: "小林（样本） · 2026-12-21" };
  const A1 = { 类型: "甲单", id: "a1", 名称: "小林（样本） · 2026-12-21 · 某某大学 · 某个名字很长的专业 · 2027-09" };
  serve(saved([{ ...SAVED_GRAPH, parts: [{ type: "text", para: 1, markdown: "小林（样本）[[1]]有一张单。\n\n第一张（[[2]]）还开着。\n\n[[3]]没有关。", refs: [
    { n: 1, ref: "f1", ok: true, source: "focus", value: S1 }, { n: 2, ref: "t1.对象", ok: true, source: "tool", value: A1 },
    { n: 3, ref: "t1.对象", ok: true, source: "tool", value: A1 }] }],
    steps: [{ step: 1, actor: "读取", tool: "get_instance", args: { 对象: "甲单", id: "a1" }, ret: "t1", elements: [] }] }]));
  page("/ask/c1");
  expect((await screen.findByTestId("cite-1")).closest("p")!.textContent).toBe("小林（样本） · 2026-12-21有一张单。");
  expect(screen.getByTestId("cite-2").closest("p")!.textContent).toBe("第一张甲单还开着。");
  expect(screen.getByTestId("cite-3").textContent).toBe(A1.名称);  // 句子靠它才读得通的，写全名
  await userEvent.click(screen.getByRole("button", { name: /^查了/ }));
  expect((await screen.findByTestId("gstep-1")).textContent).toContain("某个名字很长的专业");
});

test("a yes or no says what it is about, unless the text already does", async () => {
  const yes = (n: number, name: string, value = "是") => ({ n, ref: `t1.${name}`, ok: true, source: "tool", value });
  serve(saved([{ ...SAVED_GRAPH, parts: [{ type: "text", para: 1,
    markdown: "[[1]]，[[2]]，都办了。\n\n第 1 稿[[3]]。\n\n已经上线：[[4]]，齐了（[[5]]），材料齐了[[6]]。",
    refs: [yes(1, "材料齐了"), yes(2, "已发出", "否"), yes(3, "是否超长"), yes(4, "已上线"), yes(5, "齐了"), yes(6, "材料齐了", "否")] }] }]));
  page("/ask/c1");
  const line = async (n: number) => (await screen.findByTestId(`cite-${n}`)).closest("p")!.textContent;
  expect(await line(1)).toBe("材料齐了：是，已发出：否，都办了。");
  expect(await line(3)).toBe("第 1 稿是否超长：是。");
  expect(await line(4)).toBe("已经上线：是，齐了（是），材料齐了：否。");
});

// ---------- 工单 18：来源标识、告知、打开页面、缺信息、比较表 ----------

const many = (parts: unknown[]) => saved([{ id: "m1", question: "甲单能关吗", status: "completed", parts, focus: null, run_id: "r1" }]);

test("what the system judged and what the AI wrote are told apart, once per stretch of text", async () => {
  serve(many([CARD, TEXT, { ...TEXT, para: 2 }]));
  page("/ask/c1");
  expect(within(await screen.findByTestId("card-c1")).getByText("系统判定")).toBeTruthy();
  expect(screen.getAllByText("AI 归纳")).toHaveLength(1);
});

test("the page says conversations are used to improve the AI, and deleting says the run records stay", async () => {
  serve(many([]));
  page("/ask/c1");
  expect(await screen.findByText(/对话会用于改进 AI/)).toBeTruthy();
  await userEvent.click(await screen.findByRole("button", { name: /^删除 甲单能关吗/ }));
  expect(await screen.findByText(/运行记录会保留/)).toBeTruthy();
});

test("objects in cards, tables and choices open in their page, in a new tab; supposed ones do not", async () => {
  const supposed = { ...CARD, card: "c9", object: { 类型: "obj.t.order", 假设: true } };
  serve(many([CARD, supposed, { type: "choices", object_type: "obj.t.order", instances: [{ 类型: "甲单", id: "o2" }] }]));
  page("/ask/c1");
  const link = within(await screen.findByTestId("card-c1")).getByRole("link", { name: "在页面中打开" });
  expect(link.getAttribute("href")).toBe("/open?type=obj.t.order&id=o1");
  expect(link.getAttribute("target")).toBe("_blank");
  expect(within(screen.getByTestId("card-c9")).queryByRole("link")).toBeNull();
  expect(within(screen.getByTestId("choices")).getByRole("link", { name: "在页面中打开" }).getAttribute("href")).toContain("id=o2");
});

test("a page named in an answer can be opened, unless an object has to be chosen first", async () => {
  const ref = (n: number, value: unknown) => ({ n, ref: `t1.操作页面.${n}`, ok: true, source: "tool", value });
  serve(many([{ type: "text", para: 1, markdown: "在 [[1]] 或 [[2]] 操作。", refs: [ref(1, { 名称: "甲单列表", 地址: "/orders" }), ref(2, { 名称: "甲单详情", 地址: "/orders/:id" })] }]));
  page("/ask/c1");
  await userEvent.hover(await screen.findByText("甲单详情"));
  await waitFor(() => expect(screen.getAllByText("甲单详情")).toHaveLength(2));  // 指上去显示的内容已出现
  expect(screen.queryByRole("link", { name: "在页面中打开" })).toBeNull();
  await userEvent.hover(screen.getByText("甲单列表"));
  expect((await screen.findByRole("link", { name: "在页面中打开" })).getAttribute("href")).toBe("/orders");
});

test("a card that lacks information says what is missing and links to where to add it", async () => {
  serve(many([{ ...CARD, value: "需要补充信息", basis: { 需要补充: ["甲单.重量", "参数.日期"] } }]));
  page("/ask/c1");
  const card = within(await screen.findByTestId("card-c1"));
  expect(card.getByText(/缺：甲单\.重量、日期/)).toBeTruthy();
  expect(card.getByRole("link", { name: "去补录" }).getAttribute("href")).toBe("/open?type=obj.t.order&id=o1");
});

test("a comparison table filters by result and each cell opens its basis", async () => {
  serve(many([CARD, CARD2, TABLE]));
  page("/ask/c1");
  const table = within(await screen.findByTestId("table-tb1"));
  await userEvent.click(table.getByRole("button", { name: "拒绝" }));
  expect(await screen.findByText("不满足", { exact: false, selector: ".ask-pop *" })).toBeTruthy();
  await userEvent.click(table.getByRole("button", { name: /filter|筛选/ }));
  await userEvent.click(await screen.findByRole("menuitem", { name: "允许" }));
  await userEvent.click(screen.getByRole("button", { name: /OK|确\s*定/ }));
  await waitFor(() => expect(table.getAllByRole("row")).toHaveLength(2));  // 表头 + 一行
});

test("a component in an answer is the one the pages use, with the data of that time and a link to the current page", async () => {
  const at = "2026-12-20T02:00:00Z";
  const a = { id: "a1", title: "学生甲 · 项目甲", link: "/applications/a1", program_id: "p1", season: "2027", selected_stream: null, status: "preparing", ready_to_submit: "否",
    target_round: { id: "r1", round_name: "第 1 批", opens_on: null, closes_on: "2027-01-15", rolling: null }, round_window: "开放中", days_left: 26, next_round: null,
    draft: null, next: { text: "上传第 1 稿", object: "obj.apply.application", id: "a1", part: "ps" } };
  const programs = [{ id: "p1", program_name: "项目甲", college: "学院甲", school_name: "学校甲", region: "地区甲", season: "2027", next_deadline: null, all_closed: true, pending: 0 }];
  serve(saved([{ id: "m1", question: "甲单能关吗", status: "completed", focus: null, run_id: "r1", parts: [
    { type: "component", component: "application", name: "申请", data: a, at },
    { type: "component", component: "programs", name: "项目列表", data: { programs, total: 60, filters: { school: "甲", closed: true } }, at },
    { type: "component", component: "later", name: "以后的组件", data: {}, at }] }]));
  page("/ask/c1");
  const card = await screen.findByTestId("component-application");
  expect(card.textContent).toMatch(/申请季.*第 1 批.*开放中.*还剩 26 天.*上传第 1 稿/);
  expect(within(card).getByRole("link", { name: "查看最新" }).getAttribute("href")).toBe("/applications/a1");
  const list = screen.getByTestId("component-programs");
  expect(list.textContent).toMatch(/项目甲.*已全部截止.*共 60 个，这里列出前 1 个/);
  expect(decodeURIComponent(within(list).getByRole("link", { name: "查看最新" }).getAttribute("href")!)).toBe("/programs?region=地区甲&school=学校甲&closed=true");
  expect(screen.getByTestId("component-later").textContent).toContain("不能显示");
});

// ---------- 排队、重试、断线、失败（ask-ai-run.md 第 4 节） ----------

const numbered = (events: [string, unknown][], from = 1) => events.map(([k, d], i) => `id: ${from + i}\nevent: ${k}\ndata: ${JSON.stringify(d)}\n\n`).join("");
const flow = (text: string) => new Response(text, { headers: { "content-type": "text/event-stream" } });
const say = (markdown: string) => ({ type: "text", para: 1, markdown, refs: [], message: "m1" });
function open() {
  let push: (s: string) => void = () => {}, close = () => {};
  const body = new ReadableStream<Uint8Array>({ start(c) { push = (s) => c.enqueue(new TextEncoder().encode(s)); close = () => c.close(); } });
  return { r: new Response(body, { headers: { "content-type": "text/event-stream" } }), push: (s: string) => push(s), close: () => close() };
}
const askIt = async () => {
  await userEvent.type(await screen.findByLabelText("问题"), "问");
  await userEvent.click(screen.getByRole("button", { name: /发\s*送/ }));
};

test("queueing and retrying are told in one line, and half an answer stays until the new text arrives", async () => {
  const s = open(), step = { message: "m1", step: 1, actor: "AI", node: "思考", status: "running" };
  serve((m, p) => (p.endsWith("/c1/messages") && m === "POST" ? s.r : saved([])(m, p, undefined)));
  page("/ask/c1");
  await askIt();
  s.push(numbered([["step", step], ["queued", { message: "m1", step: 1, at: new Date().toISOString() }]]));
  expect(await screen.findByText("正在排队")).toBeTruthy();
  s.push(numbered([["text", say("说了一半")], ["retry", { message: "m1", step: 1, source: "大模型服务", kind: "输出中断", attempt: 1, wait: 1 }]], 3));
  expect(await screen.findByText("正在重试（第 1 次）")).toBeTruthy();
  expect(screen.getByText("第 1 步 · 回答写到一半中断")).toBeTruthy();
  expect(screen.queryByText("正在排队")).toBeNull();
  expect(screen.getByText("说了一半")).toBeTruthy();
  s.push(numbered([["reset", { message: "m1", parts: 0 }], ["text", say("完整的回答")]], 5));
  expect(await screen.findByText("完整的回答")).toBeTruthy();
  expect(screen.queryByText("说了一半")).toBeNull();
  expect(screen.queryByText(/正在重试/)).toBeNull();
});

test("after losing the connection the page picks up from the last event it received", async () => {
  const done = [{ id: "m1", question: "问", status: "completed", parts: [say("前半"), say("后半")], focus: null, run_id: "r1", steps: [{ step: 1, actor: "AI", tool: null, label: "写回答", elements: [], ms: 5, sends: [{}, {}] }] }];
  let ended = false;
  serve((m, p) => {
    if (p.endsWith("/c1/messages") && m === "POST") return flow(numbered([["step", { message: "m1", step: 1, actor: "AI", node: "思考", status: "running" }], ["text", say("前半")]]));
    if (p.includes("/events")) { ended = true; return flow(numbered([["text", say("后半")], ["end", { message: "m1", status: "completed", run_id: "r1" }]], 3)); }
    return saved(ended ? done : [])(m, p, undefined);
  });
  page("/ask/c1");
  await askIt();
  await userEvent.click(await screen.findByRole("button", { name: "立即重连" }));
  expect(await screen.findByText("后半")).toBeTruthy();
  expect(screen.getByText("前半")).toBeTruthy();
  expect(calls.map((c) => c.path)).toContain("/api/conversations/c1/messages/m1/events?after=2");
  expect(await screen.findByText(/直接回答.*重试 1 次/)).toBeTruthy();
});

const FAILED = { id: "m1", question: "问", status: "failed", parts: [say("先查。")], focus: null, run_id: "r1", failed_step: "思考：限流",
  failure: { step: "思考", at: 3, source: "大模型服务", kind: "限流", tried: 2, actions: ["resume", "rerun"] } };

test("a failed answer says why in one line and can be continued without asking again", async () => {
  let done = false;
  serve((m, p) => {
    if (p.endsWith("/m1/resume")) { done = true; return flow(numbered([["resume", { message: "m1", parts: [say("先查。")], steps: 2 }], ["reset", { message: "m1", parts: 1 }], ["text", { ...say("接着说"), para: 2 }], ["end", { message: "m1", status: "completed", run_id: "r1" }]])); }
    return saved([done ? { ...FAILED, status: "completed", failure: null, parts: [say("先查。"), say("接着说")] } : FAILED])(m, p, undefined);
  });
  page("/ask/c1");
  expect((await screen.findByRole("alert")).textContent).toContain("大模型服务限流，第 3 步没有完成，已重试 2 次。");
  await userEvent.click(screen.getByRole("button", { name: "继续" }));
  expect(await screen.findByText("接着说")).toBeTruthy();
  expect(screen.getAllByText("问", { selector: ".ask-question" })).toHaveLength(1);
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
});

test("failures that cannot be recovered offer nothing to click, and older records can be answered again", async () => {
  serve(saved([{ ...FAILED, id: "m0", failure: { ...FAILED.failure, kind: "额度用完", tried: 0, actions: [] } }, { ...FAILED, failure: null, failed_step: "写回答：X" }]));
  page("/ask/c1");
  const [a, b] = await screen.findAllByRole("alert");
  expect(a.textContent).toBe("大模型账户余额不足，暂时不能回答，需要负责人处理。");
  expect(within(b).getAllByRole("button").map((x) => x.textContent)).toEqual(["重新回答"]);
});

test("opening a conversation that is still answering joins it from the start", async () => {
  const s = open();
  serve((m, p) => (p.includes("/m1/events?after=0") ? s.r : saved([{ ...FAILED, status: "generating", failure: null, parts: [] }])(m, p, undefined)));
  page("/ask/c1");
  await waitFor(() => expect(calls.some((c) => c.path.includes("/events"))).toBe(true));
  s.push(numbered([["text", say("正在说")]]));
  expect(await screen.findByText("正在说")).toBeTruthy();
  expect(screen.getAllByText("问", { selector: ".ask-question" })).toHaveLength(1);
});

test("enter sends, shift+enter and choosing words in an input method do not, and a question that is too long cannot be sent", async () => {
  serve(saved([]));
  page("/ask/c1");
  const box = await screen.findByLabelText("问题");
  const posts = () => calls.filter((c) => c.method === "POST").length;
  await userEvent.type(box, "问{Shift>}{Enter}{/Shift}题");
  expect((box as HTMLTextAreaElement).value).toBe("问\n题");
  fireEvent.keyDown(box, { key: "Enter", isComposing: true });
  fireEvent.keyDown(box, { key: "Enter", keyCode: 229 });
  expect(posts()).toBe(0);
  fireEvent.change(box, { target: { value: "字".repeat(20_003) } });
  expect(screen.getByText("超出 3 字，每一问最多 2 万字")).toBeTruthy();
  fireEvent.keyDown(box, { key: "Enter" });
  expect(posts()).toBe(0);
  expect((screen.getByRole("button", { name: /发\s*送/ }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(box, { target: { value: "好" } });
  fireEvent.keyDown(box, { key: "Enter" });
  await waitFor(() => expect(posts()).toBe(1));
});

test("the conversation shows what it used, where older questions were compacted, and what the AI reads instead", async () => {
  const m = (k: number) => ({ id: `m${k}`, question: `第${k}个`, status: "completed", parts: [], focus: null, run_id: "r1" });
  const meter = { input: 1_200_000, cached: 900_000, known: 1_000_000, output: 5200, output_ms: 100_000, rounds: 3, steps: 9, used: 40_000, limit: 131_072 };
  serve((method, p) => {
    if (p === "/api/conversations/c1/messages") return [200, { focus: null, messages: [m(1), m(2), m(3)], meter, compacting: false, compactions: [{ id: "k0", until: 1 }, { id: "k1", until: 2 }] }];
    if (p === "/api/conversations/c1/compactions/k1") return [200, { asked: ["第 1 问｜对象：甲某｜只看秋季"], summary: "## 各对象的结论\n都可以" }];
    return saved([])(method, p, undefined);
  });
  page("/ask/c1");
  expect(await screen.findByLabelText("上下文已用 31%")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "1.2M tok · 缓存命中 90%" }));
  expect(await screen.findByText("52 tok/s")).toBeTruthy();
  const line = screen.getByTestId("compacted");
  expect(line.textContent).toContain("较早的 2 问已压缩");
  expect(line.compareDocumentPosition(screen.getByText("第3个")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  await userEvent.click(within(line).getByRole("button", { name: "查看" }));
  expect(await within(line).findByText("第 1 问 · 对象：甲某 · 只看秋季")).toBeTruthy();
  expect(within(line).getByText("各对象的结论")).toBeTruthy();
});

test("a value without a source shows the mark right after it", async () => {
  serve(saved([{ id: "m1", question: "多少钱", status: "completed", focus: null, run_id: "r1", parts: [
    { type: "text", para: 1, markdown: "学费 9,000 元[[1]]。", refs: [{ n: 1, ref: "9,000 元", ok: false, source: "value", value: null }] }] }]));
  page("/ask/c1");
  expect((await screen.findByTestId("cite-1")).parentElement!.textContent).toBe("学费 9,000 元无依据。");
});

test("filters changed on the last answer are shown above the question box, sent once, and kept on the question", async () => {
  const row = (id: string, school: string, college: string) => ({ id, program_name: `项目${id}`, college, season: "2027-09", next_deadline: null, all_closed: false, pending: 0, school });
  const rows = [row("1", "甲校", "商学院"), row("2", "乙校", "文学院")];
  const list = (xs: typeof rows) => ({ groups: [{ region: "香港", schools: xs.map((x) => ({ school_name: x.school, programs: [x] })) }], actions: {} });
  const part = (id: string) => ({ type: "component", id, component: "programs", name: "项目列表", at: "2026-12-26T00:00:00Z",
    data: { programs: rows.map((r) => ({ ...r, school_name: r.school, region: "香港" })), total: 2, filters: {} } });
  const m = (id: string, more = {}) => ({ id, question: `问${id}`, status: "completed", parts: [part("k1")], focus: null, run_id: `r${id}`, ...more });
  let messages = [m("m1"), m("m2")];
  serve((method, p, body) => {
    if (p.startsWith("/api/programs")) return [200, list(p.includes("%E4%B9%99") ? [rows[1]] : rows)];
    if (method === "POST" && p.endsWith("/messages")) {
      messages = [...messages, m("m3", { filters: { component: "项目列表", filters: { 学校: "乙校" }, summary: "1 个项目" } })];
      return new Response(sse([["end", { message: "m3", status: "completed" }]]), { headers: { "content-type": "text/event-stream" } });
    }
    return saved(messages)(method, p, body);
  });
  page("/ask/c1");
  await waitFor(() => expect(screen.getAllByTestId("component-programs")).toHaveLength(2));
  expect(screen.getAllByRole("combobox", { name: "学校" })).toHaveLength(1);  // 只有最后一次回答能改
  await userEvent.click(screen.getByRole("combobox", { name: "学校" }));
  await userEvent.click(await screen.findByText("乙校", { selector: ".ant-select-item-option-content" }));
  const chip = await screen.findByText("范围：项目列表 · 学校：乙校");
  await waitFor(() => expect(within(screen.getAllByTestId("component-programs")[1]).queryByText("项目1")).toBeNull());
  await userEvent.type(screen.getByLabelText("问题"), "这些里面哪个最早{enter}");
  await waitFor(() => expect(calls.find((c) => c.method === "POST" && c.path.endsWith("/messages"))?.body).toMatchObject({ filters: { part: "k1", values: { school: "乙校" } } }));
  expect(await screen.findByText("按屏幕上的范围：项目列表 · 学校：乙校")).toBeTruthy();
  await waitFor(() => expect(chip.isConnected).toBe(false));
});

test("while thinking the page shows what the AI is thinking, a retry replaces it, and it folds away once the answer starts", async () => {
  const s = open(), step = { message: "m1", step: 1, actor: "AI", node: "思考", status: "running" };
  serve((m, p) => (p.endsWith("/c1/messages") && m === "POST" ? s.r : saved([])(m, p, undefined)));
  page("/ask/c1");
  await askIt();
  s.push(numbered([["step", step], ["thinking", { message: "m1", step: 1, at: 0, text: "先用 run_query 查。" }], ["thinking", { message: "m1", step: 1, at: 15, text: "再看 [[t1.列表]]结果（t1），t2.列表.0 没有。" }]]));
  await waitFor(() => expect(screen.getByTestId("thinking").textContent).toBe("先用 查询 查。再看 结果，查询结果 没有。"));
  s.push(numbered([["thinking", { message: "m1", step: 1, at: 0, text: "重新想。" }]], 4));
  await waitFor(() => expect(screen.getByTestId("thinking").textContent).toBe("重新想。"));
  s.push(numbered([["text", say("回答")]], 5));
  expect(await screen.findByText("回答")).toBeTruthy();
  expect(screen.queryByTestId("thinking")).toBeNull();
  expect(screen.queryByRole("progressbar")).toBeNull();
});

test("the thinking of each step can be read again after the answer is done", async () => {
  serve(saved([{ id: "m1", question: "问", status: "completed", parts: [say("好")], focus: null, run_id: "r1",
    steps: [{ step: 1, actor: "AI", tool: null, label: "写回答", elements: [], ms: 5, sends: [{}], thinking: "想清楚了。" }] }]));
  page("/ask/c1");
  await userEvent.click(await screen.findByText(/直接回答/));
  expect(screen.queryByText(/想清楚了/)).toBeNull();
  expect(screen.queryByText("看思考")).toBeNull();
  await userEvent.click(await screen.findByTestId("gstep-1"));
  expect(screen.getByText(/想清楚了/)).toBeTruthy();
});

test("a name is written out however long it is, while other long values become a small label", async () => {
  const name = "某某大学 · 名字特别长的一个跨学科授课型硕士项目 · 2027-09", long = "很长的一段说明文字".repeat(5);
  serve(saved([{ id: "m1", question: "问", status: "completed", focus: null, run_id: "r1", parts: [{ type: "text", para: 1, markdown: "有[[1]]，要求[[2]]。",
    refs: [{ n: 1, ref: "t1.列表.0.名称", ok: true, value: name }, { n: 2, ref: "t1.列表.0.说明", ok: true, value: long }] }] }]));
  page("/ask/c1");
  expect((await screen.findByTestId("cite-1")).textContent).toBe(name);
  expect(screen.getByTestId("cite-2").textContent).not.toContain(long);
});

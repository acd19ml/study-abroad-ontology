// 工作台（工单 14 第 1 段，画板“R1 工作台”）：给假的事项，看每类怎样说明、给什么动作、怎样合并和筛选。
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { LabelsProvider, type Labels } from "../model/labels";
import { Workbench } from "./Workbench";

const REQ = "obj.apply.program_requirement";
const labels: Labels = { elements: {}, members: {
  [`${REQ}/ps_word_limit`]: { name: "词数甲" }, [`${REQ}/ps_points`]: { name: "要点甲" }, [`${REQ}/curriculum`]: { name: "课程甲" },
  "obj.apply.ps_version/origin": { name: "来源甲", values: { student_edit: "学生自改甲" } },
} };
const draft = { version_no: 3, origin: "student_edit", word_count: 712, char_count: 4000, reviewed: true, basis: { 上限甲: 650 } };
const item = (category: string, record: string, link: string, more = {}) => ({ source: "s", category, kind: "k", record, link,
  title: `标题${link}`, at: "2026-12-20T00:00:00Z", ...more });
const pending = (record: string, link: string, name: string, where: string) =>
  item("requirement_pending", record, link, { item: name, data: { reason: `原因${where}`, where } });

function show(items: unknown[]) {
  serve(items, []);
}
const row = async (link: string) => (await screen.findByText(`标题${link}`)).closest("tr")!;

test("每类事项写明发生了什么、接下来怎么做，并给出入口", async () => {
  show([
    item("checklist_unconfirmed", "1", "/applications/a", { data: { waiting: ["PS", "推荐信"] } }),
    item("check_failed", "2", "/applications/b/ps", { data: draft }),
    item("final_voided", "3", "/applications/c/ps", { data: { ...draft, version_no: 2 } }),
    item("awaiting_final", "4", "/applications/d/ps", { data: { ...draft, version_no: 1 } }),
    item("awaiting_final", "5", "/applications/e/ps", { data: { ...draft, version_no: 1, reviewed: false } }),
  ]);
  const a = await row("/applications/a");
  expect((a).textContent).toContain("还有 2 项没确认：PS、推荐信");
  expect(within(a).getByRole("link", { name: "记录确认" }).getAttribute("href")).toBe("/applications/a");
  expect((await row("/applications/b/ps")).textContent).toMatch(/检查不合格.*学生自改甲的第 3 稿.*712 词.*上限甲：650/);
  expect((await row("/applications/c/ps")).textContent).toMatch(/定稿作废.*第 2 稿.*最终确认作废/);
  expect((await row("/applications/d/ps")).textContent).toContain("学生已核对，等学生说定稿");
  expect((await row("/applications/e/ps")).textContent).toContain("等学生核对");
});

test("同一项目的待核对合成一行，按原因分开写去官网还是去网申系统", async () => {
  show([pending("1", "/programs/p", "ps_word_limit", "portal"), pending("2", "/programs/p", "ps_points", "portal"),
    pending("3", "/programs/p", "curriculum", "site"), pending("4", "/programs/q", "curriculum", "site")]);
  const p = await row("/programs/p");
  expect((p).textContent).toContain("词数甲、要点甲");
  expect((p).textContent).toContain("在网申系统看到后补充");
  expect((p).textContent).toContain("课程甲");
  expect((p).textContent).toContain("对照官网核对");
  expect((await row("/programs/q")).textContent).not.toContain("网申系统");
  screen.getByText("待我处理 · 2");
});

test("涉及进行中申请的变化排在只关项目的事项前面，待处理每页 10 行", async () => {
  show([...Array(12)].map((_, i) => pending(`${i}`, `/programs/${i}`, "curriculum", "site")).concat(
    [item("fetch_failed", "f", "/programs/f", { note: "读不出" }), item("requirement_changed", "app1", "/programs/c", { data: { changes: [] } })]));
  await row("/programs/c");
  const titles = screen.getAllByText(/^标题/).map((x) => x.textContent);
  expect(titles.slice(0, 2)).toEqual(["标题/programs/c", "标题/programs/f"]);
  expect(titles.length).toBe(10);
});

test("可以只看一类", async () => {
  show([item("check_failed", "2", "/applications/b/ps", { data: draft }), pending("3", "/programs/p", "curriculum", "site")]);
  await row("/programs/p");
  await userEvent.click(screen.getByText("稿件"));
  expect(screen.queryByText("标题/programs/p")).toBeNull();
  screen.getByText("标题/applications/b/ps");
});

const next = (text: string, id: string, part: string | null = "ps") => ({ text, object: "obj.apply.application", id, part });
const app = (id: string, more = {}) => ({ id, title: `学生${id} · 项目${id}`, link: `/applications/${id}`, program_id: `p${id}`, status: "preparing",
  ready_to_submit: "否", target_round: { id: "r1", round_name: "第 1 批", opens_on: null, closes_on: "2027-01-15", rolling: null },
  round_window: "开放中", days_left: 28, next_round: null, draft: null, next: next("上传第 1 稿", id), ...more });

function serve(items: unknown[], applications: unknown[]) {
  const calls: { path: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (input: Request) => {
    const path = new URL(input.url).pathname;
    if (input.method === "POST") { calls.push({ path, body: await input.json() }); items = []; }
    const data = path === "/api/active-applications" ? { applications } : { items, missing_sources: [] };
    return new Response(JSON.stringify(data), { status: 200, headers: { "content-type": "application/json" } });
  });
  render(<LabelsProvider value={labels}><MemoryRouter><Workbench /></MemoryRouter></LabelsProvider>);
  return calls;
}

test("进行中的申请写出当前稿件、下一步和目标批次", async () => {
  serve([], [
    app("a", { round_window: "已截止", days_left: -3, next_round: { id: "r2", round_name: "第 2 批", closes_on: "2027-01-31" },
      draft: { version_no: 3, status: "check_failed", reviewed: false }, next: next("等学生压缩后上传", "a") }),
    app("b", { next: next("记录客户确认（还差 2 项）", "b", null), draft: { version_no: 2, status: "student_final_confirmed", reviewed: true } }),
    app("c", { next: { text: "先补充项目要求", object: "obj.apply.program", id: "pc", part: null }, target_round: null, round_window: "未知", days_left: null }),
  ]);
  const a = (await screen.findByText("学生a · 项目a")).closest("tr")!;
  expect(a.textContent).toMatch(/第 3 稿.*压缩后上传.*第 1 批.*已截止.*第 2 批.*2027-01-31 截止.*改选/);
  const b = screen.getByText("学生b · 项目b").closest("tr")!;
  expect(b.textContent).toMatch(/第 2 稿.*还差 2 项.*还剩 28 天/);
  const c = screen.getByText("学生c · 项目c").closest("tr")!;
  expect(c.textContent).toContain("还没有稿件");
  expect(within(c).getByRole("link", { name: "先补充项目要求" }).getAttribute("href")).toBe("/programs/pc");
});

test("要求有变化写明前后的值，点已知悉记到看到的最近一条", async () => {
  const calls = serve([item("requirement_changed", "app1", "/programs/p", { at: "2026-12-21T01:00:00Z",
    data: { changes: [{ item: "curriculum", old_value: "甲", new_value: "乙", synced_at: "2026-12-21T01:00:00Z" }] } })], []);
  const r = await row("/programs/p");
  expect(r.textContent).toMatch(/课程甲：甲 → 乙/);
  await userEvent.click(within(r).getByRole("button", { name: "已知悉" }));
  await screen.findByText("待我处理 · 0");
  expect(calls).toEqual([{ path: "/api/applications/app1/acknowledge-requirement-changes", body: { seen_until: "2026-12-21T01:00:00Z" } }]);
});

test("待核对的要求写明发现日期和来源页面（US-0402 AC4）", async () => {
  const data = { reason: "原因", where: "site" };
  show([item("requirement_pending", "1", "/programs/a", { item: "x", data: { ...data, page: "/page-a" } }),
    item("requirement_pending", "2", "/programs/a", { item: "y", at: "2026-12-18T00:00:00Z", data: { ...data, page: null } })]);
  const r = await row("/programs/a");
  expect(within(r).getByText(/发现于 2026-12-18 至 2026-12-20/)).toBeTruthy();
  expect(within(r).getByRole("link", { name: "来源页面" }).getAttribute("href")).toBe("/page-a");
});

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
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ items, missing_sources: [] }), { status: 200, headers: { "content-type": "application/json" } }));
  render(<LabelsProvider value={labels}><MemoryRouter><Workbench /></MemoryRouter></LabelsProvider>);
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
  expect((await row("/applications/b/ps")).textContent).toMatch(/检查不合格.*学生自改甲的第 3 稿.*712 词.*上限甲 650/);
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

test("可以只看一类", async () => {
  show([item("check_failed", "2", "/applications/b/ps", { data: draft }), pending("3", "/programs/p", "curriculum", "site")]);
  await row("/programs/p");
  await userEvent.click(screen.getByText("稿件"));
  expect(screen.queryByText("标题/programs/p")).toBeNull();
  screen.getByText("标题/applications/b/ps");
});

// 按权限显示按钮和区域（auth.md 3.6；Q-299）：没有权限的不显示，也不请求它的数据。
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { PermissionsProvider } from "../me";
import { ApplicationDetail } from "./ApplicationDetail";
import { PsDocument } from "./PsDocument";
import { RunDetail } from "./RunDetail";
import { StudentDetail } from "./StudentDetail";
import { StudentList } from "./StudentList";
import { SyncStatus } from "./SyncStatus";
import { Workbench } from "./Workbench";

const READER = ["workspace:read", "program:read", "student:read", "application:read", "ps:read", "file:read", "task:read", "run:read"];
const FULL = [...READER, "conversation:use", "file:upload", "task:retry", "run:reveal_run_actor", "student:extract_background_facts",
  "student:record_background_fact", "student:correct_background_fact", "application:record_intention", "application:acknowledge_requirement_changes",
  "application:record_checklist_confirmation", "application:undo_checklist_confirmation", "ps:upload_student_edit", "ps:upload_manual_draft", "ps:record_student_review"];
const NONE = { ok: false, kind: "permission" };
const denied = Object.fromEntries(["change_target_round", "mark_other_materials_final", "unmark_other_materials_final", "send_checklist", "record_checklist_confirmation",
  "undo_checklist_confirmation", "replace_checklist_material", "record_submitted", "abandon_application", "restore_application", "upload_student_edit", "upload_manual_draft",
  "record_student_review", "undo_student_review", "record_final_confirmation", "undo_final_confirmation"].map((x) => [`act.apply.${x}`, NONE]));

const fact = { category: "experience", content: "实习", source: "student_verbal" };
const STUDENT = { id: "s1", name: "林晓", shown_name: "林晓", created_on: "2027-01-10", study_status: "undergraduate", responsible_consultant: "x", row_version: 1,
  facts: [], source_texts: [], drafts: [{ id: "d1" }] };
const DRAFT = { id: "d1", status: "pending", content: { items: [{ 关系: "新增", 依据片段: null, 关联事实: null, 可能重复: "否", status: "pending", fact }], 编造请求: [], 待追问: [], 给你的事项: [] } };
const app = (ps: boolean) => ({ id: "a1", student_id: "s1", student_name: "林晓", program_id: "p1", program_name: "新闻学", school_name: "某大学", title: "林晓 · 新闻学", link: "/applications/a1",
  season: "2027", selected_stream: null, status: "preparing", other_materials_final: "no", materials_finalized: "否", target_round: null, round_window: "未知", ready_to_submit: "否", rounds: [],
  checklist_sent: true, submit_corrections: [], days_left: null, actions: denied, draft: ps ? { version_no: 1, status: "check_failed" } : null, next: ps ? { text: "等学生压缩后上传", object: "obj.apply.application", id: "a1", part: "ps" } : null,
  checklist: [{ id: "i1", kind: "ps", material: "PS", final_version: "v1", final_version_no: 1, confirmed_on: "2027-01-01", actions: denied }, { id: "i2", kind: "other", material: "CV", final_version: null, final_version_no: null, confirmed_on: null, actions: denied }] });
const VERSION = { id: "v1", version_no: 1, origin: "student_edit", language: "英文", status: "check_failed", word_count: 9, char_count: 9, student_reviewed_on: null, created_at: "2027-01-01T00:00:00Z",
  is_current: true, actions: denied, body: "Text", answers: [], over_limit: null, file: null };
const CHANGED = { source: "application", category: "requirement_changed", name: "要求有变化", about: null, note: "", kind: "k", record: "a1", item: null, at: "2027-01-01T00:00:00Z", title: "林晓", link: "/programs/p1",
  data: { changes: [{ item: "ps_word_limit", old_value: "1", new_value: "2", synced_at: "2027-01-01T00:00:00Z" }] } };
const RUN = { id: "r1", kind: "ask", activity_id: null, actor: "x", via: "page", outcome: "ok", status: "completed", model_version: "v", started_at: "2027-01-01T00:00:00Z", duration_ms: 1, cost: 0, hidden: false, hidden_at: null,
  question: "问题", parts: [], steps: [], llm_calls: [], feedback: [], conversation: [] };

let asked: string[] = [];
let others = false; // 打开的学生归别人负责
beforeEach(() => { others = false; });
function open(path: string, permissions: string[], ps = permissions.includes("ps:read"), versions: unknown[] = [VERSION]) {
  asked = [];
  const answer: Record<string, unknown> = {
    "/api/students": { students: [{ ...STUDENT, applications: permissions.includes("application:read") ? 3 : null }] }, "/api/students/s1": STUDENT, "/api/fact-extractions/d1": DRAFT,
    "/api/applications": { applications: [app(ps)] }, "/api/active-applications": { applications: [app(ps)] }, "/api/applications/a1": app(ps),
    "/api/applications/a1/ps": { document: "d", next: app(ps).next, versions, actions: denied }, "/api/ps-versions/v1": VERSION, "/api/ps-versions/v1/diff": { against: null, changes: [] },
    "/api/workbench-items": { items: [CHANGED], missing_sources: [] }, "/api/programs": { groups: [] }, "/api/runs/r1": RUN };
  vi.stubGlobal("fetch", async (r: Request) => {
    const p = new URL(r.url).pathname;
    asked.push(p);
    return new Response(JSON.stringify({ ...(answer[p] as object ?? {}), ...(others && { editable: false }) }), { status: p in answer ? 200 : 404, headers: { "content-type": "application/json" } });
  });
  const pages: [string, ReactElement][] = [["/", <Workbench />], ["/students", <StudentList />], ["/students/:id/:tab?", <StudentDetail />], ["/applications/:id", <ApplicationDetail />],
    ["/applications/:id/ps", <PsDocument />], ["/observe/runs/:id", <RunDetail />]];
  return render(<PermissionsProvider value={permissions}><MemoryRouter initialEntries={[path]}><Routes>
    {pages.map(([at, page]) => <Route key={at} path={at} element={page} />)}</Routes></MemoryRouter></PermissionsProvider>);
}
const buttons = () => screen.queryAllByRole("button").map((b) => (b.getAttribute("aria-label") ?? b.textContent ?? "").replace(/\s/g, ""));

// 地址、先等到哪些文字、有权限时应有的操作
const PAGES: [string, RegExp, RegExp[]][] = [
  ["/students/s1/background", /AI 整理的草稿/, [/整份丢弃/, /^确认$/, /^丢弃$/, /问AI/, /添加申请项目/]],
  ["/students/s1/applications", /新闻学/, [/record_intention/, /录入背景与成绩/]],
  ["/applications/a1", /材料定稿/, [/更多/, /问AI/]],
  ["/applications/a1/ps", /第 1 稿/, [/上传新稿/, /更多/, /问AI/]],
  ["/", /进行中的申请/, [/已知悉/]],
  ["/observe/runs/r1", /问题/, [/查看原文和身份/]],
];

test.each(PAGES)("%s offers a reader no operation, and offers them with the permission", async (path, ready, operations) => {
  const reader = open(path, READER);
  await waitFor(() => expect(screen.queryAllByText(ready).length).toBeGreaterThan(0));
  await waitFor(() => expect(asked.length).toBeGreaterThan(0));
  for (const o of operations) expect(buttons().filter((b) => o.test(b)), String(o)).toEqual([]);
  expect(screen.queryByText("添加申请项目")).toBeNull();
  expect(document.querySelector("input[type=file]")).toBeNull();
  reader.unmount();
  if (path.startsWith("/applications")) return; // 这两页的操作由接口的 actions 决定，已有测试
  open(path, FULL);
  await waitFor(() => { for (const o of operations) expect(buttons().some((b) => o.test(b)), `${o} 在 ${buttons()}`).toBe(true); });
});

test("a reader is not shown an upload form when there is no draft yet", async () => {
  open("/applications/a1/ps", READER, true, []);
  expect(await screen.findByText("还没有稿件")).toBeTruthy();
  expect(screen.queryByLabelText("正文")).toBeNull();
});

test("without the permission for drafts the pages leave them out and do not ask for them", async () => {
  const rest = READER.filter((p) => p !== "ps:read");
  const first = open("/applications/a1", rest);
  expect(await screen.findByText("材料定稿")).toBeTruthy();
  expect(screen.queryByTestId("ps-summary")).toBeNull();
  expect(screen.queryByText("最终版本")).toBeNull();
  expect(screen.queryByRole("tab", { name: "文书" })).toBeNull();
  first.unmount();
  const second = open("/students/s1/documents", rest);
  expect(await screen.findByText("没有权限")).toBeTruthy();
  expect(asked.filter((p) => p.endsWith("/ps"))).toEqual([]);
  second.unmount();
  open("/", rest);
  await screen.findAllByText(/新闻学/);
  expect(screen.queryByText("PS 当前版本")).toBeNull();
});

test("without the permission for applications a student's page leaves them out and does not ask for them", async () => {
  const rest = READER.filter((p) => p !== "application:read");
  const first = open("/students/s1", rest);
  expect(await screen.findByRole("tab", { name: "背景与资料" })).toBeTruthy();
  expect(screen.queryByRole("tab", { name: "申请" })).toBeNull();
  expect(screen.queryByText(/进行中的申请/)).toBeNull();
  first.unmount();
  const second = open("/students", rest);
  expect(await screen.findByText("林晓")).toBeTruthy();
  expect(screen.queryByText("申请数")).toBeNull();
  second.unmount();
  const third = open("/", rest);
  expect(await screen.findByText(/待我处理/)).toBeTruthy();
  expect(screen.queryByText(/进行中的申请/)).toBeNull();
  third.unmount();
  open("/applications/a1/ps", rest);
  expect((await screen.findAllByText(/第 1 稿/)).length).toBeGreaterThan(0);
  expect(screen.queryByText(/没有下一步/)).toBeNull();
  expect(asked.filter((p) => p.includes("applications") && !p.endsWith("/ps"))).toEqual([]);
});

test("the more menu disappears when nothing is left in it", async () => {
  open("/applications/a1", FULL.filter((p) => !p.startsWith("application:undo")));
  expect(await screen.findByText("材料定稿")).toBeTruthy();
  expect(buttons().filter((b) => b.startsWith("更多"))).toEqual([]);
});

test("retrying what a sync missed needs its permission", async () => {
  const s = { started_at: "x", finished_at: "x", running: false, seconds: 1, schools: [], failures: [{ task: "t", school_name: "某大学", program_name: null, reason: null }] };
  const shown = (permissions: string[]) => render(<PermissionsProvider value={permissions}><SyncStatus s={s} /></PermissionsProvider>);
  const reader = shown(READER);
  expect(screen.queryByRole("button")).toBeNull();
  reader.unmount();
  shown([...FULL, "program:request_resync"]);
  await userEvent.click(screen.getByRole("button", { name: "重试这些" }));
});

test.each(PAGES.slice(0, 4))("%s of a student someone else is responsible for offers no operation but asking", async (path, ready, operations) => {
  const mine = [...FULL, "student:read_all"];
  others = true;
  open(path, mine);
  await waitFor(() => expect(screen.queryAllByText(ready).length).toBeGreaterThan(0));
  expect(screen.getByText("只能查看")).toBeTruthy();
  for (const o of operations.filter((x) => !x.test("问AI"))) expect(buttons().filter((b) => o.test(b)), String(o)).toEqual([]);
  expect(buttons().some((b) => b.includes("问AI"))).toBe(true);
  expect(document.querySelector("input[type=file]")).toBeNull();
});

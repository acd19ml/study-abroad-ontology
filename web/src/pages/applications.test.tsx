// 申请与 PS 页面（工单 08 第 4 段）：给假的接口返回，看页面怎样显示、提交什么。名称用假标签，证明取自模型。
// 能否执行、是否超长等都由接口给出，这里只核对页面照着显示、按钮照着置灰。
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { LabelsProvider, type Labels } from "../model/labels";
import { ApplicationDetail } from "./ApplicationDetail";
import { PsDocument } from "./PsDocument";
import { StudentApplications } from "./StudentApplications";

const labels: Labels = {
  elements: {
    "act.apply.send_checklist": { name: "发清单甲" }, "act.apply.record_checklist_confirmation": { name: "录确认甲" },
    "act.apply.record_submitted": { name: "记递交甲" }, "act.apply.undo_checklist_confirmation": { name: "撤确认甲" }, "act.apply.replace_checklist_material": { name: "换材料甲" }, "act.apply.correct_submitted": { name: "改正甲" },
    "act.apply.abandon_application": { name: "放弃甲" }, "act.apply.restore_application": { name: "恢复甲" }, "act.apply.record_intention": { name: "记意向甲" },
    "act.apply.upload_student_edit": { name: "传自改稿甲" }, "act.apply.upload_manual_draft": { name: "手动上传甲" },
    "act.apply.record_final_confirmation": { name: "最终确认甲" }, "act.apply.record_student_review": { name: "核对甲" },
    "fact.apply.ps_over_limit": { name: "超长甲" }, "fact.apply.ready_to_submit": { name: "待递交甲" },
  },
  members: {
    "obj.apply.application/status": { name: "状态甲", values: { preparing: "准备中甲", submitted: "已递交甲" } },
    "obj.apply.checklist_item/kind": { name: "类型甲", values: { ps: "PS甲", other: "其他甲" } },
    "obj.apply.checklist_item/confirmed_on": { name: "确认日期甲", when_empty: "未确认甲" },
    "obj.apply.ps_version/status": { name: "版本状态甲", values: { check_passed: "合格甲", check_failed: "不合格甲" } },
    "obj.apply.ps_version/origin": { name: "来源甲", values: { student_edit: "自改稿甲" } },
  },
};

type Handler = (method: string, path: string, body: unknown) => [number, unknown];
let calls: { method: string; path: string; body: unknown }[] = [];
function serve(handler: Handler) {
  calls = [];
  vi.stubGlobal("fetch", async (input: Request) => {
    const url = new URL(input.url);
    const text = input.method === "GET" ? "" : await input.text();
    const body = text && text.startsWith("{") ? JSON.parse(text) : undefined;
    calls.push({ method: input.method, path: url.pathname + url.search, body });
    const [status, data] = handler(input.method, url.pathname + url.search, body);
    return new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
  });
}
const page = (path: string) => render(
  <LabelsProvider value={labels}>
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/applications/:id" element={<ApplicationDetail />} />
        <Route path="/applications/:id/ps" element={<PsDocument />} />
        <Route path="/students/:id" element={<StudentApplications studentId="s1" />} />
      </Routes>
    </MemoryRouter>
  </LabelsProvider>,
);
const posts = () => calls.filter((c) => c.method === "POST");
const OK = { ok: true };
const NO = { ok: false, kind: "precondition" };

const APP = { id: "a1", student_id: "s1", student_name: "林晓", program_id: "p1", program_name: "新闻学硕士", school_name: "某大学",
  season: "2027", selected_stream: null, status: "preparing", other_materials_final: "yes", materials_finalized: "是",
  target_round: { id: "r1", round_name: "第一轮", opens_on: null, closes_on: "2027-01-15", rolling: null }, round_window: "已截止",
  ready_to_submit: "否", rounds: [], checklist_sent: true, submit_corrections: [],
  checklist: [
    { id: "i1", kind: "ps", material: "PS", final_version: "v2", final_version_no: 2, confirmed_on: null, actions: {} },
    { id: "i2", kind: "other", material: "CV", final_version: null, final_version_no: null, confirmed_on: null, actions: {} },
  ],
  actions: { "act.apply.record_checklist_confirmation": OK, "act.apply.record_submitted": NO, "act.apply.send_checklist": NO },
};

test("application shows the target round window from the API and asks to pick the next round when it has closed", async () => {
  serve(() => [200, APP]);
  page("/applications/a1");
  expect(await screen.findByText("已截止")).toBeTruthy();
  expect(screen.getByText(/请改选下一批/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "记递交甲" }).hasAttribute("disabled")).toBe(true);
});

test("the client's confirmation is recorded for one item, or for all pending items at once", async () => {
  serve((m) => [200, m === "GET" ? APP : { written: {} }]);
  page("/applications/a1");
  await userEvent.click(await screen.findByRole("button", { name: "客户确认了全部" }));
  await userEvent.click(screen.getByRole("button", { name: "客户已确认 CV" }));
  expect(screen.getByText(/已确认 0 \/ 2/)).toBeTruthy();
  expect(posts()[0]).toMatchObject({ path: "/api/applications/a1/checklist-confirmations", body: { items: [] } });
  expect(posts()[1]).toMatchObject({ body: { items: ["i2"] } });
});

test("before sending the checklist the consultant unticks materials that do not apply; everything is ticked at first", async () => {
  const materials = [{ material: "CV", necessity: "required", note: null, school_wide: false }, { material: "内地验证报告", necessity: null, note: "六个月内有效", school_wide: true }];
  const actions = { ...APP.actions, "act.apply.send_checklist": OK };
  serve((m) => [200, m === "GET" ? { ...APP, checklist_sent: false, checklist: [], materials, actions } : { written: {} }]);
  page("/applications/a1");
  const box = await screen.findByRole("checkbox", { name: "内地验证报告" }) as HTMLInputElement;
  expect([box.checked, (screen.getByRole("checkbox", { name: "CV" }) as HTMLInputElement).checked]).toEqual([true, true]);
  expect(screen.getByText("六个月内有效")).toBeTruthy();
  await userEvent.click(box);
  await userEvent.click(screen.getByRole("button", { name: "发清单甲" }));
  expect(posts()[0]).toMatchObject({ path: "/api/applications/a1/send-checklist", body: { left_out: ["内地验证报告"] } });
});

test("undoing a confirmation or replacing a material sits under the row's more menu, once the row is confirmed", async () => {
  const confirmed = APP.checklist.map((i) => ({ ...i, confirmed_on: "2026-12-21", actions: { "act.apply.undo_checklist_confirmation": OK, "act.apply.replace_checklist_material": OK } }));
  serve((m) => [200, m === "GET" ? { ...APP, checklist: confirmed } : { written: {} }]);
  page("/applications/a1");
  await userEvent.click(await screen.findByRole("button", { name: "更多 CV" }));
  expect(await screen.findByRole("menuitem", { name: "换材料甲" })).toBeTruthy();
  await userEvent.click(screen.getByRole("menuitem", { name: "撤确认甲" }));
  expect(posts()[0].path).toBe("/api/checklist-items/i2/undo-confirmation");
});

test("the application page shows the current draft, its status and the next step", async () => {
  serve(() => [200, { ...APP, draft: { version_no: 2, status: "check_failed", reviewed: false }, next: OVERVIEW.next }]);
  page("/applications/a1");
  const card = await screen.findByTestId("ps-summary"); // US-0711-AC1
  await within(card).findByText(/第 2 稿/);
  expect(card.textContent).toMatch(/不合格甲.*下一步.*等学生压缩后上传/);
  expect(within(card).getByRole("link", { name: "打开稿件页" }).getAttribute("href")).toBe("/applications/a1/ps");
  expect(screen.getByRole("link", { name: "第 2 稿" }).getAttribute("href")).toBe("/applications/a1/ps"); // 清单里的最终版本
});

test("submission corrections show the local time", async () => {
  serve(() => [200, { ...APP, submit_corrections: [{ corrected_at: "2026-12-22T04:10:00+00:00", reason: "记错了" }] }]);
  page("/applications/a1");
  const li = (await screen.findByText(/记错了/)).textContent!;
  expect(li).toContain(new Date("2026-12-22T04:10:00Z").toLocaleString("zh-CN", { dateStyle: "medium", timeStyle: "short" }));
});

test("a rejected command shows the rule that stopped it", async () => {
  serve((m) => (m === "GET" ? [200, APP] : [409, { kind: "precondition", rule_id: "rule.apply.x", message: "PS 当前版本还没最终确认" }]));
  page("/applications/a1");
  await userEvent.click(await screen.findByRole("button", { name: "客户确认了全部" }));
  expect(await screen.findByText("PS 当前版本还没最终确认")).toBeTruthy();
});

test("less used commands are under more; abandoning asks first, and an abandoned application offers to restore", async () => {
  const actions = { ...APP.actions, "act.apply.abandon_application": OK, "act.apply.unmark_other_materials_final": NO };
  serve((m) => [200, m === "GET" ? { ...APP, actions } : { written: {} }]);
  const { unmount } = page("/applications/a1");
  await userEvent.click(await screen.findByRole("button", { name: /更多/ }));
  expect((await screen.findByRole("menuitem", { name: /前置条件不满足/ })).getAttribute("aria-disabled")).toBe("true");
  expect(screen.queryByRole("menuitem", { name: "改正甲" })).toBeNull(); // 只在已递交时出现
  await userEvent.click(screen.getByRole("menuitem", { name: "放弃甲" }));
  expect(posts()).toHaveLength(0);
  await userEvent.click(screen.getByRole("button", { name: /确\s*定/ }));
  expect(posts()[0].path).toBe("/api/applications/a1/abandon");
  unmount();
  serve(() => [200, { ...APP, status: "abandoned", actions: { "act.apply.restore_application": OK } }]);
  page("/applications/a1");
  expect(await screen.findByRole("button", { name: "恢复甲" })).toBeTruthy();
});

const OVERVIEW = { document: "d1", next: { text: "等学生压缩后上传", object: "obj.apply.application", id: "a1", part: "ps" } as object | null, actions: { "act.apply.upload_student_edit": OK, "act.apply.upload_manual_draft": OK },
  versions: [
    { id: "v2", version_no: 2, origin: "student_edit", language: "en", status: "check_failed", word_count: 820, char_count: 4900,
      student_reviewed_on: null, created_at: "2027-01-12T08:00:00+00:00", is_current: true,
      actions: { "act.apply.record_final_confirmation": NO, "act.apply.record_student_review": OK } },
    { id: "v1", version_no: 1, origin: "student_edit", language: "en", status: "check_passed", word_count: 790, char_count: 4700,
      student_reviewed_on: null, created_at: "2027-01-10T08:00:00+00:00", is_current: false, actions: {} },
  ] };
const V2 = { ...OVERVIEW.versions[0], body: "Full text of version two", answers: [], file: { id: "f1", name: "林晓_PS_v2.docx" },
  over_limit: { value: "是", basis: { "PS 版本.词数": 820, "项目要求.PS 词数上限": 800 } } };
const PREVIEW = { language: "英文", word_count: 3, char_count: 12, over_limit: { value: "否", basis: {} },
  answers: [{ seq: 1, answer_text: "First answer", word_count: 2 }, { seq: 2, answer_text: "Two", word_count: 1 }] };

const V1 = { ...OVERVIEW.versions[1], body: "Full text of version one", answers: [], file: null, over_limit: { value: "否", basis: {} } };
const DIFF = { against: "v1", changes: [{ op: "equal", text: "Full text of version" }, { op: "delete", text: "one" }, { op: "insert", text: "two" }] };

function psServer(extra: Handler = () => [200, {}], overview: object = OVERVIEW): Handler {
  return (m, path, body) => {
    if (m === "GET" && path === "/api/applications/a1/ps") return [200, overview];
    if (m === "GET" && path === "/api/applications/a1") return [200, APP];
    if (m === "GET" && path === "/api/ps-versions/v1") return [200, V1];
    if (m === "GET" && path === "/api/ps-versions/v2/diff?against=v1") return [200, DIFF];
    if (m === "GET" && path === "/api/ps-versions/v2") return [200, V2];
    if (path === "/api/applications/a1/ps/previews") return [200, PREVIEW];
    return m === "GET" ? [404, {}] : extra(m, path, body);
  };
}

test("the current version shows the over-limit verdict and its basis, where it came from, and what changed since the last one", async () => {
  serve(psServer());
  page("/applications/a1/ps");
  expect(await screen.findByText(/项目要求.PS 词数上限：800/)).toBeTruthy();
  const diff = await screen.findByTestId("diff"); // 默认与上一版比较（US-0711-AC3）
  expect(diff.querySelector("del")!.textContent).toContain("one");
  expect(diff.querySelector("ins")!.textContent).toContain("two");
  expect(screen.getByRole("link", { name: "林晓_PS_v2.docx" }).getAttribute("href")).toBe("/api/files/f1/content");
  expect(screen.getByTestId("version-info").textContent).toMatch(/自改稿甲.*2027/);
  expect(screen.getByText(/林晓 · 某大学 新闻学硕士/)).toBeTruthy();
});

test("any two versions can be compared, always from the older to the newer, or none", async () => {
  serve(psServer());
  page("/applications/a1/ps");
  await userEvent.click(await screen.findByTestId("version-1"));
  expect(await screen.findByText("Full text of version one")).toBeTruthy(); // 第一版没有上一版，直接看正文
  expect(screen.getByTestId("version-info").textContent).toContain("没有原始文件");
  await userEvent.click(screen.getByRole("combobox", { name: "比较" }));
  await userEvent.click(await screen.findByTitle("与第 2 稿"));
  expect(await screen.findByText(/从第 1 稿到第 2 稿/)).toBeTruthy();
  expect(calls.at(-1)!.path).toBe("/api/ps-versions/v2/diff?against=v1");
  await userEvent.click(screen.getByRole("combobox", { name: "比较" }));
  await userEvent.click(await screen.findByTitle("不比较"));
  expect(await screen.findByText("Full text of version one")).toBeTruthy();
});

test("the top shows one next step for the current version; the rest is under more, following the API's availability", async () => {
  serve(psServer(undefined, { ...OVERVIEW, versions: [{ ...OVERVIEW.versions[0], status: "check_passed" }, ...OVERVIEW.versions.slice(1)], next: { text: "请学生核对，核对后记下", object: "obj.apply.application", id: "a1", part: "ps" } }));
  page("/applications/a1/ps");
  await userEvent.click(await screen.findByRole("button", { name: "学生已核对" }));
  expect(posts().at(-1)!.path).toBe("/api/ps-versions/v2/record-student-review");
  await userEvent.click(screen.getByRole("button", { name: /更多/ }));
  const final = await screen.findByRole("menuitem", { name: "学生已定稿" });
  expect(final.getAttribute("aria-disabled")).toBe("true");
  expect(screen.getByRole("menuitem", { name: "学生已核对" }).getAttribute("aria-disabled")).not.toBe("true");
});

test.each([
  ["先补充项目要求", "obj.apply.program", "p1", "去补充项目要求", "/programs/p1"],
  ["发出申请材料清单", "obj.apply.application", "a1", "去申请材料清单", "/applications/a1"],
])("when the next step %s is on another page the button leads there", async (text, object, id, name, href) => {
  serve(psServer(undefined, { ...OVERVIEW, next: { text, object, id, part: null } }));
  page("/applications/a1/ps");
  expect((await screen.findByRole("link", { name })).getAttribute("href")).toBe(href);
});

test("uploading needs a preview first, then sends the text with the answers as split in the preview", async () => {
  serve(psServer((m, path) => (path.endsWith("/student-edits") ? [200, { written: { ps_version: ["v3"] } }] : [200, {}])));
  page("/applications/a1/ps");
  await userEvent.click(await screen.findByRole("button", { name: "上传新稿" }));
  const upload = await screen.findByRole("button", { name: /^上\s*传$/ });
  await userEvent.type(screen.getByLabelText("正文"), "First answer Two");
  expect(upload.hasAttribute("disabled")).toBe(true);
  await userEvent.click(screen.getByRole("button", { name: /预\s*览/ }));
  expect(within(await screen.findByTestId("preview")).getByText(/3 词/)).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: /^上\s*传$/ }));
  expect(posts().at(-1)).toMatchObject({ path: "/api/applications/a1/ps/student-edits",
    body: { body: "First answer Two", answers: ["First answer", "Two"], file: null } });
});

test("with no draft yet the upload form is already open", async () => {
  serve(psServer(undefined, { ...OVERVIEW, document: null, versions: [], next: { text: "上传第 1 稿", object: "obj.apply.application", id: "a1", part: "ps" } }));
  page("/applications/a1/ps");
  expect(await screen.findByLabelText("正文")).toBeTruthy();
});

test("a new application is recorded with the chosen season and stream of the program's requirement", async () => {
  serve((m, path) => {
    if (path.startsWith("/api/applications?")) return [200, { applications: [] }];
    if (path === "/api/programs") return [200, { groups: [{ region: "香港", schools: [{ school_name: "某大学", programs: [{ id: "p1", program_name: "新闻学硕士" }] }] }] }];
    if (path === "/api/programs/p1") return [200, { requirements: [{ id: "q1", season: "2027", stream: "数据新闻", rounds: [] }] }];
    return [200, { written: { application: ["a2"] } }];
  });
  page("/students/s1");
  await userEvent.click(await screen.findByRole("combobox", { name: "项目" }));
  await userEvent.click(await screen.findByTitle("某大学 · 新闻学硕士"));
  await userEvent.click(screen.getByRole("combobox", { name: "申请季" }));
  await userEvent.click(await screen.findByTitle("2027 · 数据新闻"));
  await userEvent.click(screen.getByRole("button", { name: "记意向甲" }));
  expect(posts()[0]).toMatchObject({ path: "/api/programs/p1/applications",
    body: { student: "s1", season: "2027", selected_stream: "数据新闻", target_round: null } });
});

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
    "act.apply.record_submitted": { name: "记递交甲" }, "act.apply.record_intention": { name: "记意向甲" },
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

test("checklist confirmations go for the ticked items only, or for all pending items when none is ticked", async () => {
  serve((m) => [200, m === "GET" ? APP : { written: {} }]);
  page("/applications/a1");
  await userEvent.click(await screen.findByRole("button", { name: /录入全部 2 项/ }));
  await userEvent.click(screen.getByLabelText("选择 CV"));
  await userEvent.click(screen.getByRole("button", { name: /录入所选 1 项/ }));
  expect(posts()[0]).toMatchObject({ path: "/api/applications/a1/checklist-confirmations", body: { items: [] } });
  expect(posts()[1]).toMatchObject({ body: { items: ["i2"] } });
});

test("a rejected command shows the rule that stopped it", async () => {
  serve((m) => (m === "GET" ? [200, APP] : [409, { kind: "precondition", rule_id: "rule.apply.x", message: "PS 当前版本还没最终确认" }]));
  page("/applications/a1");
  await userEvent.click(await screen.findByRole("button", { name: /录入全部/ }));
  expect(await screen.findByText("PS 当前版本还没最终确认")).toBeTruthy();
});

const OVERVIEW = { document: "d1", actions: { "act.apply.upload_student_edit": OK, "act.apply.upload_manual_draft": OK },
  versions: [
    { id: "v2", version_no: 2, origin: "student_edit", language: "en", status: "check_failed", word_count: 820, char_count: 4900,
      student_reviewed_on: null, created_at: "2027-01-12T08:00:00+00:00", is_current: true,
      actions: { "act.apply.record_final_confirmation": NO, "act.apply.record_student_review": OK } },
    { id: "v1", version_no: 1, origin: "student_edit", language: "en", status: "check_passed", word_count: 790, char_count: 4700,
      student_reviewed_on: null, created_at: "2027-01-10T08:00:00+00:00", is_current: false, actions: {} },
  ] };
const V2 = { ...OVERVIEW.versions[0], body: "Full text of version two", answers: [],
  over_limit: { value: "是", basis: { "PS 版本.词数": 820, "项目要求.PS 词数上限": 800 } } };
const PREVIEW = { language: "英文", word_count: 3, char_count: 12, over_limit: { value: "否", basis: {} },
  answers: [{ seq: 1, answer_text: "First answer", word_count: 2 }, { seq: 2, answer_text: "Two", word_count: 1 }] };

function psServer(extra: Handler = () => [200, {}]): Handler {
  return (m, path, body) => {
    if (m === "GET" && path === "/api/applications/a1/ps") return [200, OVERVIEW];
    if (m === "GET" && path === "/api/ps-versions/v2") return [200, V2];
    if (path === "/api/applications/a1/ps/previews") return [200, PREVIEW];
    return m === "GET" ? [404, {}] : extra(m, path, body);
  };
}

test("the current version shows the over-limit verdict and its basis, and final confirmation follows the API's availability", async () => {
  serve(psServer());
  page("/applications/a1/ps");
  expect(await screen.findByText(/项目要求.PS 词数上限 800/)).toBeTruthy();
  expect(screen.getAllByText("不合格甲").length).toBe(2); // 时间线和版本详情各一处
  expect(screen.getByRole("button", { name: "最终确认甲" }).hasAttribute("disabled")).toBe(true);
  expect(screen.getByRole("button", { name: "核对甲" }).hasAttribute("disabled")).toBe(false);
});

test("uploading needs a preview first, then sends the text with the answers as split in the preview", async () => {
  serve(psServer((m, path) => (path.endsWith("/student-edits") ? [200, { written: { ps_version: ["v3"] } }] : [200, {}])));
  page("/applications/a1/ps");
  const upload = await screen.findByRole("button", { name: /^上\s*传$/ });
  await userEvent.type(screen.getByLabelText("正文"), "First answer Two");
  expect(upload.hasAttribute("disabled")).toBe(true);
  await userEvent.click(screen.getByRole("button", { name: /预\s*览/ }));
  expect(within(await screen.findByTestId("preview")).getByText(/3 词/)).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: /^上\s*传$/ }));
  expect(posts().at(-1)).toMatchObject({ path: "/api/applications/a1/ps/student-edits",
    body: { body: "First answer Two", answers: ["First answer", "Two"], file: null } });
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

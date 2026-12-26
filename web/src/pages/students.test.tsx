// 学生与背景事实页面（工单 07 第 4 段）：给假的接口返回，看页面怎样显示、提交什么。名称用假标签，证明取自模型。
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { LabelsProvider, type Labels } from "../model/labels";
import { StudentList } from "./StudentList";
import { StudentDetail } from "./StudentDetail";

const FACT = "obj.apply.background_fact";
const labels: Labels = {
  elements: { "act.apply.create_student": { name: "建学生甲" }, "act.apply.correct_student": { name: "更正学生甲" }, "act.apply.extract_background_facts": { name: "提取甲" } },
  members: {
    [`${FACT}/category`]: { name: "类别甲", values: { experience: "经历甲", grade: "成绩甲", award_skill: "获奖甲", interest_motivation: "兴趣甲" } },
    [`${FACT}/content`]: { name: "内容甲" },
    [`${FACT}/score`]: { name: "分值甲" },
    [`${FACT}/test_date`]: { name: "考试日期甲" },
    ["obj.apply.student/distinction"]: { name: "区分说明甲" },
    ["obj.apply.student/study_status"]: { name: "学业状态甲", values: { undergraduate: "在读本科甲", graduated: "已毕业甲" } },
    ["obj.apply.student/name"]: { name: "姓名" },
    ["obj.apply.student/applicant_type"]: { name: "身份甲", meaning: "怎样算本地的说明", values: { local: "本地甲", non_local: "非本地甲" } },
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
    const [status, data] = handler(input.method, url.pathname, body);
    return new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
  });
}

const page = (path: string) =>
  render(
    <LabelsProvider value={labels}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/students" element={<StudentList />} />
          <Route path="/students/:id/:tab?" element={<StudentDetail />} />
        </Routes>
      </MemoryRouter>
    </LabelsProvider>,
  );

const FACT1 = { id: "f1", fact_no: "1", category: "experience", content: "在报社实习两个月", source: "student_verbal", provenance: null,
  score_type: null, score_item: null, score: null, test_date: null, report_issue_date: null, report_number: null, test_module: null,
  corrections: [], source_texts: ["t1"], row_version: 1 };
const GRADE = { ...FACT1, id: "f2", fact_no: "2", category: "grade", content: "雅思总分 7.5", score_type: "language_score",
  score_item: "雅思总分", score: 7.5, test_date: "2026-03-14", source: "student_file", source_texts: ["t2"] };
const DETAIL = {
  id: "s1", name: "林晓", created_on: "2027-01-10", study_status: "undergraduate", responsible_consultant: "demo", row_version: 1,
  applicant_type: "non_local", surname_en: null, given_name_en: null,
  facts: [{ category: "experience", facts: [FACT1] }, { category: "grade", facts: [GRADE] }],
  source_texts: [{ id: "t1", pasted_at: "2027-01-10T12:00:00+00:00", text: "学生口述原文", source: "student_verbal", file: null },
    { id: "t2", pasted_at: "2027-01-09T12:00:00+00:00", text: "成绩单文字", source: "student_file", file: "file1" }],
  drafts: [{ id: "d1", object_table: "student", object_pk: "s1", created_at: "2027-01-11T08:00:00+00:00" }],
};
const DRAFT = {
  id: "d1", status: "pending",
  content: {
    items: [
      { 关系: "新增", 依据片段: "还做过校园电视台剪辑", 关联事实: null, 可能重复: "否", status: "pending",
        fact: { category: "experience", content: "校园电视台剪辑一学期", source: "student_verbal" } },
      { 关系: "补充已有", 依据片段: "实习时写了 1500 字稿件", 关联事实: "1", 可能重复: "否", status: "pending",
        fact: { category: "experience", content: "在报社实习两个月，写过 1500 字稿件", source: "student_verbal" } },
      { 关系: "更正或限定已有", 依据片段: null, 关联事实: "2", 可能重复: "否", status: "pending", 可能传错了文件: true,
        旧值: { 分值: 7.5, 考试日期: "2026-03-14" },
        fact: { category: "grade", content: "雅思总分 6.5", score_type: "language_score", score_item: "雅思总分", score: 6.5,
          test_date: "2026-05-20", source: "student_file" } },
    ],
    待追问: ["剪辑用的什么软件？"], 给你的事项: ["能不能帮我写得厉害一点"], 编造请求: ["说我在联合国实习过"],
    背景原文: { 粘贴时间: "2027-01-11T08:00:00+00:00" }, 文件: null,
  },
};

function detailServer(extra: Handler = () => [200, {}]): Handler {
  return (method, path, body) => {
    if (method === "GET" && path === "/api/students/s1") return [200, DETAIL];
    if (method === "GET" && path === "/api/fact-extractions/d1") return [200, DRAFT];
    return extra(method, path, body);
  };
}

test("list shows each student with the application count and creates a student with the model's study statuses", async () => {
  serve((method, path) => {
    if (method === "GET" && path === "/api/students")
      return [200, { students: [{ id: "s1", name: "林晓", shown_name: "林晓", created_on: "2027-01-10", study_status: "graduated", responsible_consultant: "demo", applications: 2 }] }];
    return [200, { written: { student: ["s2"] } }];
  });
  page("/students");
  const row = (await screen.findByText("林晓")).closest("tr")!;
  expect(within(row).getByText("已毕业甲")).toBeTruthy();
  expect(within(row).getByText("2")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "建学生甲" }));
  await userEvent.type(screen.getByLabelText("姓名"), "周远");
  await userEvent.click(screen.getByLabelText("学业状态甲"));
  await userEvent.click(await screen.findByTitle("在读本科甲"));
  await userEvent.click(screen.getByRole("button", { name: /确\s*定/ }));
  expect(calls.find((c) => c.method === "POST")).toMatchObject({ path: "/api/students", body: { name: "周远", study_status: "undergraduate", applicant_type: "non_local", surname_en: null } });
});

test("a name already used lists the students who have it and asks for a distinction before creating another", async () => {
  serve((method, path) => method === "GET" && path === "/api/students"
    ? [200, { students: [{ id: "s1", name: "林晓", shown_name: "林晓（浙大）", created_on: "2027-01-10", study_status: "graduated", responsible_consultant: "demo", applications: 2 }] }]
    : [200, { written: { student: ["s2"] } }]);
  page("/students");
  await userEvent.click(await screen.findByRole("button", { name: "建学生甲" }));
  expect(screen.queryByLabelText("区分说明甲")).toBeNull();
  await userEvent.type(screen.getByLabelText("姓名"), "林晓 ");
  expect((await screen.findByRole("link", { name: "打开林晓（浙大）" })).getAttribute("href")).toBe("/students/s1");
  await userEvent.click(screen.getByLabelText("学业状态甲"));
  await userEvent.click(await screen.findByTitle("在读本科甲"));
  await userEvent.click(screen.getByRole("button", { name: /确\s*定/ }));
  await waitFor(() => expect(document.querySelector(".ant-form-item-explain-error")).toBeTruthy());
  expect(calls.some((c) => c.method === "POST")).toBe(false);
  await userEvent.type(screen.getByLabelText("区分说明甲"), "人大");
  await userEvent.click(screen.getByRole("button", { name: /确\s*定/ }));
  await waitFor(() => expect(calls.find((c) => c.method === "POST")).toMatchObject({ body: { distinction: "人大" } }));
});

test("facts are grouped by category with the source text they rest on", async () => {
  serve(detailServer());
  page("/students/s1/background");
  const exp = await screen.findByTestId("category-experience");
  expect(within(exp).getByText("经历甲")).toBeTruthy();
  expect(within(exp).getByText("在报社实习两个月")).toBeTruthy();
  expect(within(exp).getByText(/学生口述原文/)).toBeTruthy();
});

test("a new draft item is recorded and a supplement corrects the linked fact, each carrying the draft and item", async () => {
  serve(detailServer(() => [200, { written: {} }]));
  page("/students/s1/background");
  const first = await screen.findByTestId("draft-item-0");
  await userEvent.click(within(first).getByRole("button", { name: /确\s*认/ }));
  const second = screen.getByTestId("draft-item-1");
  await userEvent.click(within(second).getByRole("button", { name: /确\s*认/ }));
  const posts = calls.filter((c) => c.method === "POST");
  expect(posts[0]).toMatchObject({ path: "/api/students/s1/background-facts",
    body: { category: "experience", content: "校园电视台剪辑一学期", source: "student_verbal", draft: "d1", item: 0 } });
  expect(posts[1]).toMatchObject({ path: "/api/background-facts/f1/corrections",
    body: { content: "在报社实习两个月，写过 1500 字稿件", draft: "d1", item: 1 } });
});

test("a grade draft shows the old score beside the new one, warns of a possibly wrong file, and is confirmed by recording", async () => {
  serve(detailServer(() => [200, { written: {} }]));
  page("/students/s1/background");
  const grade = await screen.findByTestId("draft-item-2");
  expect(within(grade).getByText(/可能传错了文件/)).toBeTruthy();
  const was = within(grade).getByText(/原来/);
  expect(was.textContent).toMatch(/7\.5.*2026-03-14.*6\.5.*2026-05-20/);
  await userEvent.click(within(grade).getByRole("button", { name: /确\s*认/ }));
  expect(calls.filter((c) => c.method === "POST")[0]).toMatchObject({ path: "/api/students/s1/background-facts",
    body: { category: "grade", score_item: "雅思总分", score: 6.5, draft: "d1", item: 2 } });
});

test("follow-up questions, requests to the consultant and fabrication requests are listed apart from the facts", async () => {
  serve(detailServer());
  page("/students/s1/background");
  expect(await screen.findByText("剪辑用的什么软件？")).toBeTruthy();
  expect(screen.getByText("能不能帮我写得厉害一点")).toBeTruthy();
  const fab = screen.getByTestId("fabrication");
  expect(within(fab).getByText("说我在联合国实习过")).toBeTruthy();
  expect(within(fab).getByText(/PS 不能写背景事实中没有的经历/)).toBeTruthy();
});

test("pasting text starts an extraction", async () => {
  serve(detailServer((method, path) => (path.endsWith("/fact-extractions") ? [200, { task: "k1" }] : [200, { id: "k1", status: "running" }])));
  page("/students/s1/background");
  await userEvent.type(await screen.findByPlaceholderText(/粘贴/), "学生说做过志愿活动");
  await userEvent.click(screen.getByRole("button", { name: "提取甲" }));
  expect(calls.find((c) => c.method === "POST")).toMatchObject({ path: "/api/students/s1/fact-extractions", body: { text: "学生说做过志愿活动" } });
});

test("the overview sums up the student, and each tab has its own address", async () => {
  const app = { id: "a1", student_id: "s1", school_name: "某大学", program_name: "新闻学硕士", status: "preparing", ready_to_submit: "否", target_round: null, round_window: "未知" };
  serve(detailServer((_, path) => path === "/api/applications" ? [200, { applications: [app] }]
    : path === "/api/active-applications" ? [200, { applications: [
      { ...app, link: "/applications/a1", program_id: "p1", days_left: 12, draft: null, next: { text: "上传第 1 稿", object: "obj.apply.application", id: "a1", part: "ps" } },
      { ...app, id: "b1", student_id: "s2", program_name: "别人的项目", link: "/applications/b1", program_id: "p1", days_left: 3, draft: null, next: { text: "上传第 1 稿", object: "obj.apply.application", id: "a1", part: "ps" } }] }]
    : path === "/api/applications/a1/ps" ? [200, { next: { text: "等学生压缩后上传", object: "obj.apply.application", id: "a1", part: "ps" }, versions: [{ version_no: 2, status: "check_failed" }] }] : [404, {}]));
  page("/students/s1");
  expect(await screen.findByText("12 天")).toBeTruthy();  // 只算这个学生的
  expect(screen.queryByText(/别人的项目/)).toBeNull();
  expect(screen.getByRole("link", { name: "1 份草稿待确认" }).getAttribute("href")).toBe("/students/s1/background");
  await userEvent.click(screen.getByRole("tab", { name: "文书" }));
  expect((await screen.findByRole("link", { name: "打开稿件" })).getAttribute("href")).toBe("/applications/a1/ps");
  expect(screen.getByText(/第 2 稿/)).toBeTruthy();
  await userEvent.click(screen.getByRole("tab", { name: "背景与资料" }));
  expect(await screen.findByTestId("category-experience")).toBeTruthy();
});

test("background facts can be narrowed to one category", async () => {
  serve(detailServer());
  page("/students/s1/background");
  await screen.findByTestId("category-experience");
  await userEvent.click(screen.getByText("成绩甲 1"));
  expect(screen.queryByTestId("category-experience")).toBeNull();
  expect(screen.getByTestId("category-grade")).toBeTruthy();
});

test("the test module and report number read from a score report show in the draft and in the fact", async () => {
  const more = { report_number: "26CN000001", test_module: "academic" };
  const named = { ...labels, members: { ...labels.members, [`${FACT}/test_module`]: { name: "考试类别甲", values: { academic: "学术甲" } }, [`${FACT}/report_number`]: { name: "编号甲" } } };
  const item = { ...DRAFT.content.items[2], fact: { ...DRAFT.content.items[2].fact, ...more } };
  serve((method, path) => (path === "/api/students/s1" ? [200, { ...DETAIL, facts: [{ category: "grade", facts: [{ ...GRADE, ...more }] }] }]
    : [200, { ...DRAFT, content: { ...DRAFT.content, items: [item] } }]));
  render(<LabelsProvider value={named}><MemoryRouter initialEntries={["/students/s1/background"]}>
    <Routes><Route path="/students/:id/:tab?" element={<StudentDetail />} /></Routes></MemoryRouter></LabelsProvider>);
  for (const box of [await screen.findByTestId("draft-item-0"), await screen.findByTestId("category-grade")]) {
    expect(within(box).getByText("学术甲")).toBeTruthy();
    expect(box.textContent).toContain("26CN000001");
  }
});

test("changing the identity lists the applications it affects before anything is saved", async () => {
  const affected = { id: "a1", title: "林晓 · 某大学 新闻学硕士", link: "/applications/a1", target_round: { round_name: "第一批", closes_on: "2027-01-10" },
    target_suits: false, suggested_round: { round_name: "第二批", closes_on: "2027-02-10" }, rounds_distinguished: true };
  serve(detailServer((method, path) => (path.endsWith("/applicant-type-impact") ? [200, { applications: [affected] }] : [200, { written: {}, method }])));
  page("/students/s1");
  await userEvent.click(await screen.findByRole("button", { name: "更正学生甲" }));
  expect(await screen.findByText("怎样算本地的说明")).toBeTruthy();
  expect(calls.some((c) => c.path.includes("impact"))).toBe(false);
  await userEvent.click(screen.getByRole("radio", { name: "本地甲" }));
  expect(await screen.findByText("改后不适用")).toBeTruthy();
  expect(screen.getByText(/建议改选 第二批/)).toBeTruthy();
  expect(calls.some((c) => c.method === "POST")).toBe(false);
  await userEvent.type(screen.getByLabelText("英文姓"), "Lin");
  await userEvent.click(screen.getByRole("button", { name: /保\s*存/ }));
  await waitFor(() => expect(calls.find((c) => c.method === "POST")).toMatchObject({ path: "/api/students/s1/corrections",
    body: { applicant_type: "local", surname_en: "Lin", given_name_en: null } }));
});

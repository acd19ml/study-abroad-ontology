// 项目知识库页面（工单 06 第 4 段）：给假的接口返回，看页面怎样显示、提交什么。名称用假标签，证明取自模型而不是写在页面里。
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { LabelsProvider, type Labels } from "../model/labels";
import { ProgramList } from "./ProgramList";
import { ProgramDetail } from "./ProgramDetail";

const REQ = "obj.apply.program_requirement";
const labels: Labels = {
  elements: { "rule.apply.correction_needs_value": { name: "规则甲" }, "act.apply.record_manual_correction": { name: "修正甲" }, "act.apply.verify_requirement_item": { name: "核对甲" } },
  members: {
    [`${REQ}/ps_word_limit`]: { name: "词数甲" },
    [`${REQ}/ps_char_limit`]: { name: "字符数甲" },
    [`${REQ}/ps_limit_certainty`]: { name: "确定程度甲", values: { found: "查明甲", not_found: "没找到甲" } },
    [`${REQ}/obtained_by`]: { name: "取得方式甲", values: { rule_parsed: "规则甲解析" } },
  },
};

type Handler = (method: string, path: string, body: unknown) => [number, unknown];
let calls: { method: string; path: string; body: unknown }[] = [];

function serve(handler: Handler) {
  calls = [];
  vi.stubGlobal("fetch", async (input: Request) => {
    const url = new URL(input.url);
    const text = input.method === "GET" ? "" : await input.text();
    const body = text ? JSON.parse(text) : undefined;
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
          <Route path="/programs" element={<ProgramList />} />
          <Route path="/programs/:id" element={<ProgramDetail />} />
        </Routes>
      </MemoryRouter>
    </LabelsProvider>,
  );

const LIST = {
  groups: [
    { region: "地区甲", schools: [{ school_name: "学校甲", programs: [
      { id: "p1", program_name: "项目甲", season: "2027-09", next_deadline: "2027-01-15", all_closed: false, pending: 2 },
      { id: "p2", program_name: "项目乙", season: "2027-09", next_deadline: null, all_closed: true, pending: 0 },
    ] }] },
    { region: "地区乙", schools: [{ school_name: "学校乙", programs: [
      { id: "p3", program_name: "项目丙", season: null, next_deadline: null, all_closed: false, pending: 0 },
    ] }] },
  ],
  actions: { "act.apply.request_resync": { ok: true } },
};

test("progress of a resync shows only while one is running, and searching asks the backend with the same rules as the assistant", async () => {
  const named = { ...LIST, groups: [{ region: "地区甲", schools: [{ school_name: "学校甲", programs: [
    { ...LIST.groups[0].schools[0].programs[0], program_name_en: "Data Science" }, LIST.groups[0].schools[0].programs[1]] }] }] };
  const found = { ...named, groups: [{ region: "地区甲", schools: [{ school_name: "学校甲", programs: named.groups[0].schools[0].programs.slice(0, 1) }] }] };
  vi.stubGlobal("fetch", async (r: Request) => new Response(JSON.stringify(r.url.includes("/sync") ? null : new URL(r.url).searchParams.get("name") === "data" ? found : named), { status: 200, headers: { "content-type": "application/json" } }));
  page("/programs");
  await screen.findByRole("link", { name: "项目甲" });
  expect(screen.queryByTestId("sync-running")).toBeNull();
  await userEvent.type(screen.getByPlaceholderText("搜索学校或项目"), "data");
  await waitFor(() => expect(screen.queryByRole("link", { name: "项目乙" })).toBeNull());
  expect(screen.getByRole("link", { name: "项目甲" })).toBeTruthy();
});

const SYNC = { started_at: "2027-01-10T03:00:00Z", finished_at: null, running: true, seconds: 150, failures: [],
  schools: [{ school_name: "学校甲", listing: false, total: 4, done: 1, failed: 0, retrying: 1 }, { school_name: "学校乙", listing: true, total: 0, done: 0, failed: 0, retrying: 0 }] };

test("a running sync shows each school's progress whoever started it, and cannot be started twice", async () => {
  serve((_, path) => [200, path === "/api/programs/sync" ? SYNC : { ...LIST, groups: [] }]);
  page("/programs");
  const panel = await screen.findByTestId("sync-running");
  expect(panel.textContent).toContain("已用 3 分钟");
  expect(panel.textContent).toContain("1 / 4 个项目，1 个稍后自动再试");
  expect(panel.textContent).toContain("学校乙正在读取项目列表");
  const buttons = screen.getAllByRole("button").filter((b) => (b as HTMLButtonElement).disabled);
  expect(buttons).toHaveLength(1);
});

test("what a finished sync could not get is named with its reason and can be retried", async () => {
  serve((method, path) => [200, method === "GET" && path === "/api/programs/sync" ? { ...SYNC, running: false, finished_at: "2027-01-10T03:08:00Z",
    failures: [{ task: "t1", school_name: "学校甲", program_name: "项目丙", reason: "官网打不开" }] } : LIST]);
  page("/programs");
  expect((await screen.findByTestId("sync-failed")).textContent).toContain("学校甲 · 项目丙：官网打不开");
  await userEvent.click(screen.getByRole("button", { name: "重试这些" }));
  await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/api/tasks/t1/retry")).toBe(true));
});

test("programs of a school are grouped by college, and a college can be picked on the left", async () => {
  const [a, b] = LIST.groups[0].schools[0].programs;
  serve((_, path) => [200, path === "/api/programs/sync" ? null : { ...LIST, groups: [{ region: "地区甲", schools: [{ school_name: "学校甲", programs: [
    { ...a, college: "学院甲" }, { ...b, college: "学院乙" }, { ...a, id: "p9", program_name: "项目丁", college: null }] }] }] }]);
  page("/programs");
  const list = within(await screen.findByTestId("programs"));
  expect(list.getAllByRole("row").slice(1).map((r) => r.textContent!.slice(0, 3))).toEqual(["学院甲", "项目甲", "学院乙", "项目乙", "没写学", "项目丁"]);
  await userEvent.click(screen.getByRole("button", { name: /学校甲/ }));
  await userEvent.click(screen.getByRole("button", { name: /学院乙/ }));
  expect(list.queryByRole("link", { name: "项目甲" })).toBeNull();
  expect(list.getByRole("link", { name: "项目乙" })).toBeTruthy();
});

test("the overview of a program shows its English name", async () => {
  serve((_, path) => [200, path === "/api/programs" ? LIST : { ...DETAIL, program_name_en: "Science of X" }]);
  page("/programs/p1");
  expect(await screen.findByText("Science of X")).toBeTruthy();
});

test("list groups programs by region and school and links each to its detail", async () => {
  serve((_, path) => [200, path === "/api/programs/sync" ? null : LIST]);
  page("/programs");
  const list = within(await screen.findByTestId("programs"));
  const school = list.getByText("学校甲");
  expect(list.getByText(/地区甲/)).toBeTruthy();
  expect(list.getByText(/地区乙/)).toBeTruthy();
  expect(screen.getByRole("link", { name: "项目甲" }).getAttribute("href")).toBe("/programs/p1");
  const row = screen.getByRole("link", { name: "项目甲" }).closest("tr")!;
  expect(within(row).getByText("2")).toBeTruthy(); // 待核对项数
  expect(within(row).getByText("2027-01-15")).toBeTruthy();
  expect(school).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: /学校乙/ })); // 左栏按学校筛选
  expect(screen.queryByRole("link", { name: "项目甲" })).toBeNull();
  expect(screen.getByRole("link", { name: "项目丙" })).toBeTruthy();
});

const DETAIL = {
  id: "p1", program_name: "项目甲", school_name: "学校甲", region: "地区甲", program_page: [], streams: [""],
  requirements: [{
    id: "r1", season: "2027-09", stream: "", obtained_by: "rule_parsed", ps_word_limit: 500, ps_char_limit: null,
    materials: [], rounds: [], sources: [], changes: [], manual_corrections: [],
    pending: [{ id: "x1", item: "ps_char_limit", reason: "页面改版", cause: "unreadable", source_page: null, found_at: "2026-12-20T00:00:00Z",
                actions: { "act.apply.verify_requirement_item": { ok: true } } }],
    conflicts: [],
    actions: { "act.apply.record_manual_correction": { ok: true }, "act.apply.verify_ai_requirement": { ok: false, kind: "precondition" } },
  }],
};

test("detail labels each requirement item with the model's member name", async () => {
  serve((_, path) => [200, path === "/api/programs" ? LIST : DETAIL]);
  page("/programs/p1");
  expect(await screen.findAllByText("词数甲")).toBeTruthy();
  expect(screen.getByText("规则甲解析")).toBeTruthy();
  expect(screen.getAllByText("字符数甲").length).toBeGreaterThan(0); // 待核对项的要求项也取名称
});

test("manual correction sends the item and value, and a rejection shows the rule's name", async () => {
  serve((method, path) => (method === "GET" ? [200, path === "/api/programs" ? LIST : DETAIL]
    : [422, { kind: "constraint", activity_id: "act.apply.record_manual_correction", rule_id: "rule.apply.correction_needs_value" }]));
  page("/programs/p1");
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: /修正甲/ }));
  await user.type(screen.getByLabelText("值"), "600");
  await user.click(screen.getByRole("button", { name: /保\s*存/ }));
  expect(await screen.findByText("规则甲")).toBeTruthy();
  const post = calls.find((c) => c.method === "POST")!;
  expect(post.path).toBe("/api/requirements/r1/manual-corrections");
  expect(post.body).toEqual({ item: "ps_word_limit", value: 600 });
});

test("a limit the application system does not have is recorded as no limit", async () => {
  serve((_, path) => [200, path === "/api/programs" ? LIST : DETAIL]);
  page("/programs/p1");
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: /修正甲/ }));
  await user.click(screen.getByLabelText("网申系统没有限制"));
  await user.click(screen.getByRole("button", { name: /保\s*存/ }));
  await waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toEqual({ item: "ps_word_limit", value: "没有限制" }));
});

test("an item with fixed values is verified by choosing one of them, not by typing", async () => {
  const req = DETAIL.requirements[0];
  const pending = [{ ...req.pending[0], item: "ps_limit_certainty" }];
  serve((_, path) => [200, path === "/api/programs" ? LIST : { ...DETAIL, requirements: [{ ...req, pending }] }]);
  page("/programs/p1");
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: /核对甲/ }));
  await user.click(screen.getByLabelText("更正"));
  await user.click(screen.getByLabelText("核实后的值"));
  await user.click(await screen.findByText("查明甲"));
  await user.type(screen.getByLabelText("官网依据"), "官网页面甲");
  await user.click(screen.getByRole("button", { name: /保\s*存/ }));
  await waitFor(() => expect(calls.find((c) => c.method === "POST")?.body)
    .toEqual({ item: "ps_limit_certainty", mode: "更正", value: "found", page: "官网页面甲" }));
});

test("items waiting for the same reason on the same page say so once and are still checked one by one", async () => {
  const req = DETAIL.requirements[0];
  const same = { ...req.pending[0], reason: "页面打不开", source_page: "/example/ps", actions: { "act.apply.verify_requirement_item": { ok: true } } };
  const pending = [{ ...same, id: "x1", item: "ps_word_limit" }, { ...same, id: "x2", item: "ps_char_limit" }, { ...same, id: "x3", item: "ps_limit_certainty", reason: "没写" }];
  serve((_, path) => [200, path === "/api/programs" ? LIST : { ...DETAIL, requirements: [{ ...req, pending }] }]);
  page("/programs/p1");
  expect(await screen.findAllByText("页面打不开")).toHaveLength(1);
  expect(screen.getAllByRole("button", { name: "核对甲" })).toHaveLength(3);
});

test("pending items show when they were found and their source page; a kept value says it was not verified this time", async () => {
  const req = DETAIL.requirements[0];
  const pending = [{ ...req.pending[0], item: "ps_word_limit", source_page: "/example/p" }];
  serve((_, path) => [200, path === "/api/programs" ? LIST : { ...DETAIL, requirements: [{ ...req, pending }] }]);
  page("/programs/p1");
  const item = within((await screen.findByText(/页面改版/)).closest(".pending-group") as HTMLElement);
  expect(item.getByText(/2026-12-20/)).toBeTruthy();
  expect(item.getByRole("link", { name: "来源页面" }).getAttribute("href")).toBe("/example/p");
  expect(screen.getAllByText("本次未核实")).toHaveLength(1);
});

test("materials and structured minimum conditions show their source too", async () => {
  const req = DETAIL.requirements[0];
  const src = (item: string) => ({ item, source_page: `/example/${item}`, verified_at: "2026-12-01" });
  serve((_, path) => [200, path === "/api/programs" ? LIST : { ...DETAIL, requirements: [{ ...req,
    sources: [src("materials"), src("min_conditions")], min_conditions: [{ score_item: "总分", min_value: 6.5 }] }] }]);
  page("/programs/p1");
  expect(await screen.findByText(/总分.*6\.5/)).toBeTruthy();
  expect(screen.getAllByRole("link", { name: "出处" }).map((a) => a.getAttribute("href")))
    .toEqual(["/example/min_conditions", "/example/materials"]);
});

test("a value from the school-wide page says so, what the site leaves out is told apart from what was not read", async () => {
  const req = DETAIL.requirements[0];
  const named: Labels = { ...labels, members: { ...labels.members,
    [`${REQ}/application_fee`]: { name: "申请费甲" }, [`${REQ}/credits`]: { name: "学分甲", when_empty: "官网没写甲" }, [`${REQ}/tuition_fee`]: { name: "学费甲", when_empty: "官网没写甲" },
    "obj.apply.requirement_item_source/source_scope": { values: { school: "全校甲" } } } };
  const src = (item: string, source_scope: string) => ({ item, source_page: `/example/${item}`, source_scope, verified_at: "2026-12-22" });
  serve((_, path) => [200, path === "/api/programs" ? LIST : { ...DETAIL, requirements: [{ ...req, application_fee: "HK$1", credits: null, tuition_fee: null,
    sources: [src("application_fee", "school"), src("credits", "programme")],
    materials: [{ material: "推荐信甲", category: "other", necessity: "required", copies: 2, note: null }],
    documents: [{ document_name: "文书甲", necessity: "required", points: "要点甲", length_limit: "500 词", format: null, submission: null }],
    language_scores: [{ exam: "IELTS", min_score: "6.0 起", validity: null, not_accepted: null }] }] }]);
  render(<LabelsProvider value={named}><MemoryRouter initialEntries={["/programs/p1"]}><Routes><Route path="/programs/:id" element={<ProgramDetail />} /></Routes></MemoryRouter></LabelsProvider>);
  const cell = async (name: string) => (await screen.findByText(name)).closest("tr")!;
  expect((await cell("申请费甲")).textContent).toContain("全校甲");
  expect((await cell("学分甲")).textContent).toContain("官网没写甲");
  expect((await cell("学费甲")).textContent).toContain("还没取得");
  expect(screen.getByText(/推荐信甲 × 2/)).toBeTruthy();
  expect(screen.getByText("要点甲")).toBeTruthy();
  expect(screen.getByText("6.0 起")).toBeTruthy();
});

test("an item says which applicants it is for, beside the site's own words", async () => {
  const req = DETAIL.requirements[0];
  const named: Labels = { ...labels, members: { ...labels.members, [`${REQ}/tuition_fee`]: { name: "学费甲" }, [`${REQ}/application_fee`]: { name: "申请费甲" }, [`${REQ}/credits`]: { name: "学分甲" },
    "obj.apply.application_round/applicant_scope": { name: "适用甲", values: { local: "本地甲", non_local: "非本地甲" } } } };
  serve((_, path) => [200, path === "/api/programs" ? LIST : { ...DETAIL, requirements: [{ ...req, tuition_fee: "原文甲", application_fee: "HK$3", credits: "24",
    by_applicant: [{ item: "tuition_fee", applicant_scope: "local", content: "HK$1" }, { item: "tuition_fee", applicant_scope: "non_local", content: "HK$2" },
      { item: "application_fee", applicant_scope: null, content: null }] }] }]);
  render(<LabelsProvider value={named}><MemoryRouter initialEntries={["/programs/p1"]}><Routes><Route path="/programs/:id" element={<ProgramDetail />} /></Routes></MemoryRouter></LabelsProvider>);
  const cell = async (name: string) => (await screen.findByText(name)).closest("tr")!.textContent;
  expect(await cell("学费甲")).toMatch(/本地甲HK\$1非本地甲HK\$2原文甲/);
  expect(await cell("申请费甲")).toMatch(/不限HK\$3/);
  expect(await cell("学分甲")).not.toContain("不限");
});

test("an item waiting to be checked never reads as if the site had no limit", async () => {
  const req = DETAIL.requirements[0];
  const named: Labels = { ...labels, members: { ...labels.members, [`${REQ}/ps_word_limit`]: { name: "词数甲", when_empty: "没有上限甲" } } };
  const pending = [{ id: "x1", item: "ps_word_limit", reason: "原因甲", source_page: null, found_at: "2026-12-22", actions: {} }];
  serve((_, path) => [200, path === "/api/programs" ? LIST : { ...DETAIL, requirements: [{ ...req, ps_word_limit: null, pending }] }]);
  render(<LabelsProvider value={named}><MemoryRouter initialEntries={["/programs/p1"]}><Routes><Route path="/programs/:id" element={<ProgramDetail />} /></Routes></MemoryRouter></LabelsProvider>);
  const row = (await screen.findAllByText("词数甲")).map((x) => x.closest("tr")).find(Boolean)!;
  expect(row.textContent).toContain("还没取得");
  expect(row.textContent).not.toContain("没有上限甲");
});

test("the side list keeps to programs of the same college", async () => {
  const [a, b] = LIST.groups[0].schools[0].programs;
  const list = (own: string | null) => ({ ...LIST, groups: [{ region: "地区甲", schools: [{ school_name: "学校甲", programs: [
    { ...a, college: own }, { ...b, college: own }, { ...a, id: "p9", program_name: "项目丁", college: "学院乙" }] }] }] });
  serve((_, path) => [200, path === "/api/programs" ? list("学院甲") : DETAIL]);
  page("/programs/p1");
  const card = (await screen.findByText("同一学院的其他项目")).closest<HTMLElement>(".ant-card")!;
  expect(within(card).getAllByRole("link").map((x) => x.textContent)).toEqual(["项目乙"]);
});

test("an AI-extracted requirement shows the quote beside the value and is verified as a whole", async () => {
  const q = { ...DETAIL.requirements[0], obtained_by: "ai_unverified", ps_word_limit: 500, tuition_fee: null, pending: [],
    sources: [{ item: "ps_word_limit", source_page: "/example/p", source_scope: "programme", quote: "at most 500 words", verified_at: null }],
    actions: { "act.apply.record_manual_correction": { ok: true }, "act.apply.verify_ai_requirement": { ok: true } } };
  serve((method, path) => (method === "POST" ? [200, {}] : [200, path === "/api/programs" ? LIST : { ...DETAIL, requirements: [q] }]));
  page("/programs/p1");
  expect(await screen.findByText("at most 500 words")).toBeTruthy();
  expect(screen.getByText(/尚未核实/)).toBeTruthy();
  expect(screen.getAllByText("AI 没找到，以官网为准").length).toBeGreaterThan(0);
  expect(screen.queryByText("官网没写")).toBeNull();
  await userEvent.setup().click(screen.getByRole("button", { name: "核对完成" }));
  await waitFor(() => expect(calls.find((c) => c.method === "POST")).toMatchObject({ path: "/api/requirements/r1/verify", body: { fixes: {} } }));
});

test("the courses to take before entry are shown right below the entrance requirements", async () => {
  const q = { ...DETAIL.requirements[0], min_requirements: "非商科须修预备课", pre_entry_courses: "三门预备课" };
  serve((_, path) => [200, path === "/api/programs" ? LIST : { ...DETAIL, requirements: [q] }]);
  page("/programs/p1");
  const row = (await screen.findByText("非商科须修预备课")).closest("tr")!;
  expect(within(row.nextElementSibling as HTMLElement).getByText("三门预备课")).toBeTruthy();
});

test("the school's general entrance requirements are shown below the programme's own, and only when there are any", async () => {
  const q = { ...DETAIL.requirements[0], min_requirements: "计算机学位", general_requirements: "认可的学士学位" };
  serve((_, path) => [200, path === "/api/programs" ? LIST : { ...DETAIL, requirements: [q] }]);
  page("/programs/p1");
  const row = (await screen.findByText("计算机学位")).closest("tr")!;
  expect(within(row.nextElementSibling as HTMLElement).getByText("认可的学士学位")).toBeTruthy();
});

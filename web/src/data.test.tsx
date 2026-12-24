// 数据层（工单 29）：提交、通知、重新连接后重新查询；刷新不覆盖正在填写的内容；出错时保留已显示的数据；登录失效回到登录页。
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { App } from "./App";
import { post } from "./api";
import { useChanges, useGet } from "./data";
import { LabelsProvider } from "./model/labels";
import { PsDocument } from "./pages/PsDocument";
import { ProgramList } from "./pages/ProgramList";
import { FakeEventSource } from "./test-setup";

let replies: Record<string, [number, unknown]> = {};
let asked: string[] = [];
beforeEach(() => {
  replies = {}; asked = [];
  vi.stubGlobal("fetch", async (input: Request | string) => {
    const r = typeof input === "string" ? new Request(new URL(input, window.location.origin)) : input;
    const path = new URL(r.url).pathname;
    asked.push(`${r.method} ${path}`);
    const [status, body] = replies[path] ?? [200, {}];
    return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
  });
});
const change = () => act(() => { FakeEventSource.last!.dispatchEvent(new Event("change")); });
const soon = { timeout: 4000 };

function Shown() {
  useChanges();
  const x = useGet<{ n: number }>("/api/x");
  return <p>{x === undefined ? "取数中" : x === null ? "没有" : `值 ${x.n}`}</p>;
}

test("a submission, a notice and a new connection each bring the latest data", async () => {
  replies["/api/x"] = [200, { n: 1 }];
  render(<Shown />);
  await screen.findByText("值 1");
  replies["/api/x"] = [200, { n: 2 }];
  await act(() => post("/api/do"));
  await screen.findByText("值 2");
  replies["/api/x"] = [200, { n: 3 }];
  change();
  await screen.findByText("值 3", {}, soon);
  act(() => FakeEventSource.last!.onopen!());  // 第一次连上：不用重查
  replies["/api/x"] = [200, { n: 4 }];
  act(() => FakeEventSource.last!.onopen!());  // 断开后又连上
  await screen.findByText("值 4", {}, soon);
}, 10_000);

test("many notices in a row are answered with one query", async () => {
  replies["/api/x"] = [200, { n: 1 }];
  render(<Shown />);
  await screen.findByText("值 1");
  asked = [];
  for (let i = 0; i < 20; i++) change();
  await waitFor(() => expect(asked).toEqual(["GET /api/x"]), soon);
});

test("a server error keeps what is on the screen", async () => {
  replies["/api/x"] = [200, { n: 1 }];
  render(<Shown />);
  await screen.findByText("值 1");
  replies["/api/x"] = [500, {}];
  asked = [];
  change();
  await waitFor(() => expect(asked.length).toBe(1), soon);
  screen.getByText("值 1");
});

test("an expired session leads back to the login page", async () => {
  replies["/api/me"] = [200, { user_id: "u", login: "gu", roles: ["consultant"], permissions: ["workspace:read", "application:read"] }];
  replies["/api/active-applications"] = [200, { applications: [] }];
  replies["/api/workbench-items"] = [200, { items: [], missing_sources: [] }];
  replies["/api/projection/labels"] = [200, { elements: {}, members: {} }];
  render(<App />);
  await screen.findByText("gu");
  replies = Object.fromEntries(["/api/me", "/api/active-applications", "/api/workbench-items", "/api/projection/labels"].map((p) => [p, [401, {}]]));
  change();
  await screen.findByRole("button", { name: /登\s*录/ }, soon);
});

const V = { id: "v1", version_no: 1, origin: "student_edit", language: "en", status: "check_passed", word_count: 3, char_count: 9, student_reviewed_on: null,
  created_at: "2027-01-01T00:00:00Z", is_current: true, actions: {} };
test("a draft uploaded in another window shows up without losing the text being typed here", async () => {
  replies["/api/applications/a/ps"] = [200, { document: null, next: null, versions: [], actions: {} }];
  replies["/api/ps-versions/v1"] = [200, { ...V, body: "另一个窗口的稿", answers: [], over_limit: null, file: null }];
  function Page() { useChanges(); return <PsDocument />; }
  render(<LabelsProvider value={{ elements: {}, members: {} }}><MemoryRouter initialEntries={["/applications/a/ps"]}>
    <Routes><Route path="/applications/:id/ps" element={<Page />} /></Routes></MemoryRouter></LabelsProvider>);
  await userEvent.type(await screen.findByLabelText("正文"), "typing here");
  replies["/api/applications/a/ps"] = [200, { document: "d", next: null, versions: [V], actions: {} }];
  change();
  await screen.findByTestId("version-1", {}, soon);
  await screen.findByText("另一个窗口的稿");
  expect((screen.getByLabelText("正文") as HTMLTextAreaElement).value).toBe("typing here");
});

test("filters are kept in the address", async () => {
  const p = (id: string, name: string) => ({ id, program_name: name, season: null, next_deadline: null, all_closed: false, pending: 0 });
  replies["/api/programs"] = [200, { actions: {}, groups: [{ region: "某地", schools: [{ school_name: "甲校", programs: [p("1", "一号")] }, { school_name: "乙校", programs: [p("2", "二号")] }] }] }];
  replies["/api/programs/sync"] = [200, null];
  function Where() { return <output>{decodeURIComponent(useLocation().search)}</output>; }
  render(<LabelsProvider value={{ elements: {}, members: {} }}><MemoryRouter initialEntries={["/programs?school=甲校&region=某地"]}><ProgramList /><Where /></MemoryRouter></LabelsProvider>);
  await screen.findByText("一号");
  expect(screen.queryByText("二号")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: /乙校/ }));
  await screen.findByText("二号");
  expect(screen.queryByText("一号")).toBeNull();
  expect(screen.getByRole("status").textContent).toContain("school=乙校");
});

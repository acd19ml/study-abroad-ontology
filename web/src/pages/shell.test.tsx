// 页面外壳：测试环境有标识，生产环境没有（Q-296）
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, test, vi } from "vitest";
import { Shell } from "./Shell";

const show = (environment: string | null) => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 200, headers: { "content-type": "application/json" } })));
  return render(<MemoryRouter><Shell me={{ user_id: "u", login: "owner", roles: ["operator"], permissions: ["run:read"], environment }} logout={() => {}} /></MemoryRouter>);
};

test("only the test environment is labelled", () => {
  const { unmount } = show("test");
  expect(screen.getByText(/测试环境/)).toBeTruthy();
  unmount();
  show("production");
  expect(screen.queryByText(/测试环境/)).toBeNull();
});

const WORK = ["workspace:read", "program:read", "student:read", "application:read", "ps:read", "conversation:use"];
const open = (path: string, permissions: string[]) => {
  const asked: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (r: Request) => { asked.push(new URL(r.url).pathname); return new Response("{}", { status: 200, headers: { "content-type": "application/json" } }); }));
  vi.stubGlobal("EventSource", class { close() {} addEventListener() {} });
  return { asked, ...render(<MemoryRouter initialEntries={[path]}><Shell me={{ user_id: "u", login: "x", roles: [], permissions }} logout={() => {}} /></MemoryRouter>) };
};

test("the menu follows the permissions, not the names of the roles", () => {
  for (const [permissions, work, ops] of [[[...WORK, "run:read"], true, true], [WORK, true, false], [["run:read"], false, true], [["student:read"], false, false]] as const) {
    const { unmount } = open("/observe", [...permissions]);
    expect([!!screen.queryByRole("link", { name: /项目知识库/ }), !!screen.queryByRole("link", { name: /观测台/ })]).toEqual([work, ops]);
    unmount();
  }
});

test("a page without its permission says so, stays at the address and asks for no data", async () => {
  const { asked } = open("/students/s1", ["run:read"]);
  expect(await screen.findByText("没有权限")).toBeTruthy();
  expect(asked.filter((p) => p.includes("students"))).toEqual([]);
});

test("the home address leads to the first page the account may open", async () => {
  const { asked } = open("/", ["run:read"]);
  await waitFor(() => expect(asked).toContain("/api/runs"));
});

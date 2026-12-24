// 页面外壳：测试环境有标识，生产环境没有（Q-296）
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, test, vi } from "vitest";
import { Shell } from "./Shell";

const show = (environment: string | null) => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 200, headers: { "content-type": "application/json" } })));
  return render(<MemoryRouter><Shell me={{ user_id: "u", login: "owner", roles: ["operator"], environment }} logout={() => {}} /></MemoryRouter>);
};

test("only the test environment is labelled", () => {
  const { unmount } = show("test");
  expect(screen.getByText(/测试环境/)).toBeTruthy();
  unmount();
  show("production");
  expect(screen.queryByText(/测试环境/)).toBeNull();
});

test("an account with both roles gets both groups, each role alone gets its own", () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 200, headers: { "content-type": "application/json" } })));
  vi.stubGlobal("EventSource", class { close() {} addEventListener() {} });
  for (const [roles, work, ops] of [[["consultant", "operator"], true, true], [["consultant"], true, false], [["operator"], false, true]] as const) {
    const { unmount } = render(<MemoryRouter initialEntries={["/nowhere"]}><Shell me={{ user_id: "u", login: "x", roles: [...roles] }} logout={() => {}} /></MemoryRouter>);
    expect([!!screen.queryByRole("link", { name: /项目知识库/ }), !!screen.queryByRole("link", { name: /观测台/ })]).toEqual([work, ops]);
    unmount();
  }
});

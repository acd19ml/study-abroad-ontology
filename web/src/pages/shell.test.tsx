// 页面外壳：测试环境有标识，生产环境没有（Q-296）
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, test, vi } from "vitest";
import { Shell } from "./Shell";

const show = (environment: string | null) => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 200, headers: { "content-type": "application/json" } })));
  return render(<MemoryRouter><Shell me={{ user_id: "u", login: "owner", role: "operator", environment }} logout={() => {}} /></MemoryRouter>);
};

test("only the test environment is labelled", () => {
  const { unmount } = show("test");
  expect(screen.getByText(/测试环境/)).toBeTruthy();
  unmount();
  show("production");
  expect(screen.queryByText(/测试环境/)).toBeNull();
});

// 官网问题（US-0402-AC8）：按处理的人分组，同一原因一行，点开看涉及的项目。
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { expect, test, vi } from "vitest";
import { LabelsProvider } from "../model/labels";
import { SiteIssues } from "./SiteIssues";

test("each cause is one row under whoever handles it, and opens into its programmes", async () => {
  const cause = (more: object) => ({ school_name: "某大学", items: ["rounds", "materials"], found_at: "2026-12-20T00:00:00Z", page: null, programs: [], ...more });
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ causes: [
    cause({ cause: "unreadable", reason: "暂时取不到", programs: [{ id: "p1", program_name: "甲项目", page: "about:a" }, { id: "p2", program_name: "乙项目", page: null }] }),
    cause({ cause: "not_modeled", reason: "按页数写篇幅", page: "about:all", programs: [{ id: "p1", program_name: "甲项目", page: "about:all" }] })] }), { headers: { "content-type": "application/json" } }));
  render(<LabelsProvider value={{ elements: { "obj.apply.application_round": { name: "批次甲" }, "obj.apply.requirement_material": { name: "材料甲" } } as never, members: {} }}><MemoryRouter><SiteIssues /></MemoryRouter></LabelsProvider>);
  const row = (await screen.findByText("暂时取不到")).closest("tr")!;
  expect(row.textContent).toContain("批次甲、材料甲");
  expect(row.closest(".ant-card")!.textContent).toContain("由后台维护人员处理");
  await userEvent.click(within(row).getByText("2 个项目"));
  expect((await screen.findByRole("link", { name: "甲项目" })).getAttribute("href")).toBe("about:a");
  const other = screen.getByText(/按页数写篇幅/).closest("tr")!;
  expect(within(other).getByRole("link", { name: "来源页面" }).getAttribute("href")).toBe("about:all");
  expect(other.closest(".ant-card")!.textContent).toContain("由模型负责人处理");
});

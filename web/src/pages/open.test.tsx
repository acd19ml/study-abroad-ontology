// 从对话打开对象的页面（工单 18）：类型可以是名称或编号；没有自己页面的，到最近的那个。
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { LabelsProvider } from "../model/labels";
import { Open } from "./Open";

const Where = () => <p>{useLocation().pathname}</p>;
const show = (query: string, home: unknown) => {
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify(home), { status: home ? 200 : 404 }));
  render(<LabelsProvider value={{ elements: { "obj.apply.ps_version": { name: "稿件甲" }, "act.x": { name: "稿件甲" } }, members: {} }}>
    <MemoryRouter initialEntries={[`/open?${query}`]}><Routes><Route path="/open" element={<Open />} /><Route path="*" element={<Where />} /></Routes></MemoryRouter>
  </LabelsProvider>);
};

test("a draft version, given by its name, opens the draft page of its application", async () => {
  show("type=稿件甲&id=v1", { 类型: "obj.apply.application", id: "a1" });
  expect(await screen.findByText("/applications/a1/ps")).toBeTruthy();
});

test("a background fact opens the background tab of its student", async () => {
  show("type=obj.apply.background_fact&id=f1", { 类型: "obj.apply.student", id: "s1" });
  expect(await screen.findByText("/students/s1/background")).toBeTruthy();
});

test("an object without a page says so", async () => {
  show("type=obj.apply.school&id=x", null);
  expect(await screen.findByText(/没有找到对应的页面/)).toBeTruthy();
});

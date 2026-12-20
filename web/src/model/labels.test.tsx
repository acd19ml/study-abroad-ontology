import { render, screen } from "@testing-library/react";
import { ElementName, LabelsProvider, MemberLabel, MemberValue, type Labels } from "./labels";

// 假的名称表：不含业务内容，验证组件只按类别和编号取名称
const fake: Labels = {
  elements: { "rule.t.r": { name: "规则甲", description: "甲的说明" } },
  members: {
    "obj.t.o/color": { name: "颜色甲", meaning: "颜色的含义", values: { red: "红甲" } },
    "obj.t.o/note": { name: "备注甲", when_empty: "未填写甲" },
  },
};

const wrap = (ui: React.ReactNode) => render(<LabelsProvider value={fake}>{ui}</LabelsProvider>);

test("member label and value names come from the labels, not the component", () => {
  wrap(<><MemberLabel object="obj.t.o" member="color" /><MemberValue object="obj.t.o" member="color" value="red" /></>);
  expect(screen.getByText("颜色甲")).toBeTruthy();
  expect(screen.getByText("红甲")).toBeTruthy();
});

test("empty value shows the model's when-empty text", () => {
  wrap(<MemberValue object="obj.t.o" member="note" value={null} />);
  expect(screen.getByText("未填写甲")).toBeTruthy();
});

test("unknown keys fall back to the raw key so gaps are visible", () => {
  wrap(<><MemberLabel object="obj.t.o" member="missing" /><ElementName id="rule.t.none" /></>);
  expect(screen.getByText("missing")).toBeTruthy();
  expect(screen.getByText("rule.t.none")).toBeTruthy();
});

test("element name for rules and activities", () => {
  wrap(<ElementName id="rule.t.r" />);
  expect(screen.getByText("规则甲")).toBeTruthy();
});

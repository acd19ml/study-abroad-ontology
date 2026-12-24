// 没有权限的按钮不显示，条件不满足的置灰（auth.md 3.5）
import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { PermissionsProvider } from "../me";
import { ActivityButton, activityItem } from "./actions";

const ID = "act.t.seal";
const show = (mine: string[], actions?: Parameters<typeof ActivityButton>[0]["actions"]) =>
  render(<PermissionsProvider value={mine}><ActivityButton id={ID} actions={actions}>封</ActivityButton></PermissionsProvider>);

test("a button is hidden without the permission and greyed when a condition fails", () => {
  const a = show(["box:read"]);
  expect(screen.queryByRole("button")).toBeNull();
  a.unmount();
  const b = show(["box:seal"], { [ID]: { ok: false, kind: "permission" } });
  expect(screen.queryByRole("button")).toBeNull();
  b.unmount();
  show(["box:seal"], { [ID]: { ok: false, kind: "precondition" } });
  expect((screen.getByRole("button") as HTMLButtonElement).disabled).toBe(true);
});

test("a menu entry is left out without the permission", () => {
  expect(activityItem(ID, { [ID]: { ok: false, kind: "permission" } }, () => {})).toBeNull();
  expect(activityItem(ID, { [ID]: { ok: false, kind: "precondition" } }, () => {})?.disabled).toBe(true);
});

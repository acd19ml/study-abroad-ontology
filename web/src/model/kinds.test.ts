import { expect, test } from "vitest";
import { columnOf, kindStyle } from "./kinds";

test("a permission point looks and sits like a system role, under its present name and the one older runs saved", () => {
  for (const kind of ["权限点", "权限"]) {
    expect(kindStyle(kind)).toEqual(kindStyle("系统角色"));
    expect(columnOf(kind)).toBe(columnOf("系统角色"));
  }
});

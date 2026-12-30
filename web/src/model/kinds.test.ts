import { expect, test } from "vitest";
import { columnOf, kindStyle } from "./kinds";

test("a permission point looks and sits like a system role, under its present name and the one older runs saved", () => {
  for (const kind of ["权限点", "权限"]) {
    expect(kindStyle(kind)).toEqual(kindStyle("系统角色"));
    expect(columnOf(kind)).toBe(columnOf("系统角色"));
  }
});

test("a business scope looks and sits like a value stream, under its present name and the one older runs saved", () => {
  for (const kind of ["业务范围", "限界上下文"]) {
    expect(kindStyle(kind)).toEqual(kindStyle("价值流"));
    expect(columnOf(kind)).toBe(columnOf("价值流"));
  }
});

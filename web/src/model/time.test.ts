import { localDay } from "./time";

test("a moment gives the local day, a plain date stays as it is", () => {
  const late = new Date(2026, 11, 22, 0, 30); // 当地 22 日凌晨，东八区时 UTC 还是 21 日
  expect(localDay(late.toISOString())).toBe("2026-12-22");
  expect(localDay("2026-12-22")).toBe("2026-12-22");
  expect(localDay(null)).toBe("—");
});

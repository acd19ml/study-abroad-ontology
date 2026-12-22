/** 时刻按浏览器所在时区显示（接口给的是 UTC）。 */
export const localTime = (t: string) => new Date(t).toLocaleString("zh-CN", { dateStyle: "medium", timeStyle: "short" });

/** 日期；给的是时刻时按浏览器所在时区取当天，不取 UTC 的日期。 */
export const localDay = (t?: string | null) => (!t ? "—" : t.includes("T") ? new Date(t).toLocaleDateString("sv-SE") : t.slice(0, 10));

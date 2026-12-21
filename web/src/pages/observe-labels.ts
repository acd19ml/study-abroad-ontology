// 观测台的显示名（运行类别、状态）。
export const KIND: Record<string, string> = { ask: "问 AI", activity: "业务活动", file_parse: "文件解析", ai_activity: "后台 AI" };
export const STATUS: Record<string, [string, string]> = {
  completed: ["已完成", "success"], stopped: ["已停止", "default"], failed: ["失败", "error"],
  ok: ["成功", "success"], rejected: ["被拦下", "warning"], error: ["失败", "error"],
};
export const yuan = (v?: number | null) => (v == null ? "—" : `¥${v.toFixed(4)}`);
export const when = (v?: string | null) => (v ? new Date(v).toLocaleString("zh-CN", { hour12: false }) : "—");

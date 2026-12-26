// 观测台的显示名：运行类别、状态、执行者、触发方式、大模型任务、解析步骤。没有登记的原样显示。
export const KIND: Record<string, string> = { ask: "问 AI", activity: "业务活动", file_parse: "文件解析", ai_activity: "后台 AI", compaction: "上下文压缩", attribution: "起草归因" };
export const STATUS: Record<string, [string, string]> = {
  generating: ["生成中", "processing"], completed: ["已完成", "success"], stopped: ["已停止", "default"], failed: ["失败", "error"],
  ok: ["成功", "success"], rejected: ["被拦下", "warning"], error: ["失败", "error"],
};
export const TASK: Record<string, string> = { ask_ai: "问 AI", extract_requirement: "提取项目要求", extract_facts: "提取背景事实", vision_parse: "看图读文件", draft_attribution: "起草归因和考题" };
export const PARSE_STEP: Record<string, string> = { text_layer: "读取文字层", ocr: "文字识别", vision: "大模型看图", pasted: "人工粘贴" };
export const REFUSED: Record<string, string> = { permission: "没有权限", precondition: "前置条件不满足", missing_info: "缺少信息",
  constraint: "违反规则", not_found: "对象不存在或不在数据范围内", input: "输入不合要求" };
const ACTOR: Record<string, string> = { consultant: "顾问", operator: "运营", supervisor: "主管", system: "系统" };
const VIA: Record<string, string> = { page: "页面", schedule: "后台任务", policy: "策略触发", recheck: "再问一次" };

export const byWhom = (actor?: string | null, via?: string | null) =>
  [actor && (ACTOR[actor] ?? actor), via && (VIA[via] ?? via)].filter(Boolean).join(" · ") || "系统";
export const yuan = (v?: number | null) => (v == null ? "—" : `¥${v.toFixed(4)}`);
export const when = (v?: string | null) => (v ? new Date(v).toLocaleString("zh-CN", { hour12: false }) : "—");
export const took = (ms?: number | null) => (ms == null ? "—" : ms < 1000 ? `${ms} 毫秒` : `${(ms / 1000).toFixed(1)} 秒`);

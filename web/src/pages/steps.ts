// 申请接下来做什么（后端给代号，GET /active-applications、GET /applications/{id}/ps），工作台和稿件页共用一套说法。
export type Next = { step: string; count?: number };

// 下一步的说法和去处；只是建议，不拦任何操作
export const STEPS: Record<string, [(n?: number) => string, (a: { program_id: string; link: string }) => string]> = {
  fix_limit: [() => "先补充项目要求", (a) => `/programs/${a.program_id}`],
  upload_first: [() => "上传第 1 稿", (a) => `${a.link}/ps`],
  wait_check: [() => "等系统检查", (a) => `${a.link}/ps`],
  upload_shorter: [() => "等学生压缩后上传", (a) => `${a.link}/ps`],
  record_review: [() => "请学生核对，核对后记下", (a) => `${a.link}/ps`],
  record_final: [() => "学生说定稿后记下", (a) => `${a.link}/ps`],
  mark_other_materials: [() => "确认其他材料已定稿", (a) => a.link],
  send_checklist: [() => "发出申请材料清单", (a) => a.link],
  record_confirmations: [(n) => `记录客户确认（还差 ${n} 项）`, (a) => a.link],
  record_submitted: [() => "记录已递交", (a) => a.link],
};

/** 稿件状态的颜色，各页一致。 */
export const STATUS_COLOR: Record<string, string> = { check_failed: "red", check_passed: "green", student_final_confirmed: "green" };

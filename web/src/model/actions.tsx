// 业务活动的按钮与拦截说明（B 类：不写业务内容；docs/ux/conventions.md 第 1 节，Q-138）。
// 能否执行由后端按授权和前置条件给出（接口返回的 actions），页面不另写判断；提交后被拦下时按回执显示规则名称。
import { Alert, Button, Tooltip, type ButtonProps } from "antd";
import { ElementName } from "./labels";

export type Availability = { ok: boolean; kind?: string; failed?: unknown; missing?: unknown };
export type Rejected = { kind?: string; activity_id?: string; rule_id?: string | null; message?: string; detail?: string };

const WHY: Record<string, string> = { permission: "没有权限", precondition: "前置条件不满足", missing_info: "缺少信息" };

/** 业务活动按钮：名称取活动名称；不能执行时置灰并说明原因。 */
export function ActivityButton({ id, actions, ...rest }: { id: string; actions?: Record<string, Availability> } & ButtonProps) {
  const a = actions?.[id];
  const off = a !== undefined && !a.ok;
  const btn = <Button {...rest} disabled={off || rest.disabled}>{rest.children ?? <ElementName id={id} />}</Button>;
  return off ? <Tooltip title={WHY[a.kind ?? ""] ?? a.kind}>{btn}</Tooltip> : btn;
}

/** “更多”菜单里的业务活动：同按钮一样取活动名称，不能执行时置灰并写明原因。 */
export function activityItem(id: string, actions: Record<string, Availability> | undefined, onClick: () => void, danger = false) {
  const a = actions?.[id];
  const off = a !== undefined && !a.ok;
  return { key: id, disabled: off, danger, onClick, label: <><ElementName id={id} />{off && `（${WHY[a.kind ?? ""] ?? a.kind}）`}</> };
}

/** 提交被拦下：显示拦下的规则（或活动）名称和说明。 */
export function RejectionNote({ r }: { r: Rejected | null }) {
  if (!r) return null;
  const id = r.rule_id ?? r.activity_id;
  return (
    <Alert type="error" showIcon style={{ marginTop: 8 }}
      message={id ? <ElementName id={id} /> : "未能执行"}
      description={r.message ?? r.detail ?? WHY[r.kind ?? ""]} />
  );
}

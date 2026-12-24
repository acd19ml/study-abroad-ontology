// 业务活动的按钮与拦截说明（B 类：不写业务内容；docs/ux/conventions.md 第 1 节，Q-138）。
// 没有权限的不显示（auth.md 3.5）；前置条件是否满足由后端给出（接口返回的 actions），页面不另写判断；提交后被拦下时按回执显示规则名称。
import { Alert, Button, Dropdown, Tooltip, type ButtonProps, type MenuProps } from "antd";
import { useMay } from "../me";
import { ElementName } from "./labels";

export type Availability = { ok: boolean; kind?: string; failed?: unknown; missing?: unknown };
export type Rejected = { kind?: string; activity_id?: string; rule_id?: string | null; message?: string; detail?: string };

const WHY: Record<string, string> = { permission: "没有权限", precondition: "前置条件不满足", missing_info: "缺少信息" };

/** 业务活动按钮：名称取活动名称；没有权限不显示，条件不满足时置灰并说明原因。 */
export function ActivityButton({ id, actions, ...rest }: { id: string; actions?: Record<string, Availability> } & ButtonProps) {
  const a = actions?.[id];
  const off = a !== undefined && !a.ok;
  if (!useMay(id) || (off && a.kind === "permission")) return null;
  const btn = <Button {...rest} disabled={off || rest.disabled}>{rest.children ?? <ElementName id={id} />}</Button>;
  return off ? <Tooltip title={WHY[a.kind ?? ""] ?? a.kind}>{btn}</Tooltip> : btn;
}

/** “更多”菜单里的业务活动：同按钮一样；没有权限的为 null，菜单不显示。 */
export function activityItem(id: string, actions: Record<string, Availability> | undefined, onClick: () => void, danger = false) {
  const a = actions?.[id];
  const off = a !== undefined && !a.ok;
  if (off && a.kind === "permission") return null;
  return { key: id, disabled: off, danger, onClick, label: <><ElementName id={id} />{off && `（${WHY[a.kind ?? ""] ?? a.kind}）`}</> };
}

/** “更多”菜单：没有剩下任何一项时不显示。 */
export function MoreMenu({ items, ...rest }: { items: NonNullable<MenuProps["items"]> } & Omit<ButtonProps, "children">) {
  const left = items.filter((x) => x !== null);
  if (!left.length) return null;
  return <Dropdown menu={{ items: left }} trigger={["click"]}><Button {...rest}>更多 ▾</Button></Dropdown>;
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

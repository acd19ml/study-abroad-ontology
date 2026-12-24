// 当前登录的人（GET /api/me）：页面按权限显示，是否允许以后端为准（auth.md 3.5）。
import { createContext, useContext, type ReactNode } from "react";

export type Me = { user_id: string; login: string; roles: string[]; permissions: string[]; environment?: string | null };

const Permissions = createContext<string[] | null>(null);
export const PermissionsProvider = Permissions.Provider;

/** 能不能执行这个业务活动：权限编号的操作部分就是活动编号的最后一段。不在登录后的页面中时不限制。 */
export const useMay = (activity: string) => {
  const mine = useContext(Permissions);
  return mine === null || mine.some((p) => p.split(":")[1] === activity.split(".").pop());
};

/** 有没有某个权限（“资源:操作”）。 */
export const useCan = () => {
  const mine = useContext(Permissions);
  return (permission: string) => mine === null || mine.includes(permission);
};

/** 有权限才显示里面的内容；没有时不加载，也就不请求它的数据。permission：权限编号；activity：业务活动编号。 */
export function Only({ permission, activity, children }: { permission?: string; activity?: string; children: ReactNode }) {
  const can = useCan(), may = useMay(activity ?? "");
  return (permission === undefined || can(permission)) && (activity === undefined || may) ? <>{children}</> : null;
}

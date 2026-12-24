// 当前登录的人（GET /api/me）：页面按权限显示，是否允许以后端为准（auth.md 3.5）。
import { createContext, useContext } from "react";

export type Me = { user_id: string; login: string; roles: string[]; permissions: string[]; environment?: string | null };

const Permissions = createContext<string[] | null>(null);
export const PermissionsProvider = Permissions.Provider;

/** 能不能执行这个业务活动：权限编号的操作部分就是活动编号的最后一段。不在登录后的页面中时不限制。 */
export const useMay = (activity: string) => {
  const mine = useContext(Permissions);
  return mine === null || mine.some((p) => p.split(":")[1] === activity.split(".").pop());
};

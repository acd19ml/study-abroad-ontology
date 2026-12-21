// 当前登录的人（GET /api/me）：页面按角色显示（US-1906）。
import { createContext, useContext } from "react";

export type Me = { user_id: string; login: string; role: string };
export const MeContext = createContext<Me | null>(null);
export const useMe = () => useContext(MeContext);
/** 模型负责人：能看运营组、观测台和跳到运行的链接。 */
export const isOwner = (me: Me | null) => me?.role === "operator";

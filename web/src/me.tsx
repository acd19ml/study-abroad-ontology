// 当前登录的人（GET /api/me）：页面按角色显示（US-1906）。
export type Me = { user_id: string; login: string; role: string; environment?: string | null };
/** 模型负责人：只看观测台（Q-256）。 */
export const isOwner = (me: Me | null) => me?.role === "operator";

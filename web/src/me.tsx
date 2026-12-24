// 当前登录的人（GET /api/me）：页面按角色显示（US-1906）。
export type Me = { user_id: string; login: string; roles: string[]; environment?: string | null };
/** 模型负责人：能看观测台（Q-256）。 */
export const isOwner = (me: Me | null) => !!me?.roles.includes("operator");
/** 能用工作页面。 */
export const isConsultant = (me: Me | null) => !!me?.roles.includes("consultant");

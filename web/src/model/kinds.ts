// 元素类别的配色（Q-130 第 1 项：推理图节点按元素类别着色，与微组件一致）。B 类：只认元模型的类别名，不含业务内容。
export type KindStyle = { line: string; fill: string; text: string };
const PLAIN: KindStyle = { line: "#d2d2d7", fill: "#fafafc", text: "#6e6e73" }, FLOW: KindStyle = { line: "#8e8e93", fill: "#ececf0", text: "#3a3a3c" },
  WHEN: KindStyle = { line: "#b0568a", fill: "#fbeaf3", text: "#8a2f63" }, CHOICE: KindStyle = { line: "#3d8fb5", fill: "#e2f1f8", text: "#1d5f80" };
const ROLE: KindStyle = { line: "#7a9a2e", fill: "#f1f6e2", text: "#4f6a12" };
const KIND_STYLE: Record<string, KindStyle> = {
  业务对象: { line: "#b4b4bb", fill: "#fff", text: "#6e6e73" }, 业务活动: { line: "#0a64d6", fill: "#e3eefc", text: "#0a4fa8" },
  规则: { line: "#e08a1e", fill: "#fff6ea", text: "#8a4b00" }, 业务事实: { line: "#2aa198", fill: "#dff3f1", text: "#0b5f57" },
  角色: ROLE, 系统角色: ROLE, 权限点: ROLE, 页面: ROLE, 权限: ROLE,  // “角色”“权限”“限界上下文”见于早先保存的运行
  事件: WHEN, 策略: WHEN, 决策场景: CHOICE, 方案: CHOICE, 价值流: FLOW, 业务流: FLOW, 业务能力: FLOW, 业务范围: FLOW, 限界上下文: FLOW, 扩展点: FLOW,
};
/** 节点的边、底、字三种颜色；没单列的类别用中性灰。紫色留给 AI。 */
export const kindStyle = (kind?: string | null): KindStyle => (kind && KIND_STYLE[kind]) || PLAIN;

// 步骤三类样式（Q-129，US-1803-AC2）：只表示谁做的。只有 AI 用紫色，读取用中性灰，系统用深色并注明“系统”。
export const ACTOR_STYLE: Record<string, { label: string; icon: string; color: string; background: string }> = {
  AI: { label: "AI", icon: "✦", color: "#7c4dff", background: "#efebfd" }, 读取: { label: "读取", icon: "⌕", color: "#6e6e73", background: "#f0f0f3" },
  系统: { label: "系统", icon: "✓", color: "#fff", background: "#1d1d1f" },
};

// 推理图的四列（从左到右：谁触发、做什么、按什么判断、作用于什么），未列出的类别放在最后一列。
const COLUMN: Record<string, number> = {
  价值流: 0, 业务流: 0, 业务能力: 0, 业务范围: 0, 限界上下文: 0, 扩展点: 0, 角色: 0, 系统角色: 0, 权限点: 0, 页面: 0, 权限: 0, 事件: 0, 策略: 0,
  业务活动: 1, 决策场景: 1, 方案: 1, 规则: 2, 业务事实: 2,
};
export const columnOf = (kind?: string | null) => (kind ? COLUMN[kind] : undefined) ?? 3;

// 早先保存的运行把关系、角色的细分类型记成了类别
const OLD_KIND: Record<string, string> = { composition: "对象关系", reference: "对象关系", association: "对象关系", human: "角色", agent: "角色", system: "角色" };
export const normalKind = (kind?: string | null) => (kind ? OLD_KIND[kind] ?? kind : kind);

// 关系的颜色（元模型的关系名称）：归属类最淡，触发、判断、读写较醒目；末两行是早先保存的运行用的名称
export const RELATION_COLOR: Record<string, string> = {
  "由…触发": "#b0568a", 发起: "#b0568a", 产生: "#b0568a", 办理: "#b0568a", 条件引用: "#e08a1e", 约束: "#d7342a", 保护: "#d7342a", "由…执行检查": "#d7342a",
  创建: "#0a64d6", 写入: "#0a64d6", 删除: "#0a64d6", 作用于: "#0a64d6", 参考: "#0a64d6", 转换: "#2aa198",
  "由…执行": "#7a9a2e", "由…确认": "#7a9a2e", "由…选定": "#7a9a2e", 拥有: "#7a9a2e", 允许: "#7a9a2e", 提供: "#7a9a2e", 进入需要: "#7a9a2e", 实现: "#8e9bb8", 引用: "#8e9bb8", 组合: "#8e9bb8", 关联: "#8e9bb8",
  对应: "#c7c7cc", 属于: "#c7c7cc", 包含: "#c7c7cc", "由…标识": "#c7c7cc",
  触发: "#b0568a", 输入输出: "#0a64d6", 状态转换: "#2aa198", 角色: "#7a9a2e",
  术语: "#c7c7cc", 所属: "#c7c7cc",
};
const RELATION_ORDER = Object.keys(RELATION_COLOR);
/** 一条线有几种关系时，按最醒目的一种着色。 */
export const mainRelation = (rels: string[]) => [...rels].sort((a, b) => (RELATION_ORDER.indexOf(a) + 99) % 99 - (RELATION_ORDER.indexOf(b) + 99) % 99)[0];
export const relationColor = (rel: string) => RELATION_COLOR[rel] ?? "#8c8c8c";

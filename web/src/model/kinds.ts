// 元素类别的配色（Q-130 第 1 项：推理图节点按元素类别着色，与微组件一致）。B 类：只认元模型的类别名，不含业务内容。
export const KIND_COLOR: Record<string, string> = {
  业务对象: "#1677ff", 记录属性: "#69b1ff", 状态: "#13c2c2", 对象关系: "#91caff",
  业务活动: "#fa8c16", 规则: "#f5222d", 业务事实: "#52c41a", 事件: "#faad14", 策略: "#d4b106",
  决策场景: "#eb2f96", 方案: "#f759ab", 业务能力: "#595959", 业务流: "#8c8c8c", 价值流: "#434343",
  角色: "#a0d911", 业务术语: "#bfbfbf", 扩展点: "#2f54eb", 限界上下文: "#262626",
};
export const kindColor = (kind?: string | null) => (kind && KIND_COLOR[kind]) || "#d9d9d9";

// 步骤三类样式（Q-129，US-1803-AC2）：只表示谁做的。只有 AI 用紫色，读取用中性灰，系统用深色并注明“系统”。
export const ACTOR_STYLE: Record<string, { color: string; label: string }> = {
  AI: { color: "#722ed1", label: "AI" }, 读取: { color: "#8c8c8c", label: "读取" }, 系统: { color: "#262626", label: "系统" },
};

// 推理图的四列（从左到右：谁触发、做什么、按什么判断、作用于什么），未列出的类别放在最后一列。
const COLUMN: Record<string, number> = {
  价值流: 0, 业务流: 0, 业务能力: 0, 限界上下文: 0, 扩展点: 0, 角色: 0, 事件: 0, 策略: 0,
  业务活动: 1, 决策场景: 1, 方案: 1, 规则: 2, 业务事实: 2,
};
export const columnOf = (kind?: string | null) => (kind ? COLUMN[kind] : undefined) ?? 3;

// 早先保存的运行把关系、角色的细分类型记成了类别
const OLD_KIND: Record<string, string> = { composition: "对象关系", reference: "对象关系", association: "对象关系", human: "角色", agent: "角色", system: "角色" };
export const normalKind = (kind?: string | null) => (kind ? OLD_KIND[kind] ?? kind : kind);

// 关系的颜色：归属类最淡，触发、判断、读写较醒目
export const RELATION_COLOR: Record<string, string> = {
  触发: "#d48806", 条件引用: "#cf1322", 约束: "#c41d7f", 输入输出: "#1677ff", 状态转换: "#08979c", 角色: "#7cb305",
  引用: "#597ef7", 组合: "#597ef7", 关联: "#597ef7", 术语: "#bfbfbf", 所属: "#d0d0d0", 包含: "#d0d0d0",
};
const RELATION_ORDER = Object.keys(RELATION_COLOR);
/** 一条线有几种关系时，按最醒目的一种着色。 */
export const mainRelation = (rels: string[]) => [...rels].sort((a, b) => (RELATION_ORDER.indexOf(a) + 99) % 99 - (RELATION_ORDER.indexOf(b) + 99) % 99)[0];
export const relationColor = (rel: string) => RELATION_COLOR[rel] ?? "#8c8c8c";

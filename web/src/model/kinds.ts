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

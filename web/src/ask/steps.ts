// 步骤的说法：把工具调用写成人话，回答上方的过程行、侧栏时间线、依据的来源共用。只认平台的工具名，不含业务内容。
import { useLabels } from "../model/labels";
import type { GNode, GStep } from "./Graph";

export type NameOf = (id: unknown) => string | undefined;

/** 元素编号、实例编号 -> 名称：先取模型的名称，再取本问图中的，最后取页面已知的实例名称。 */
export function useNames(nodes: GNode[] = [], instances: Record<string, string> = {}): NameOf {
  const { elements } = useLabels();
  return (id) => (typeof id === "string" ? elements[id]?.name ?? nodes.find((n) => n.id === id)?.name ?? instances[id] : undefined);
}

export function phrase(s: GStep, name: NameOf): string {
  const a = (s.args ?? {}) as Record<string, any>;
  const q = (v: unknown) => (v ? `“${v}”` : "");
  const it = a.编号 ?? a.id;  // 以前的工具叫 id
  const type = (v: unknown) => name(v) ?? (typeof v === "string" ? v : "");
  switch (s.label) {
    case "search_definition": return `查找定义${q(a.关键词)}`;
    case "read_definition": return `读取${q(name(it)) || "定义"}`;
    case "explore_relations": return `查看${q(name(it))}的关联`;
    case "run_query": return `查询${q(a.查询)}`;
    case "filter_objects": return `${a.分组 ? "统计" : "列出"}${type(a.对象)}`;
    case "evaluate_assumption": return `按假设判断${q(name(it))}`;
    case "show_component": return `显示${q(a.组件)}`;
    case "思考": case "决定下一步": case "理解问题": return "思考";
    case "写回答": return "写回答";
    case "offer_choices": return "列出可选的对象";
    // 以下是以前的工具，历史回答中还有
    case "search": return `查找${q(a.关键词)}`;
    case "browse": return a.id ? `浏览${q(name(a.id))}` : "浏览业务目录";
    case "get": return `读取${q(name(a.id)) || "定义"}`;
    case "explore": return `查看${q(name(a.id))}的关联`;
    case "list_instances": return `列出${type(a.对象)}`;
    case "get_instance": return `读取${type(a.对象)}${name(a.id) ? ` ${name(a.id)}` : ""}`;
    case "count": return `统计${type(a.对象)}`;
    case "check_action": return `判定能否${q(name(a.活动)) || "办理"}`;
    case "compute_fact": return `计算${q(name(a.事实) ?? (typeof a.事实 === "string" ? a.事实.split(".").pop() : ""))}`;
    case "rank": return `按${q(name(a.规则)) || "规则"}排序`;
    default: return s.label;
  }
}

/** 观测台的说法：工具写它的名称，与设计文档、系统提示一致；大模型的步骤照旧。 */
export const technical = (s: GStep, name: NameOf) => (s.actor === "AI" ? phrase(s, name) : s.label);

export const seconds = (ms: number) => (ms < 1000 ? "不到 1 秒" : `${Math.round(ms / 1000)} 秒`);

/** 引用的来源怎么称呼：返回中有中文名的项用项名，否则用读的那个元素的名称。 */
export function sourceName(ref: string, steps: GStep[], name: NameOf): string {
  const [tid, ...path] = ref.split("."), last = path.at(-1) ?? "";
  if (/[\u4e00-\u9fff]/.test(last)) return last;
  const s = steps.find((x) => x.ret === tid);
  const a = s?.args as Record<string, unknown> | undefined;
  return name(a?.编号 ?? a?.id) ?? "依据";
}

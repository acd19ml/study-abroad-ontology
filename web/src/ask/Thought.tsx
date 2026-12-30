// AI 的思考内容（US-1803-AC11）：大模型写给自己的草稿，没有核对过，与回答分开显示。提问人看到的把编号换成名称，观测台看原文。
import { useEffect, useRef, useState } from "react";
import { Typography } from "antd";
import { phrase, type NameOf } from "./steps";

const TOOLS = ["search_definition", "read_definition", "explore_relations", "run_query", "filter_objects", "evaluate_assumption", "offer_choices", "show_component"];
const SAYS: Record<string, string> = { run_query: "查询", filter_objects: "按条件列出", show_component: "显示组件", evaluate_assumption: "按假设判断", explore_relations: "查看关联" };

/** 工具名、元素编号换成名称，去掉引用标记和返回的编号（如 t5）；认不出的照原样。 */
export function readable(text: string, name: NameOf): string {
  return text.replace(/\[\[[^\]\n]*\]\]/g, "").replace(/[（(]\s*t\d+\s*[）)]/g, "").replace(/\bt\d+\b(?:\.[\w\u4e00-\u9fff]+)*/g, "查询结果").replace(new RegExp(`\\b(${TOOLS.join("|")})\\b`, "g"), (t) => SAYS[t] ?? phrase({ step: 0, actor: "读取", label: t, nodeIds: [] }, () => undefined))
    .replace(/\b[a-z]+(?:\.[a-z0-9_]+)+(?:\/[a-z0-9_]+)?/g, (id) => name(id) ?? id).replace(/`/g, "");
}

/** 生成中：正在想什么，固定高度，有新的文字时往下滚。 */
export function Thinking({ text, name }: { text: string; name: NameOf }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { if (box.current) box.current.scrollTop = box.current.scrollHeight; }, [text]);
  return <div className="ask-thinking" data-testid="thinking" ref={box}>{readable(text, name)}</div>;
}

/** 某一步的思考内容，点开才显示。 */
export function Thought({ text, name, raw }: { text: string; name: NameOf; raw?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <div onClick={(e) => e.stopPropagation()}>
      <Typography.Link aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "收起思考" : "看思考"}</Typography.Link>
      {open && <div className="gstep-thought">{raw ? text : readable(text, name)}<small>AI 的思考过程，没有核对过，以回答和依据为准。</small></div>}
    </div>
  );
}

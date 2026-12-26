// 对象页面上的“问 AI”入口：新建以该对象为焦点的会话（ask_ai.md 第 6.3 节）。
import { Link } from "react-router-dom";
import { Button } from "antd";
import { Only } from "../me";

export function AskButton({ object, id, name }: { object: string; id: string; name?: string }) {
  const q = new URLSearchParams({ focus: `${object}:${id}`, ...(name ? { name } : {}) });
  return <Only permission="conversation:use"><Link to={`/ask?${q}`}><Button className="ask-entry" icon={<span aria-hidden>✦</span>}>问 AI</Button></Link></Only>;
}

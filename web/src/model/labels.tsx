// 界面微组件（B 类：读模型运行，不写业务内容；docs/ux/conventions.md 第 1 节，白皮书 6.10）。
// 组件只接收元素类别和编号（以及实例的成员取值）；名称、含义、取值名称从 /api/projection/labels 取，改名不用改页面。
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { Tag, Tooltip } from "antd";

export type Labels = {
  version?: string;
  elements: Record<string, { name?: string; description?: string; values?: Record<string, string> }>;
  members: Record<string, { name?: string; meaning?: string; when_empty?: string; values?: Record<string, string> }>;
};

const empty: Labels = { elements: {}, members: {} };
const Ctx = createContext<Labels>(empty);

export function LabelsProvider({ children, value }: { children: ReactNode; value?: Labels }) {
  const [labels, setLabels] = useState<Labels>(value ?? empty);
  useEffect(() => {
    if (value) return;
    fetch("/api/projection/labels").then((r) => (r.ok ? r.json() : empty)).then(setLabels);
  }, [value]);
  return <Ctx.Provider value={labels}>{children}</Ctx.Provider>;
}

export const useLabels = () => useContext(Ctx);

/** 记录属性的名称；有含义的，悬停显示含义。object 为对象 ID，member 为成员编号。 */
export function MemberLabel({ object, member }: { object: string; member: string }) {
  const m = useLabels().members[`${object}/${member}`];
  const text = m?.name ?? member;
  return m?.meaning ? (
    <Tooltip title={m.meaning}><span className="label-with-meaning">{text}</span></Tooltip>
  ) : <span>{text}</span>;
}

/** 成员的取值（枚举、状态）：取值编号显示为名称；为空时按模型的“为空时”说明显示。 */
export function MemberValue({ object, member, value, tag }: { object: string; member: string; value?: string | null; tag?: boolean }) {
  const m = useLabels().members[`${object}/${member}`];
  if (value == null || value === "") return <span className="value-empty">{m?.when_empty ?? "—"}</span>;
  const text = m?.values?.[value] ?? value;
  return tag ? <Tag>{text}</Tag> : <span>{text}</span>;
}

/** 规则、业务活动、业务事实等元素：显示名称，悬停显示说明。 */
export function ElementName({ id }: { id: string }) {
  const e = useLabels().elements[id];
  const text = e?.name ?? id;
  return e?.description ? <Tooltip title={e.description}><span className="label-with-meaning">{text}</span></Tooltip> : <span>{text}</span>;
}

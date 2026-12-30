// 归因停在“AI 查找”时：选应该找到的定义，系统算出没有找到的原因和改法（US-1902-AC10；observe.md 3.4.1）。
import { useState } from "react";
import { Alert, Select, Typography } from "antd";
import { useGet } from "../data";

export type Why = { want: string; name: string | null; cause: string | null; keywords: string[]; said: string; does: string | null };
type Found = { id: string; name: string; kind: string; text: string };
const DATA = { value: "data", label: "不是定义，要找的是业务数据" };

export function Missed({ run, question, want, kept, onChange }: { run: string; question: string | null; want: string | null; kept: Why | null; onChange: (want: string | null) => void }) {
  const [typed, setTyped] = useState(""), q = typed.trim() || question?.slice(0, 200) || "";
  const found = useGet<{ items: Found[] }>(q ? `/api/definitions?q=${encodeURIComponent(q)}` : null);
  const why = useGet<Why>(want ? `/api/runs/${run}/lookup?want=${encodeURIComponent(want)}` : null);
  const options = [DATA, ...(found?.items ?? []).map((x) => ({ value: x.id, label: `${x.name}（${x.kind}）`, text: x.text }))];
  if (kept?.name && !options.some((o) => o.value === kept.want)) options.push({ value: kept.want, label: kept.name });
  return <div>
    <Typography.Text type="secondary">应该找到哪个定义</Typography.Text>
    <Select aria-label="应该找到哪个定义" style={{ width: "100%" }} showSearch allowClear filterOption={false} placeholder="输入名称或说法查找" value={want} onSearch={setTyped} onChange={(v) => onChange(v ?? null)}
      options={options} optionRender={(o) => <>{o.label}{"text" in o.data && <div><Typography.Text type="secondary">{String(o.data.text)}</Typography.Text></div>}</>} />
    <Typography.Text type="secondary">找不到对应的定义，说明模型没有写，上面应选“业务语义模型”。</Typography.Text>
    {want && why && <Alert style={{ marginTop: 8 }} type="info" message={why.said} description={<>{why.does}{why.keywords.length > 0 && <div>当时用的关键词：{why.keywords.join("、")}</div>}</>} />}
  </div>;
}

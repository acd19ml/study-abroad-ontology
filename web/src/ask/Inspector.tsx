// 推理侧栏（US-1803-AC7；Q-124、Q-134）：“推理”（图在上、步骤在下，联动）与“依据”（引用对应的来源）两个标签。
import { useState } from "react";
import { Button, Card, Empty, Space, Tabs, Typography } from "antd";
import { Graph, type GEdge, type GNode, type GStep, type Selection } from "./Graph";
import type { Part, Ref, Step } from "./Answer";

export type GraphData = { nodes: GNode[]; edges: GEdge[] };
export type SavedStep = { step: number; actor: string; tool: string | null; label?: string; args?: unknown; ret?: string | null;
  elements: string[]; ms?: number; cost?: number | null };

/** 生成中的步骤事件或保存的步骤记录 -> 图下的步骤列表。 */
export function stepsOf(steps: (Step | SavedStep)[] | undefined): GStep[] {
  const out = new Map<number, GStep>();
  for (const s of steps ?? []) {
    if ("tool" in s) {
      out.set(s.step, { step: s.step, actor: s.actor, label: s.tool ?? s.label ?? "", args: s.args ?? undefined, ret: s.ret ?? undefined,
                        nodeIds: s.elements, ms: s.ms, cost: s.cost ?? undefined });
      continue;
    }
    const g = out.get(s.step) ?? { step: s.step, actor: s.actor, label: s.node, args: s.args, nodeIds: [] };
    if (s.status === "done") Object.assign(g, { label: s.node, ret: s.ret, ms: (s as any).ms ?? g.ms,
      nodeIds: ((s as any).nodes ?? []).map((n: GNode) => n.id) });
    out.set(s.step, g);
  }
  return [...out.values()].sort((a, b) => a.step - b.step);
}

export type Focus = { para: number; n: number } | null;

export function Inspector({ parts, steps, graph, tab, onTab, focus, onClose }: {
  parts: Part[]; steps: GStep[]; graph: GraphData; tab: string; onTab: (t: string) => void; focus: Focus; onClose: () => void;
}) {
  const [selection, setSelection] = useState<Selection>({});
  const [showUnused, setShowUnused] = useState(false);
  const refs = parts.flatMap((p) => (p.type === "text" ? p.refs.map((r) => ({ para: p.para, r })) : []));
  const source = (r: Ref) => {
    const tid = r.ref.split(".")[0];
    const s = steps.find((x) => x.ret === tid);
    return r.source === "focus" ? "焦点对象" : r.source === "element" ? "模型元素" : s ? `第 ${s.step} 步 ${s.label}` : tid;
  };
  return (
    <div data-testid="inspector" className="inspector">
      <Space style={{ width: "100%", justifyContent: "space-between" }}>
        <Typography.Text strong>推理与依据</Typography.Text>
        <Button size="small" type="text" aria-label="关闭侧栏" onClick={onClose}>×</Button>
      </Space>
      <Tabs activeKey={tab} onChange={onTab} items={[
        { key: "reason", label: "推理", children: graph.nodes.length === 0 && steps.length === 0 ? <Empty description="这一问没有调用工具" /> : (
          <Graph nodes={graph.nodes} edges={graph.edges} steps={steps} selection={selection} onSelect={setSelection}
            showUnused={showUnused} onShowUnused={setShowUnused} />
        ) },
        { key: "basis", label: "依据", children: refs.length === 0 ? <Empty description="回答中没有引用" /> : (
          <Space direction="vertical" style={{ width: "100%" }}>
            {refs.map(({ para, r }) => {
              const active = focus?.para === para && focus?.n === r.n;
              return (
                <Card key={`${para}-${r.n}`} size="small" data-testid={`basis-${para}-${r.n}`} data-active={String(active)}
                  className={active ? "basis-active" : ""} ref={(el) => { if (active && el) el.scrollIntoView?.({ block: "nearest" }); }}>
                  <Space direction="vertical" size={2}>
                    <Typography.Text type={r.ok ? undefined : "danger"}>{r.ok ? JSON.stringify(r.value) : "无依据"}</Typography.Text>
                    <Typography.Text type="secondary">引用 {r.ref} · 来源：{source(r)}</Typography.Text>
                  </Space>
                </Card>
              );
            })}
          </Space>
        ) },
      ]} />
    </div>
  );
}

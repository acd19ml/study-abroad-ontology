// 推理图（US-1803；Q-130、Q-131）：一个组件，问 AI 侧栏与观测台整页共用。按步骤分列排节点，节点按元素类别着色；
// 读过但没用到的默认隐藏（showUnused 控制），点步骤高亮其节点，点节点高亮读到它的步骤。upTo 只显示到第几步（观测台回放用）。
import { ReactFlow, type Edge, type Node } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Button, Empty, Space, Tag } from "antd";
import { ACTOR_STYLE, kindColor } from "../model/kinds";

export type GNode = { id: string; kind?: string | null; name: string; step: number; used?: boolean };
export type GEdge = [string, string, string, string, string];
export type GStep = { step: number; actor: string; label: string; args?: unknown; ret?: string; nodeIds: string[]; ms?: number; cost?: number };
export type Selection = { step?: number; node?: string };

export function Graph({ nodes, edges, steps, selection, onSelect, showUnused, onShowUnused, upTo, height = 320 }: {
  nodes: GNode[]; edges: GEdge[]; steps: GStep[]; selection: Selection; onSelect: (s: Selection) => void;
  showUnused: boolean; onShowUnused?: (v: boolean) => void; upTo?: number; height?: number;
}) {
  const inRange = (n: GNode) => upTo === undefined || n.step <= upTo;
  const unused = nodes.filter((n) => n.used === false && inRange(n));
  const shown = nodes.filter((n) => inRange(n) && (showUnused || n.used !== false));
  const ids = new Set(shown.map((n) => n.id));
  const stepNodes = new Set(selection.step !== undefined ? steps.find((s) => s.step === selection.step)?.nodeIds ?? [] : []);
  const nodeSteps = new Set(selection.node ? steps.filter((s) => s.nodeIds.includes(selection.node!)).map((s) => s.step) : []);
  const hlNode = (id: string) => stepNodes.has(id) || selection.node === id;

  const cols = [...new Set(shown.map((n) => n.step))].sort((a, b) => a - b);
  const rowOf: Record<number, number> = {};
  const flowNodes: Node[] = shown.map((n) => {
    const col = cols.indexOf(n.step);
    const row = (rowOf[n.step] = (rowOf[n.step] ?? -1) + 1);
    const hl = hlNode(n.id);
    return {
      id: n.id, position: { x: col * 190, y: row * 64 }, draggable: false,
      data: { label: (
        <span data-testid={`gnode-${n.id}`} data-hl={String(hl)} onClick={() => onSelect({ node: n.id })} className="gnode-label">
          <small style={{ color: kindColor(n.kind) }}>{n.kind ?? ""}</small><br />{n.name}
        </span>) },
      style: { borderColor: kindColor(n.kind), borderWidth: hl ? 3 : 1, borderStyle: n.used === false ? "dashed" : "solid",
               opacity: n.used === false ? 0.6 : 1, width: 160, padding: 4, fontSize: 12 },
    };
  });
  const flowEdges: Edge[] = edges.filter((e) => ids.has(e[0]) && ids.has(e[4]))
    .map((e) => ({ id: e.join("|"), source: e[0], target: e[4], label: e[1], style: { strokeDasharray: undefined } }));

  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      {shown.length === 0 ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="这些步骤没有读到模型元素" /> : (
      <div style={{ height, border: "1px solid #f0f0f0", borderRadius: 6 }}>
        <ReactFlow nodes={flowNodes} edges={flowEdges} fitView forceColorMode="light" nodesDraggable={false} nodesConnectable={false}
          proOptions={{ hideAttribution: true }} onNodeClick={(_, n) => onSelect({ node: n.id })} />
      </div>)}
      {unused.length > 0 && onShowUnused && (
        <Button size="small" type="link" onClick={() => onShowUnused(!showUnused)}>
          {showUnused ? "隐藏未用到的元素" : `另读了 ${unused.length} 个未用到的元素`}
        </Button>
      )}
      <ul className="gsteps">
        {steps.filter((s) => upTo === undefined || s.step <= upTo).map((s) => {
          const st = ACTOR_STYLE[s.actor] ?? ACTOR_STYLE["读取"];
          const hl = selection.step === s.step || nodeSteps.has(s.step);
          return (
            <li key={`${s.step}-${s.label}`} data-testid={`gstep-${s.step}`} data-hl={String(hl)} className={hl ? "gstep gstep-hl" : "gstep"}
              onClick={() => onSelect({ step: s.step })}>
              <small className="gstep-no">第 {s.step} 步</small> <Tag color={st.color}>{st.label}</Tag>{s.label}
              {s.args ? <code> {JSON.stringify(s.args)}</code> : null}
              {s.ms !== undefined && <small> · {s.ms} ms</small>}
              {s.cost !== undefined && <small> · ¥{s.cost.toFixed(4)}</small>}
            </li>
          );
        })}
      </ul>
    </Space>
  );
}

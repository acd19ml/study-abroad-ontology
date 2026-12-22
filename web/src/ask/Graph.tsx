// 推理图（US-1803；Q-130、Q-131）：一个组件，问 AI 侧栏与观测台整页共用。按步骤先后排节点，节点按元素类别着色；
// 读过但没用到的默认隐藏（showUnused 控制），点步骤高亮其节点，点节点高亮读到它的步骤。upTo 只显示到第几步（观测台回放用）。
// 生成中图逐步长大：新节点依次淡入，已有节点不重建，画面自动缩放到能看见全部。
import { useEffect, useMemo, useRef, useState } from "react";
import { Handle, Panel, Position, ReactFlow, useReactFlow, useViewportStore, type Edge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Button, Empty, Space, Tag } from "antd";
import { ACTOR_STYLE, kindColor } from "../model/kinds";

export type GNode = { id: string; kind?: string | null; name: string; step: number; used?: boolean };
export type GEdge = [string, string, string, string, string];
export type GStep = { step: number; actor: string; label: string; args?: unknown; ret?: string; nodeIds: string[]; ms?: number; cost?: number };
export type Selection = { step?: number; node?: string };

const W = 160, H = 48, COL = 210, ROW = 64, ROWS = 8, GLIDE = 450;
type XY = { x: number; y: number };

const HANDLES = [
  { id: "out", type: "source" as const, position: Position.Right, x: W, y: H / 2, width: 1, height: 1 },
  { id: "left", type: "target" as const, position: Position.Left, x: 0, y: H / 2, width: 1, height: 1 },
  { id: "right", type: "target" as const, position: Position.Right, x: W, y: H / 2, width: 1, height: 1 },
];
const NODE_TYPES = { element: ({ data }: NodeProps) => <>
  {HANDLES.map((h) => <Handle key={h.id} id={h.id} type={h.type} position={h.position} isConnectable={false} className="gnode-handle" />)}
  {data.label as React.ReactNode}
</> };

/** 按步骤先后从上往下排，满 ROWS 个换到右边一列；后来的只往后加，不挪动已有的。不按步骤分列：步骤一多就成了一条细带，字看不清。 */
function layout(nodes: GNode[]): Map<string, XY> {
  return new Map([...nodes].sort((a, b) => a.step - b.step).map((n, k) => [n.id, { x: Math.floor(k / ROWS) * COL, y: (k % ROWS) * ROW }]));
}

const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const ease = (t: number) => 1 - (1 - t) ** 3;

/** 已有节点换位置时滑过去（边跟着走）；新节点直接出现在自己的位置。 */
function useGlide(target: Map<string, XY>): (id: string) => XY {
  const cur = useRef(target);
  const [, redraw] = useState(0);
  useEffect(() => {
    const from = cur.current;
    const moves = [...target].some(([id, p]) => { const f = from.get(id); return f && (f.x !== p.x || f.y !== p.y); });
    if (!moves || calm()) { cur.current = target; redraw((n) => n + 1); return; }
    const t0 = performance.now();
    let frame = requestAnimationFrame(function tick(now) {
      const t = Math.min(1, Math.max(0, now - t0) / GLIDE), k = ease(t);
      cur.current = t === 1 ? target : new Map([...target].map(([id, p]) => {
        const f = from.get(id) ?? p;
        return [id, { x: f.x + (p.x - f.x) * k, y: f.y + (p.y - f.y) * k }];
      }));
      redraw((n) => n + 1);
      if (t < 1) frame = requestAnimationFrame(tick);
    });
    return () => cancelAnimationFrame(frame);
  }, [target]);
  return (id) => cur.current.get(id) ?? target.get(id)!;
}

/** 图或窗口大小变了就平滑缩放到能看见全部；内容少时不放大超过原尺寸。 */
function Fit({ target, on }: { target: Map<string, XY>; on: boolean }) {
  const { fitBounds } = useReactFlow();
  const width = useViewportStore((s) => s.width), height = useViewportStore((s) => s.height);
  const drawn = useRef(false);
  useEffect(() => {
    if (!on || !width || !height || target.size === 0) return;
    const right = Math.max(...[...target.values()].map((p) => p.x)) + W, bottom = Math.max(...[...target.values()].map((p) => p.y)) + H;
    const w = Math.max(right + 32, width), h = Math.max(bottom + 32, height);  // 四周留边
    void fitBounds({ x: (right - w) / 2, y: (bottom - h) / 2, width: w, height: h },
      { padding: 0, duration: drawn.current && !calm() ? GLIDE : 0, ease, interpolate: "linear" });
    drawn.current = true;
  }, [target, width, height, on]);
  return null;
}

export function Graph({ nodes, edges, steps, selection, onSelect, showUnused, onShowUnused, upTo, height = 360 }: {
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

  const key = shown.map((n) => `${n.id}@${n.step}`).join("|");
  const target = useMemo(() => layout(shown), [key]);
  const at = useGlide(target);
  const flowNodes: Node[] = shown.map((n, k) => {
    const hl = hlNode(n.id);
    return {
      // 尺寸和连接点直接给定：否则每次更新图库都先隐藏节点再量一遍，画面会闪
      id: n.id, type: "element", position: at(n.id), draggable: false, width: W, height: H, measured: { width: W, height: H }, handles: HANDLES,
      data: { label: (
        <span data-testid={`gnode-${n.id}`} data-hl={String(hl)} onClick={() => onSelect({ node: n.id })} className="gnode-label" title={n.name}>
          <small style={{ color: kindColor(n.kind) }}>{n.kind ?? ""}</small><br />{n.name}
        </span>) },
      className: "gnode",
      style: { borderColor: kindColor(n.kind), borderWidth: hl ? 3 : 1, borderStyle: n.used === false ? "dashed" : "solid",
               opacity: n.used === false ? 0.6 : 1, animationDelay: `${shown.slice(0, k).filter((x) => x.step === n.step).length * 50}ms` },
    };
  });
  // 边从左边的节点画到右边的节点；同一列的走右侧
  const flowEdges: Edge[] = edges.filter((e) => ids.has(e[0]) && ids.has(e[4])).map((e) => {
    const [a, b] = target.get(e[0])!.x <= target.get(e[4])!.x ? [e[0], e[4]] : [e[4], e[0]];
    return { id: e.join("|"), source: a, target: b, targetHandle: target.get(a)!.x === target.get(b)!.x ? "right" : "left", label: e[1], className: "gedge" };
  });
  const [follow, setFollow] = useState(true);  // 手动拖动或缩放后不再自动适应，点“适应画面”恢复

  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      {shown.length === 0 ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="这些步骤没有读到模型元素" /> : (
      <div style={{ height, border: "1px solid #f0f0f0", borderRadius: 6 }}>
        <ReactFlow nodes={flowNodes} edges={flowEdges} nodeTypes={NODE_TYPES} forceColorMode="light" nodesDraggable={false} nodesConnectable={false}
          minZoom={0.1} maxZoom={2} proOptions={{ hideAttribution: true }} onNodeClick={(_, n) => onSelect({ node: n.id })}
          onMove={(e) => { if (e) setFollow(false); }}>
          <Fit target={target} on={follow} />
          {!follow && <Panel position="top-right"><Button size="small" onClick={() => setFollow(true)}>适应画面</Button></Panel>}
        </ReactFlow>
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

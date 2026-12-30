// 推理图（US-1803；Q-130、Q-131）：一个组件，问 AI 侧栏与观测台整页共用。元素按类别分列（layout.ts），线按关系着色；
// 读过但没用到的默认隐藏（showUnused 控制），点步骤高亮其节点，点节点高亮读到它的步骤。upTo 只显示到第几步（观测台回放用）。
// 指到或选中一个元素时只亮它的线和相邻元素，并显示关系名称；选中后在图下列出它的属性和关系。
// 生成中图逐步长大：新节点依次淡入，已有节点不重建，换位置时滑过去，画面自动缩放到能看见全部。
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { BaseEdge, Handle, MarkerType, Panel, Position, ReactFlow, useReactFlow, useViewportStore,
         type Edge, type EdgeProps, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Button, Empty, Space, Tag, Typography } from "antd";
import { ACTOR_STYLE, kindStyle, mainRelation, relationColor } from "../model/kinds";
import { phrase, technical, seconds, useNames } from "./steps";
import { Thought } from "./Thought";
import { curve, group, H, layout, ownerId, SMALL, W, type Box, type Link, type XY } from "./layout";

export type GNode = { id: string; kind?: string | null; name: string; step: number; used?: boolean };
export type GEdge = [string, string, string, string, string];
export type GStep = { step: number; actor: string; label: string; args?: unknown; ret?: string; nodeIds: string[]; ms?: number; cost?: number; running?: boolean; retries?: number; thinking?: string };
export type Selection = { step?: number; node?: string };

const GLIDE = 450;

const HANDLES = [
  { id: "out", type: "source" as const, position: Position.Right, x: W, y: H / 2, width: 1, height: 1 },
  { id: "in", type: "target" as const, position: Position.Left, x: 0, y: H / 2, width: 1, height: 1 },
];
const NODE_TYPES = {
  element: ({ data }: NodeProps) => <>
    {HANDLES.map((h) => <Handle key={h.id} id={h.id} type={h.type} position={h.position} isConnectable={false} className="gnode-handle" />)}
    {data.label as React.ReactNode}
  </>,
  note: ({ data }: NodeProps) => <span className="gnote">{data.label as React.ReactNode}</span>,
};
type LineData = { path: string; labelAt: XY };
const EDGE_TYPES = {
  line: ({ data, label, style, markerStart, markerEnd }: EdgeProps) => {
    const d = data as LineData;
    return <BaseEdge path={d.path} label={label} labelX={d.labelAt.x} labelY={d.labelAt.y} style={style} markerStart={markerStart} markerEnd={markerEnd}
      labelStyle={{ fontSize: 13 }} labelBgPadding={[4, 2]} labelBgStyle={{ fill: "#fff", fillOpacity: 0.95 }} />;
  },
};

const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const ease = (t: number) => 1 - (1 - t) ** 3;

/** 已有节点换位置时滑过去（线跟着走）；新节点直接出现在自己的位置。 */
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
    const w = Math.max(right + 48, width), h = Math.max(bottom + 32, height);  // 四周留边
    void fitBounds({ x: (right - w) / 2, y: (bottom - h) / 2, width: w, height: h },
      { padding: 0, duration: drawn.current && !calm() ? GLIDE : 0, ease, interpolate: "linear" });
    drawn.current = true;
  }, [target, width, height, on]);
  return null;
}

export function Graph({ nodes, edges, steps, selection, onSelect, showUnused, onShowUnused, upTo, height = 420, detailed = false, returns, instances }: {
  nodes: GNode[]; edges: GEdge[]; steps: GStep[]; selection: Selection; onSelect: (s: Selection) => void;
  showUnused: boolean; onShowUnused?: (v: boolean) => void; upTo?: number; height?: number; instances?: Record<string, string>; detailed?: boolean;  // detailed：观测台看的，步骤带工具名、参数、耗时和费用
  returns?: Record<string, unknown>;  // 各次工具调用的返回；给了的，步骤下可以展开看
}) {
  const name = useNames(nodes, instances);
  const inRange = (n: GNode) => upTo === undefined || n.step <= upTo;
  const unused = nodes.filter((n) => n.used === false && inRange(n));
  const shown = nodes.filter((n) => inRange(n) && (showUnused || n.used !== false));
  const has = (s: GStep, id: string) => s.nodeIds.some((x) => x === id || (ownerId(x) === id));
  const stepNodes = new Set(selection.step !== undefined ? steps.find((s) => s.step === selection.step)?.nodeIds.map(ownerId) ?? [] : []);
  const nodeSteps = new Set(selection.node ? steps.filter((s) => has(s, selection.node!)).map((s) => s.step) : []);

  const key = shown.map((n) => `${n.id}@${n.step}${n.used}`).join(" ") + "#" + edges.length;
  const { boxes, links, laid } = useMemo(() => {
    const ids = new Set(shown.map((n) => n.id));
    const g = group(shown, edges.filter((e) => ids.has(e[0]) && ids.has(e[4])));
    return { boxes: g.nodes, links: g.links, laid: layout(g.nodes, g.links) };
  }, [key]);
  const at = useGlide(laid.at);
  const [follow, setFollow] = useState(true);  // 手动拖动或缩放后不再自动适应，点“适应画面”恢复
  const [hover, setHover] = useState<string | null>(null);

  const chosen = selection.node ? ownerId(selection.node) : null;
  const active = hover ?? (boxes.some((b) => b.id === chosen) ? chosen : null);
  const touches = (k: Link) => k.a === active || k.b === active;
  const lit = active ? new Set([active, ...links.filter(touches).flatMap((k) => [k.a, k.b])]) : null;

  const flowNodes: Node[] = boxes.map((n) => {
    const hl = stepNodes.has(n.id) || chosen === n.id, small = laid.alone.has(n.id), h = small ? SMALL : H;
    return {
      // 尺寸和连接点直接给定：否则每次更新图库都先隐藏节点再量一遍，画面会闪
      id: n.id, type: "element", position: at(n.id), draggable: false, width: W, height: h, measured: { width: W, height: h }, handles: HANDLES,
      data: { label: (
        <span data-testid={`gnode-${n.id}`} data-hl={String(hl)} onClick={() => onSelect({ node: n.id })} className="gnode-label" title={`${n.kind ?? ""} ${n.name}`}>
          {!small && <><small style={{ color: kindStyle(n.kind).text }}>{n.kind ?? ""}{n.parts.length > 0 && ` · 读了 ${n.parts.length} 个属性`}</small><br /></>}{n.name}
        </span>) },
      className: "gnode",
      style: { borderColor: kindStyle(n.kind).line, background: kindStyle(n.kind).fill, borderWidth: hl ? 3 : 1, borderStyle: n.used === false ? "dashed" : "solid",
               opacity: lit && !lit.has(n.id) ? 0.2 : n.used === false ? 0.6 : 1,
               animationDelay: `${boxes.filter((x) => x.step === n.step).indexOf(n) * 50}ms` },
    };
  });
  if (laid.rest) flowNodes.push({ id: "~rest", type: "note", position: laid.rest, draggable: false, selectable: false, width: W, height: 20,
    measured: { width: W, height: 20 }, data: { label: "没有关联的" } });

  const flowEdges: Edge[] = links.map((k) => {
    const pts = laid.points(k, at), arc = laid.arc(k), on = touches(k), rel = mainRelation(k.rels), color = relationColor(rel);
    // 线从 pts 的起点画到终点；箭头按关系的方向放在哪一头
    const start = at(k.a), first = pts[0], fromA = first.y === start.y + H / 2 && first.x === start.x + W;
    const forward = (fromA ? k.a : k.b) === k.from, marker = { type: MarkerType.ArrowClosed, color, width: 14, height: 14 };
    // 名称写在远离选中元素的一头，免得都挤在它旁边
    const far = k.a === active ? k.b : k.a, p = at(far), side = !arc && p.x > at(k.a === far ? k.b : k.a).x ? -1 : 1;
    return {
      id: k.id, source: k.a, target: k.b, sourceHandle: "out", targetHandle: "in", type: "line", className: "gedge", zIndex: on ? 1 : 0,
      data: { path: curve(pts, arc), labelAt: arc ? { x: p.x + W + 28, y: (pts[0].y + pts[3].y) / 2 } : { x: p.x + (side < 0 ? 0 : W) + side * 34, y: p.y + H / 2 } } satisfies LineData,
      label: on ? k.rels.join("、") : undefined,
      markerEnd: forward || k.back ? marker : undefined, markerStart: !forward || k.back ? { ...marker, orient: "auto-start-reverse" } : undefined,
      style: { stroke: color, strokeWidth: on ? 2.5 : 1.5, opacity: active && !on ? 0.12 : 1 },
    };
  });
  const legend = [...new Set(links.map((k) => mainRelation(k.rels)))];
  const detail = boxes.find((b) => b.id === chosen);

  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      {boxes.length === 0 ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="这些步骤没有读到模型元素" /> : (<>
      <div className="gcanvas" style={{ height }}>
        <ReactFlow nodes={flowNodes} edges={flowEdges} nodeTypes={NODE_TYPES} edgeTypes={EDGE_TYPES} forceColorMode="light"
          nodesDraggable={false} nodesConnectable={false} minZoom={0.1} maxZoom={2} proOptions={{ hideAttribution: true }}
          onNodeClick={(_, n) => { if (n.type === "element") onSelect({ node: n.id }); }} onPaneClick={() => onSelect({})}
          onNodeMouseEnter={(_, n) => { if (n.type === "element") setHover(n.id); }} onNodeMouseLeave={() => setHover(null)}
          onMove={(e) => { if (e) setFollow(false); }}>
          <Fit target={laid.at} on={follow} />
          {!follow && <Panel position="top-right"><Button size="small" onClick={() => setFollow(true)}>适应画面</Button></Panel>}
        </ReactFlow>
      </div>
      {legend.length > 0 && <div className="glegend">
        {legend.map((r) => <span key={r}><i style={{ background: relationColor(r) }} />{r}</span>)}
      </div>}
      {detail && <Detail box={detail} links={links} name={(id) => boxes.find((b) => b.id === id)?.name ?? id} onSelect={onSelect} />}
      </>)}
      {unused.length > 0 && onShowUnused && (
        <Button size="small" type="link" onClick={() => onShowUnused(!showUnused)}>
          {showUnused ? "隐藏未用到的元素" : `另读了 ${unused.length} 个未用到的元素`}
        </Button>
      )}
      <ul className="gsteps">
        {steps.filter((s) => upTo === undefined || s.step <= upTo).map((s) => {
          const st = ACTOR_STYLE[s.actor] ?? ACTOR_STYLE["读取"];
          const hl = selection.step === s.step || nodeSteps.has(s.step), ret = s.ret ? returns?.[s.ret] : undefined;
          return (
            <StepRow key={s.step} n={s.step} title={st.label} hl={hl} onSelect={() => onSelect({ step: s.step })}
              className={`gstep${hl ? " gstep-hl" : ""}${s.actor === "AI" ? " gstep-ai" : ""}${s.running ? " gstep-live" : ""}`}
              more={(s.thinking || ret !== undefined) && <>
                {s.thinking && <Thought text={s.thinking} name={name} raw={detailed} />}
                {ret !== undefined && <pre className="run-json">{JSON.stringify(ret, null, 2)}</pre>}
              </>}>
              <i aria-hidden style={{ background: st.background, color: st.color }}>{st.icon}</i><span>{detailed ? technical(s, name) : phrase(s, name)}
              {detailed ? <small>{s.args ? <code> {JSON.stringify(s.args)}</code> : null}
                {s.ms !== undefined && ` · ${s.ms} ms`}{s.cost !== undefined && ` · ¥${s.cost.toFixed(4)}`}</small>
                : s.actor === "AI" && s.ms !== undefined && <small> {seconds(s.ms)}</small>}</span>
            </StepRow>
          );
        })}
      </ul>
    </Space>
  );
}

/** 一步。有思考内容或工具返回的，点这一行展开，再点收起；第一次展开时才生成内容。 */
function StepRow({ n, title, hl, className, onSelect, more, children }: { n: number; title: string; hl: boolean; className: string; onSelect: () => void; more: ReactNode; children: ReactNode }) {
  const [open, setOpen] = useState(false), [seen, setSeen] = useState(false);
  return (
    <li data-testid={`gstep-${n}`} data-hl={String(hl)} title={title} className={className} onClick={() => { onSelect(); if (more) { setSeen(true); setOpen(!open); } }}>
      {children}
      {more && <button type="button" className="gstep-toggle" aria-expanded={open} aria-label={`${open ? "收起" : "展开"}第 ${n} 步`}>
        <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden><path d="M4.5 2.5 8 6 4.5 9.5" /></svg></button>}
      {more && seen && <div className="fold" data-open={open} inert={!open} title="" onClick={(e) => e.stopPropagation()}><div>{more}</div></div>}
    </li>
  );
}

/** 选中的元素：读到的属性，和它与图上其他元素的关系（按方向写）。 */
function Detail({ box, links, name, onSelect }: { box: Box; links: Link[]; name: (id: string) => string; onSelect: (s: Selection) => void }) {
  const own = links.filter((k) => k.a === box.id || k.b === box.id);
  return (
    <div className="gdetail" data-testid="gdetail">
      <Typography.Text strong>{box.name}</Typography.Text> <Typography.Text type="secondary">{box.kind}{box.ghost && "（只读了属性）"}</Typography.Text>
      {box.parts.length > 0 && <div>属性：{box.parts.map((p) => (
        <Tag key={p.id} className="gpart" onClick={() => onSelect({ node: p.id })}>{p.name.replace(`${box.name}.`, "")}</Tag>))}</div>}
      {own.map((k) => {
        const other = k.a === box.id ? k.b : k.a;
        return (
          <div key={k.id}>
            <span style={{ color: relationColor(mainRelation(k.rels)) }}>{k.back ? "↔" : k.from === box.id ? "→" : "←"}</span> {k.rels.join("、")}{" "}
            <Typography.Link onClick={() => onSelect({ node: other })}>{name(other)}</Typography.Link>
          </div>
        );
      })}
      {own.length === 0 && <Typography.Text type="secondary">和图上其他元素没有直接关系</Typography.Text>}
    </div>
  );
}

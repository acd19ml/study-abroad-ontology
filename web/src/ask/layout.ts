// 推理图的布局（conventions 第 3 节）：元素按类别分列，从左到右是“谁触发、做什么、按什么判断、作用于什么”；
// 列内按相连的元素对齐以减少交叉；跨列的线在中间各列留出通道，不从别的元素背后穿过；没有关联的集中在最下面。
import { columnOf, normalKind } from "../model/kinds";
import type { GEdge, GNode } from "./Graph";

export const W = 160, H = 48, SMALL = 28;  // SMALL：没有关联的只占一行字高
const GAP = 88, ROW = 64, LANE = 20, COL = W + GAP, ROUNDS = 8;
export type XY = { x: number; y: number };
/** 图上的一个元素：对象连同读到的属性、状态（parts）。ghost：对象本身没读过，只读了它的属性。 */
export type Box = GNode & { parts: GNode[]; ghost?: boolean };
/** 两个元素之间的一条线；a 在左或在上，from/to 是关系的方向，back 表示反方向也有关系。 */
export type Link = { id: string; a: string; b: string; from: string; to: string; back: boolean; rels: string[] };
export type Laid = { at: Map<string, XY>; alone: Set<string>; rest: XY | null; points: (k: { a: string; b: string; id: string }, now: (id: string) => XY) => XY[];
  arc: (k: { a: string; b: string }) => boolean };

export const ownerId = (id: string) => id.split("/")[0];

/** 属性、状态收进所属对象；对象关系的两端都在图上时，它就是那条线，不另画元素；两个元素之间的关系合成一条线。 */
export function group(nodes: GNode[], edges: GEdge[]): { nodes: Box[]; links: Link[] } {
  const boxes = new Map<string, Box>();
  const add = (n: GNode) => {
    const id = ownerId(n.id), part = id !== n.id, old = boxes.get(id);
    if (!old) boxes.set(id, part
      ? { id, kind: "业务对象", name: n.name.includes(".") ? n.name.split(".")[0] : n.name, step: n.step, used: n.used, parts: [n], ghost: true }
      : { ...n, kind: normalKind(n.kind), parts: [] });
    else if (part) { old.parts.push(n); if (n.used) old.used = true; }
    else boxes.set(id, { ...n, kind: normalKind(n.kind), used: n.used || old.used, step: Math.min(n.step, old.step), parts: old.parts });
  };
  nodes.forEach(add);
  const links = new Map<string, Link>();
  for (const [f, rel, field, , t] of edges) {
    const from = ownerId(f), to = ownerId(t);
    if (from === to || !boxes.has(from) || !boxes.has(to)) continue;
    if (boxes.get(field)?.kind === "对象关系") boxes.delete(field);
    const id = [from, to].sort().join("|"), old = links.get(id);
    if (!old) links.set(id, { id, a: from, b: to, from, to, back: false, rels: [rel] });
    else {
      if (!old.rels.includes(rel)) old.rels.push(rel);
      if (old.from !== from) old.back = true;
    }
  }
  return { nodes: [...boxes.values()], links: [...links.values()].filter((k) => boxes.has(k.a) && boxes.has(k.b)) };
}

export function layout(nodes: Box[], links: Link[]): Laid {
  const deg = new Map<string, number>();
  for (const k of links) for (const id of [k.a, k.b]) deg.set(id, (deg.get(id) ?? 0) + 1);
  const linked = nodes.filter((n) => deg.has(n.id)), alone = nodes.filter((n) => !deg.has(n.id));
  const used = [...new Set(linked.map((n) => columnOf(n.kind)))].sort((a, b) => a - b);
  const col = new Map(linked.map((n) => [n.id, used.indexOf(columnOf(n.kind))]));

  // 一条线依次经过的格子：起点、中间各列的通道、终点。连到同一个中心元素的线共用通道
  const lane = (c: number, hub: string) => `~${c}|${hub}`;
  const chain = (k: { a: string; b: string }): string[] => {
    const [l, r] = col.get(k.a)! <= col.get(k.b)! ? [k.a, k.b] : [k.b, k.a];
    const hub = deg.get(k.b)! >= deg.get(k.a)! ? k.b : k.a, out = [l];
    for (let c = col.get(l)! + 1; c < col.get(r)!; c++) out.push(lane(c, hub));
    return [...out, r];
  };
  const columns: string[][] = used.map(() => []);
  [...linked].sort((a, b) => a.step - b.step).forEach((n) => columns[col.get(n.id)!].push(n.id));
  const near = new Map<string, string[]>();
  const meet = (a: string, b: string) => { near.set(a, [...(near.get(a) ?? []), b]); near.set(b, [...(near.get(b) ?? []), a]); };
  for (const k of links) {
    const c = chain(k);
    c.forEach((id, i) => {
      if (id.startsWith("~")) { const own = columns[Number(id.slice(1, id.indexOf("|")))]; if (!own.includes(id)) own.push(id); }
      if (i) meet(c[i - 1], id);
    });
  }

  const tall = (id: string) => (id.startsWith("~") ? LANE : ROW);
  const mid = new Map<string, number>();  // 各格子的纵向中心
  const height = Math.max(0, ...columns.map((c) => c.reduce((s, id) => s + tall(id), 0)));
  const stack = (c: string[]) => {
    let y = (height - c.reduce((s, id) => s + tall(id), 0)) / 2;
    for (const id of c) { mid.set(id, y + tall(id) / 2); y += tall(id); }
  };
  columns.forEach(stack);
  for (let i = 0; i < ROUNDS; i++) for (const c of i % 2 ? [...columns].reverse() : columns) {
    const want = new Map(c.map((id) => { const ns = near.get(id) ?? []; return [id, ns.reduce((s, x) => s + mid.get(x)!, 0) / (ns.length || 1)]; }));
    c.sort((a, b) => want.get(a)! - want.get(b)!);
    stack(c);
  }

  const at = new Map<string, XY>();
  columns.forEach((c, i) => c.forEach((id) => at.set(id, { x: i * COL, y: mid.get(id)! - H / 2 })));
  // 没有关联的：在下面排成几列
  const wide = Math.max(used.length, Math.min(4, Math.ceil(alone.length / 3)), 1), top = linked.length ? height + 36 : 0;
  alone.sort((a, b) => a.step - b.step).forEach((n, k) => at.set(n.id, { x: (k % wide) * COL, y: top + Math.floor(k / wide) * (SMALL + 8) }));

  const arc = (k: { a: string; b: string }) => col.get(k.a) === col.get(k.b);
  return {
    at, alone: new Set(alone.map((n) => n.id)), rest: linked.length && alone.length ? { x: 0, y: height + 8 } : null, arc,
    points: (k, now) => {
      const c = chain(k), y = (id: string) => now(id).y + H / 2;
      if (arc(k)) {
        const x = now(c[0]).x + W, bow = 14 + Math.min(24, Math.abs(y(c[0]) - y(c[1])) / 12);
        return [{ x, y: y(c[0]) }, { x: x + bow, y: y(c[0]) }, { x: x + bow, y: y(c[1]) }, { x, y: y(c[1]) }];
      }
      return c.flatMap((id, i) => [...(i ? [{ x: now(id).x, y: y(id) }] : []), ...(i < c.length - 1 ? [{ x: now(id).x + W, y: y(id) }] : [])]);
    },
  };
}

/** 经过各点的平滑曲线：每段水平出、水平进。 */
export function curve(p: XY[], arc: boolean): string {
  if (arc) return `M${p[0].x},${p[0].y} C${p[1].x + 8},${p[1].y} ${p[2].x + 8},${p[2].y} ${p[3].x},${p[3].y}`;
  return p.slice(1).reduce((d, q, i) => {
    const m = (p[i].x + q.x) / 2;
    return `${d} C${m},${p[i].y} ${m},${q.y} ${q.x},${q.y}`;
  }, `M${p[0].x},${p[0].y}`);
}

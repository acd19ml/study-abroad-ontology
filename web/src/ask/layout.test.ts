// 推理图布局：按类别分列、线不穿过元素、没有关联的放最下面、属性收进所属对象。元素都是假的。
import { group, layout, W, H, type Laid } from "./layout";
import type { GEdge, GNode } from "./Graph";

const N = (id: string, kind: string, name = id, step = 1): GNode => ({ id, kind, name, step });
const E = (a: string, rel: string, b: string): GEdge => [a, rel, "f", "", b];
const NODES = [N("o", "业务对象"), N("o2", "业务对象"), N("cap", "业务能力"), N("a1", "业务活动"), N("a2", "业务活动"), N("a3", "业务活动"),
  N("r", "规则"), N("r2", "规则"), N("lone", "业务术语")];
const EDGES = [E("a1", "所属", "cap"), E("a2", "所属", "cap"), E("a3", "所属", "cap"), E("a1", "输入输出", "o"), E("a2", "输入输出", "o"),
  E("a3", "输入输出", "o"), E("r", "约束", "a1"), E("r2", "约束", "a3"), E("r", "条件引用", "o"), E("r2", "条件引用", "o2")];
const run = (nodes: GNode[], edges: GEdge[]): Laid => { const g = group(nodes, edges); return layout(g.nodes, g.links); };

/** 沿路径取点，数落在别的元素方框里的。 */
function crossings(l: Laid, links: { id: string; a: string; b: string }[], ids: string[]): string[] {
  const bad: string[] = [];
  for (const k of links) {
    const pts = l.points(k, (id) => l.at.get(id)!);
    for (let i = 1; i < pts.length; i++) for (let t = 0; t <= 1; t += 0.05) {
      const s = t * t * (3 - 2 * t);
      const x = pts[i - 1].x + (pts[i].x - pts[i - 1].x) * t, y = pts[i - 1].y + (pts[i].y - pts[i - 1].y) * s;
      for (const id of ids) {
        if (id === k.a || id === k.b) continue;
        const p = l.at.get(id)!;
        if (x > p.x && x < p.x + W && y > p.y && y < p.y + H) bad.push(`${k.id} 穿过 ${id}`);
      }
    }
  }
  return [...new Set(bad)];
}

test("elements stand in columns by kind, and empty columns take no room", () => {
  const x = (id: string) => run(NODES, EDGES).at.get(id)!.x;
  expect(x("cap")).toBeLessThan(x("a1"));
  expect(x("a1")).toBe(x("a3"));
  expect(x("a1")).toBeLessThan(x("r"));
  expect(x("r")).toBeLessThan(x("o"));
  const few = run([N("a1", "业务活动"), N("o", "业务对象")], [E("a1", "输入输出", "o")]);
  expect(few.at.get("a1")!.x).toBe(0);
  expect(few.at.get("o")!.x).toBeLessThan(2 * W);
});

test("no line runs through an element it does not belong to, and elements do not overlap", () => {
  const g = group(NODES, EDGES), l = layout(g.nodes, g.links), ids = g.nodes.map((n) => n.id);
  expect(crossings(l, g.links, ids)).toEqual([]);
  for (const a of ids) for (const b of ids) if (a < b) {
    const p = l.at.get(a)!, q = l.at.get(b)!;
    expect(Math.abs(p.x - q.x) >= W || Math.abs(p.y - q.y) >= H).toBe(true);
  }
});

test("elements without any relation go below everything else", () => {
  const l = run(NODES, EDGES);
  for (const n of NODES) if (n.id !== "lone") expect(l.at.get("lone")!.y).toBeGreaterThan(l.at.get(n.id)!.y);
});

test("attributes are folded into their object, with their relations", () => {
  const g = group([N("a1", "业务活动"), N("o/x", "记录属性", "甲单.颜色"), N("o/y", "记录属性", "甲单.重量")], [E("a1", "条件引用", "o/x")]);
  const o = g.nodes.find((n) => n.id === "o")!;
  expect([o.name, o.kind, o.parts.map((p) => p.id)]).toEqual(["甲单", "业务对象", ["o/x", "o/y"]]);
  expect(g.links.map((k) => [k.from, k.to, k.rels])).toEqual([["a1", "o", ["条件引用"]]]);
});

test("two elements get one line that keeps every relation; a relation element becomes the line itself", () => {
  const g = group([N("a1", "业务活动"), N("o", "业务对象"), N("o2", "业务对象"), N("rel1", "对象关系")],
    [E("a1", "输入输出", "o"), E("a1", "条件引用", "o"), E("a1", "输入输出", "o"), ["o", "组合", "rel1", "", "o2"]]);
  expect(g.links.map((k) => k.rels)).toEqual([["输入输出", "条件引用"], ["组合"]]);
  expect(g.nodes.map((n) => n.id)).toEqual(["a1", "o", "o2"]);
});

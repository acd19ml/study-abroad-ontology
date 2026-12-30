// 一问的回答（回答协议 docs/design/implementation/modules/ask_ai/ask-ai-answer.md 第 2～4 节）：系统推送的卡片、比较表、点选组件，模型的文字段。
// 文字中的 [[n]] 换成引用到的值（行内微组件），长的换成写着来源的小标签，指上去看内容；解析不到的标“无依据”。不渲染模型给的 HTML。
import type { ReactNode } from "react";
import { Card, Collapse, Descriptions, Popover, Progress, Radio, Space, Table, Tag, Typography } from "antd";
import Markdown from "react-markdown";
import { ElementName } from "../model/labels";
import { localTime } from "../model/time";
import type { GNode, GStep } from "./Graph";
import { Go, OpenLink, openValue } from "./Open";
import { seconds, sourceName, useNames, type NameOf } from "./steps";

export type Ref = { n: number; ref: string; ok: boolean; source: string; value: unknown };
export type Instance = { 类型: string; id: string; 名称?: string };
export type Part =
  | { type: "card"; card: string; category: string; metric: string; object: Record<string, unknown> | null; value: unknown; basis: Record<string, unknown> }
  | { type: "table"; table: string; category: string; metric: string; rows: { card: string; object: Record<string, unknown> | null }[] }
  | { type: "choices"; object_type: string; instances: Instance[]; note?: string }
  | { type: "component"; id?: string; component: string; name: string; data: unknown; at: string }
  | { type: "text"; para: number; markdown: string; refs: Ref[] };
export type Step = { step: number; actor: string; node: string; status: string; args?: unknown; ret?: string };

const show = (v: unknown): string =>
  v == null ? "未录入" : Array.isArray(v) ? v.map(show).join("、") : typeof v === "object" ? JSON.stringify(v) : String(v);

/** 对象：类型是元素编号时显示名称；假设情境标“假设”。open：后面跟“在页面中打开”。 */
export function ObjectRef({ o, names, open }: { o: Record<string, unknown> | null; names: Record<string, string>; open?: boolean }) {
  if (!o) return null;
  const type = String(o["类型"] ?? "");
  const kind = type.includes(".") ? <ElementName id={type} /> : <span>{type}</span>;
  if (o["假设"]) return <span>{kind}（假设）</span>;
  const id = o["id"] as string | undefined;
  const name = (o["名称"] as string | undefined) ?? (id ? names[id] : undefined);
  return <span>{kind}{id ? ` · ${name ?? id.slice(0, 8)}` : ""}{open && id && <> <OpenLink type={type} id={id} /></>}</span>;
}

const MISSING = "需要补充";
/** 系统产生的结果都标“系统判定”，与“AI 归纳”分开（US-1804-AC1）；不是判定的再写明是哪一种。 */
const Origin = ({ category }: { category: string }) => <Tag color="blue">{["系统判定", ...(category === "判定" ? [] : [category])].join(" · ")}</Tag>;

function Basis({ c }: { c: Extract<Part, { type: "card" }> }) {
  return <Descriptions size="small" column={1} items={Object.entries(c.basis ?? {}).map(([k, v]) => (
    { key: k, label: k, children: <pre className="ask-basis">{show(v)}</pre> }))} />;
}

function CardView({ c, names }: { c: Extract<Part, { type: "card" }>; names: Record<string, string> }) {
  const missing = c.basis?.[MISSING] as string[] | undefined;
  return (
    <Card size="small" data-testid={`card-${c.card}`} style={{ maxWidth: 560 }}
      title={<Space><Origin category={c.category} /><ElementName id={c.metric} /></Space>}>
      <Space direction="vertical" style={{ width: "100%" }}>
        <ObjectRef o={c.object} names={names} open />
        <Typography.Text strong style={{ fontSize: 16 }}>{show(c.value)}</Typography.Text>
        {missing && missing.length > 0 && <Typography.Text type="warning">缺：{missing.map((x) => x.replace(/^参数\./, "")).join("、")}
          {c.object?.id ? <> <OpenLink type={c.object["类型"]} id={c.object.id}>去补录</OpenLink></> : null}</Typography.Text>}
        {Object.keys(c.basis ?? {}).length > 0 && <Collapse size="small" items={[{ key: "b", label: "依据", children: <Basis c={c} /> }]} />}
      </Space>
    </Card>
  );
}

function TableView({ t, cards, names }: { t: Extract<Part, { type: "table" }>; cards: Record<string, Extract<Part, { type: "card" }>>; names: Record<string, string> }) {
  const value = (r: { card: string }) => show(cards[r.card]?.value);
  return (
    <Card size="small" data-testid={`table-${t.table}`} title={<Space><Origin category={t.category} /><Tag color="purple">比较</Tag><ElementName id={t.metric} /></Space>}>
      <Table size="small" pagination={false} rowKey="card" dataSource={t.rows} columns={[
        { title: "对象", key: "o", render: (_, r) => <ObjectRef o={r.object} names={names} open /> },
        { title: "结果", key: "v", width: 110, filters: [...new Set(t.rows.map(value))].map((v) => ({ text: v, value: v })), onFilter: (v, r) => value(r) === v,
          render: (_, r) => !cards[r.card] ? "—" : (
            <Popover trigger="click" title="依据" content={<div className="ask-pop"><Basis c={cards[r.card]} /></div>}>
              <button type="button" className="ask-cell">{value(r)}</button></Popover>) },
      ]} />
    </Card>
  );
}

/** 依据的内容：对象按“项 值”逐行写，不显示成代码。 */
export function Value({ v }: { v: unknown }) {
  if (v && typeof v === "object" && !Array.isArray(v)) {
    const o = v as Record<string, unknown>;
    if (o["名称"]) return <span>{String(o["名称"])}</span>;
    return <dl className="ask-value">{Object.entries(o).map(([k, x]) => <div key={k}><dt>{k}</dt><dd><Value v={x} /></dd></div>)}</dl>;
  }
  if (Array.isArray(v) && v.some((x) => x && typeof x === "object")) return <>{v.map((x, k) => <div key={k}><Value v={x} /></div>)}</>;
  return <span>{show(v)}</span>;
}

const SHORT = 24;  // 不超过这么多字的值直接写在句子里，更长的和成组的只放一个小标签
/** 引用写在句子里的样子：文字，或小标签（pill）。 */
function inline(r: Ref): string | null {
  const v = r.value;
  if (v && typeof v === "object") {
    const o = v as Record<string, unknown>;
    return !Array.isArray(v) && ("名称" in o || "id" in o) ? String(o["名称"] ?? o["id"]) : null;
  }
  const t = show(v);
  return t.length <= SHORT ? t : null;
}

/** “是”“否”单独读不出说的是什么：补上项名。前面的文字已经写了项名，或以冒号、左括号结尾的，不重复。后端同一写法见 server/answer_text.py。 */
function yesNo(r: Ref, before: string): string | null {
  if (r.value !== "是" && r.value !== "否") return null;
  const name = r.ref.split(".").at(-1) ?? "", said = before.trimEnd();
  if (!/[\u4e00-\u9fff]/.test(name) || /[：:（(]$/.test(said)) return r.value;
  return said.endsWith(name) ? `：${r.value}` : `${name}：${r.value}`;
}

/** 本问中出现过的对象实例：编号 -> 名称（引用和点选里带着）。 */
export function instancesIn(parts: Part[]): Record<string, string> {
  const all = parts.flatMap((p): unknown[] => (p.type === "text" ? p.refs.map((r) => r.value) : p.type === "choices" ? p.instances : []));
  return Object.fromEntries((all as (Partial<Instance> | null)[]).flatMap((v) => (v && typeof v === "object" && v.id && v.名称 ? [[v.id, v.名称]] : [])));
}

function Cite({ r, pill, source, said, onClick }: { r: Ref | undefined; pill: boolean; source: string; said?: string | null; onClick?: () => void }) {
  if (!r || !r.ok) return <span data-testid={`cite-${r?.n ?? "x"}`} className="ask-cite ask-cite-bad" onClick={onClick}>无依据</span>;
  const text = pill ? null : said ?? inline(r);
  return (
    <Popover mouseEnterDelay={0.3} content={<div className="ask-pop"><Typography.Text type="secondary">{source}</Typography.Text><div><Value v={r.value} />{" "}<Go to={openValue(r.value)} /></div></div>}>
      <span data-testid={`cite-${r.n}`} className={text === null ? "ask-cite ask-pill" : "ask-cite"} onClick={onClick}>{text ?? source}</span>
    </Popover>
  );
}

/** 文字已经写出了引用的值，后面又跟着引用的，把引用并到那几个字上，不重复一遍。 */
function merge(markdown: string, refs: Ref[]): string {
  return refs.reduce((md, r) => {
    const t = r.ok ? inline(r) : null, mark = `[[${r.n}]]`, at = md.indexOf(mark);
    if (!t || at < 0) return md;
    const before = md.slice(0, at), most = /[”"」』）)*\s]*$/.exec(before)![0].length;
    for (let k = 0; k <= most; k++) for (const said of [t, t.split(" · ")[0]]) {
      const body = before.slice(0, before.length - k);
      if (body.endsWith(said)) return body.slice(0, -said.length) + mark + before.slice(before.length - k).trimEnd() + md.slice(at + mark.length);
    }
    return md;
  }, markdown);
}

function TextView({ t, steps, name, onCite }: { t: Extract<Part, { type: "text" }>; steps: GStep[]; name: NameOf; onCite?: (para: number, n: number) => void }) {
  const refs = Object.fromEntries(t.refs.map((r) => [r.n, r]));
  const long = (n: string) => { const r = refs[Number(n)]; return r?.ok && (inline(r) ?? "x".repeat(SHORT + 1)).length > SHORT; };
  const merged = merge(t.markdown, t.refs);
  const said = Object.fromEntries(t.refs.map((r) => [r.n, yesNo(r, merged.split(`[[${r.n}]]`)[0])]));
  const md = merged
    .replace(/[（(]\s*\[\[(\d+)\]\]\s*[）)]/g, (all, n) => (long(n) ? `[${n}](#pill-${n})` : all))  // 括号里只有一个长引用：换成小标签
    .replace(/\[\[(\d+)\]\]/g, "[$1](#cite-$1)");
  const kind = (r: Ref) => { const v = r.value as Record<string, unknown> | null; return v && typeof v === "object" && v["名称"] && v["类型"] ? name(v["类型"]) ?? String(v["类型"]) : null; };
  return (
    <div className="ask-text">
      <Markdown skipHtml components={{
        a: ({ href, children }) => {
          if (!/^#(cite|pill)-/.test(href ?? "")) return <span>{children}</span>;
          const n = Number(href!.slice(6)), r = refs[n];
          return <Cite r={r} pill={href!.startsWith("#pill")} said={said[n]} source={r ? kind(r) ?? sourceName(r.ref, steps, name) : ""} onClick={() => onCite?.(t.para, n)} />;
        },
      }}>{md}</Markdown>
    </div>
  );
}

/** 业务组件由页面给出（平台不认识业务内容）：显示的是回答当时的数据，要看现在的去页面。 */
export type Components = Record<string, { view: (data: any) => ReactNode; path: (data: any) => string; filters?: Record<string, string>;
  edit?: (data: any, onChange: (values: Record<string, unknown>) => void) => ReactNode }>;
/** 用户在一个组件上改过的筛选；下一问带上它。 */
export type Narrowed = { part: string; component: string; name: string; values: Record<string, unknown> };
/** 筛选的一句话，写法与后端保存的相同。 */
export const narrowedText = (filters: Record<string, unknown>) =>
  Object.entries(filters).filter(([, v]) => v != null && v !== "").map(([k, v]) => `${k}：${v === true ? "是" : v === false ? "否" : v}`).join(" · ") || "全部";
function ComponentView({ p, components, onNarrow }: { p: Extract<Part, { type: "component" }>; components: Components; onNarrow?: (n: Narrowed) => void }) {
  const c = components[p.component];
  return (
    <section data-testid={`component-${p.component}`} aria-label={p.name} style={{ maxWidth: 760 }}>
      {c?.edit && onNarrow && p.id ? c.edit(p.data, (values) => onNarrow({ part: p.id!, component: p.component, name: p.name, values })) : c ? c.view(p.data) : <Typography.Text type="secondary">这个版本不能显示“{p.name}”</Typography.Text>}
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>{localTime(p.at)}的数据{c && <> · <a href={c.path(p.data)} target="_blank" rel="noreferrer">查看最新</a></>}</Typography.Text>
    </section>
  );
}

/** 答完后的小结，只占一行：查了几项、用了多久；点开在侧栏看每一步。生成中的见 Live.tsx。 */
export function Process({ steps, onOpen }: { steps: GStep[]; onOpen: () => void }) {
  const tools = steps.filter((s) => s.actor !== "AI").length, again = steps.reduce((t, s) => t + (s.retries ?? 0), 0);
  const ms = steps.reduce((t, s) => t + (s.ms ?? 0), 0);
  const text = `${tools ? `查了 ${tools} 项` : "直接回答"}${ms ? ` · 用时 ${seconds(ms)}` : ""}${again ? ` · 重试 ${again} 次` : ""}`;
  return <button type="button" className="ask-process" onClick={onOpen}><span>{text}</span><i aria-hidden>›</i></button>;
}

export function Answer({ parts, steps, nodes, progress, status, onChoose, chosen, names, onCite, onNarrow, components = {} }: {
  parts: Part[]; steps?: GStep[]; nodes?: GNode[]; progress?: { done: number; total: number } | null; status: string;
  components?: Components; onChoose?: (i: Instance) => void; chosen?: string[]; names: Record<string, string>; onCite?: (para: number, n: number) => void; onNarrow?: (n: Narrowed) => void;
}) {
  const name = useNames(nodes, { ...instancesIn(parts), ...names });
  const cards = Object.fromEntries(parts.filter((p) => p.type === "card").map((p) => [(p as { card: string }).card, p])) as Record<string, Extract<Part, { type: "card" }>>;
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      {progress && progress.done < progress.total && <Progress percent={Math.round((progress.done / progress.total) * 100)} size="small" />}
      {parts.map((p, k) => {
        if (p.type === "card") return <CardView key={k} c={p} names={names} />;
        if (p.type === "table") return <TableView key={k} t={p} cards={cards} names={names} />;
        if (p.type === "component") return <ComponentView key={k} p={p} components={components} onNarrow={onNarrow} />;
        if (p.type === "choices") return (
          <Card key={k} size="small" data-testid="choices" title={p.note ?? "选一个"} className="ask-choices">
            <Radio.Group value={p.instances.find((i) => chosen?.includes(i.id))?.id ?? null} disabled={!onChoose}
              onChange={(e) => onChoose?.(p.instances.find((i) => i.id === e.target.value)!)}>
              {p.instances.map((i) => <Radio key={i.id} value={i.id}><ObjectRef o={i} names={names} open /></Radio>)}
            </Radio.Group>
            {onChoose && <Typography.Text type="secondary">点选后成为当前对象，再点发送</Typography.Text>}
          </Card>
        );
        return <div key={k}>{parts[k - 1]?.type !== "text" && <div className="ask-by">AI 归纳</div>}
          <TextView t={p} steps={steps ?? []} name={name} onCite={onCite} /></div>;
      })}
      {status === "stopped" && <Typography.Text type="secondary">已停止</Typography.Text>}
    </Space>
  );
}

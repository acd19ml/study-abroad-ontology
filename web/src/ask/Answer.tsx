// 一问的回答（回答协议 docs/design/ask-ai-answer.md 第 2～4 节）：系统推送的卡片、比较表、点选组件，模型的文字段。
// 文字中的 [[n]] 换成引用到的值（行内微组件），悬停看来源；解析不到的标“无依据”。不渲染模型给的 HTML。
import { Card, Collapse, Descriptions, Progress, Space, Table, Tag, Tooltip, Typography } from "antd";
import Markdown from "react-markdown";
import { ElementName } from "../model/labels";

export type Ref = { n: number; ref: string; ok: boolean; source: string; value: unknown };
export type Instance = { 类型: string; id: string; 名称?: string };
export type Part =
  | { type: "card"; card: string; category: string; metric: string; object: Record<string, unknown> | null; value: unknown; basis: Record<string, unknown> }
  | { type: "table"; table: string; category: string; metric: string; rows: { card: string; object: Record<string, unknown> | null }[] }
  | { type: "choices"; object_type: string; instances: Instance[]; note?: string }
  | { type: "text"; para: number; markdown: string; refs: Ref[] };
export type Step = { step: number; actor: string; node: string; status: string; args?: unknown; ret?: string };

const show = (v: unknown): string =>
  v == null ? "未录入" : Array.isArray(v) ? v.map(show).join("、") : typeof v === "object" ? JSON.stringify(v) : String(v);

/** 对象：类型是元素编号时显示名称；假设情境标“假设”。 */
export function ObjectRef({ o, names }: { o: Record<string, unknown> | null; names: Record<string, string> }) {
  if (!o) return null;
  const type = String(o["类型"] ?? "");
  const kind = type.includes(".") ? <ElementName id={type} /> : <span>{type}</span>;
  if (o["假设"]) return <span>{kind}（假设）</span>;
  const id = o["id"] as string | undefined;
  const name = (o["名称"] as string | undefined) ?? (id ? names[id] : undefined);
  return <span>{kind}{id ? ` · ${name ?? id.slice(0, 8)}` : ""}</span>;
}

function CardView({ c, names }: { c: Extract<Part, { type: "card" }>; names: Record<string, string> }) {
  const basis = Object.entries(c.basis ?? {});
  return (
    <Card size="small" data-testid={`card-${c.card}`} style={{ maxWidth: 560 }}
      title={<Space><Tag color="blue">{c.category}</Tag><ElementName id={c.metric} /></Space>}>
      <Space direction="vertical" style={{ width: "100%" }}>
        <ObjectRef o={c.object} names={names} />
        <Typography.Text strong style={{ fontSize: 16 }}>{show(c.value)}</Typography.Text>
        {basis.length > 0 && (
          <Collapse size="small" items={[{ key: "b", label: "依据", children: (
            <Descriptions size="small" column={1} items={basis.map(([k, v]) => ({ key: k, label: k, children: <pre className="ask-basis">{show(v)}</pre> }))} />
          ) }]} />
        )}
      </Space>
    </Card>
  );
}

function TableView({ t, cards, names }: { t: Extract<Part, { type: "table" }>; cards: Record<string, Extract<Part, { type: "card" }>>; names: Record<string, string> }) {
  return (
    <Card size="small" data-testid={`table-${t.table}`} title={<Space><Tag color="purple">比较</Tag><ElementName id={t.metric} /></Space>}>
      <Table size="small" pagination={false} rowKey="card" dataSource={t.rows} columns={[
        { title: "对象", key: "o", render: (_, r) => <ObjectRef o={r.object} names={names} /> },
        { title: "结果", key: "v", render: (_, r) => show(cards[r.card]?.value) },
      ]} />
    </Card>
  );
}

/** 引用处显示引用到的值：焦点和实例显示名称，元素显示名称，业务值显示取值；悬停看来源路径。 */
function Cite({ r }: { r: Ref | undefined }) {
  if (!r || !r.ok) return <span data-testid={`cite-${r?.n ?? "x"}`} className="ask-cite ask-cite-bad">无依据</span>;
  const v = r.value as Record<string, unknown> | null;
  const text = v && typeof v === "object" && !Array.isArray(v) && ("名称" in v || "id" in v)
    ? String(v["名称"] ?? v["id"]) : show(r.value);
  return (
    <Tooltip title={`来源：${r.ref}`}>
      <span data-testid={`cite-${r.n}`} className={`ask-cite ask-cite-${r.source}`}>{text}</span>
    </Tooltip>
  );
}

function TextView({ t }: { t: Extract<Part, { type: "text" }> }) {
  const refs = Object.fromEntries(t.refs.map((r) => [r.n, r]));
  const md = t.markdown.replace(/\[\[(\d+)\]\]/g, "[$1](#cite-$1)");
  return (
    <div className="ask-text">
      <Markdown skipHtml components={{
        a: ({ href, children }) => href?.startsWith("#cite-") ? <Cite r={refs[Number(href.slice(6))]} /> : <span>{children}</span>,
      }}>{md}</Markdown>
    </div>
  );
}

export function Answer({ parts, steps, progress, status, failed, onChoose, names }: {
  parts: Part[]; steps?: Step[]; progress?: { done: number; total: number } | null; status: string; failed?: string | null;
  onChoose?: (i: Instance) => void; names: Record<string, string>;
}) {
  const cards = Object.fromEntries(parts.filter((p) => p.type === "card").map((p) => [(p as { card: string }).card, p])) as Record<string, Extract<Part, { type: "card" }>>;
  const done = steps?.filter((s) => s.status === "running").length ?? 0;  // 已开始的步数（模型自身的步骤没有完成事件）
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      {steps && steps.length > 0 && (
        <Collapse size="small" items={[{ key: "s", label: `过程（${done} 步）${status === "generating" ? " · 进行中" : ""}`, children: (
          <ol className="ask-steps">{steps.filter((s) => s.status === "running").map((s) => (
            <li key={s.step}>{s.actor} · {s.node}{s.args ? <code> {JSON.stringify(s.args)}</code> : null}</li>
          ))}</ol>
        ) }]} />
      )}
      {progress && progress.done < progress.total && <Progress percent={Math.round((progress.done / progress.total) * 100)} size="small" />}
      {parts.map((p, k) => {
        if (p.type === "card") return <CardView key={k} c={p} names={names} />;
        if (p.type === "table") return <TableView key={k} t={p} cards={cards} names={names} />;
        if (p.type === "choices") return (
          <Space key={k} wrap data-testid="choices">
            {p.note && <span>{p.note}</span>}
            {p.instances.map((i) => (
              <Tag.CheckableTag key={i.id} checked={false} onChange={() => onChoose?.(i)}>
                <ObjectRef o={i} names={names} />
              </Tag.CheckableTag>
            ))}
          </Space>
        );
        return <TextView key={k} t={p} />;
      })}
      {status === "stopped" && <Typography.Text type="secondary">已停止</Typography.Text>}
      {status === "failed" && <Typography.Text type="danger">回答失败{failed ? `：${failed}` : ""}，可以重发</Typography.Text>}
    </Space>
  );
}

// 工作台（画板“R1 工作台”；web.md 第 3 节）：汇总各模块的事项。提供方给出类别、来源记录、站内入口和数据，
// 这里写明发生了什么、接下来怎么做。同一对象同一类别的事项合成一行（如一个项目的多个待核对项）。
import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Alert, Button, Card, Empty, Segmented, Table, Tag, Typography } from "antd";
import { get, post } from "../api";
import { MemberValue } from "../model/labels";
import { localDay as day } from "../model/time";
import { RejectionNote, type Rejected } from "../model/actions";
import { AppStatus, RoundWindow, type Application } from "./ApplicationDetail";
import { ItemName } from "./ProgramDetail";
import { Basis } from "./PsDocument";
import { STATUS_COLOR, STEPS, type Next } from "./steps";
import { PageFrame, PageLoading } from "./PageFrame";

type Draft = { version_no: number; origin: string; word_count: number; char_count: number; reviewed: boolean; basis: Record<string, unknown> | null };
type ItemData = Partial<Draft> & { waiting?: string[]; count?: number; reason?: string; page?: string | null; where?: "portal" | "site";
  changes?: { item: string; old_value: string | null; new_value: string | null; synced_at: string }[] };
type Item = { source: string; category: string; kind: string; record: string; item?: string | null; at?: string; title: string;
  link: string; note?: string | null; data?: ItemData };
export type Data = { items: Item[]; missing_sources: string[] };
type Group = { category: string; link: string; title: string; at?: string; items: Item[] };

const DRAFT = "稿件", LIST = "申请材料清单", REQUIREMENT = "项目要求", FACTS = "背景事实";
type Kind = { name: string; color?: string; tab: string; action: string; what: (g: Group) => ReactNode; next: (g: Group) => ReactNode };

const draftName = (d: ItemData) => <><MemberValue object="obj.apply.ps_version" member="origin" value={d.origin} />的第 {d.version_no} 稿</>;
const names = (items: Item[]) => items.map((x, i) => <span key={x.record}>{i > 0 && "、"}<ItemName item={x.item!} /></span>);
/** 一组待核对项最早和最近的发现日期。 */
const when = (items: Item[]) => { const d = [...new Set(items.flatMap((x) => (x.at ? [day(x.at)] : [])))].sort(); return d.length ? `发现于 ${d.length > 1 ? `${d[0]} 至 ${d.at(-1)}` : d[0]}` : ""; };
const at = (g: Group, where: string) => g.items.filter((x) => x.data?.where === where);

// 先后即显示的先后：已经定稿又作废的最急，要求的核对排在后面
const KINDS: Record<string, Kind> = {
  final_voided: { name: "定稿作废", color: "red", tab: DRAFT, action: "打开稿件",
    what: ({ items: [x] }) => <>已定稿的第 {x.data!.version_no} 稿重新检查超出上限：{x.data!.word_count} 词 · {x.data!.char_count} 字符 <Basis basis={x.data!.basis ?? undefined} /></>,
    next: () => "最终确认作废，清单中这一项的确认已清空；请学生压缩后上传新稿" },
  check_failed: { name: "检查不合格", color: "red", tab: DRAFT, action: "打开稿件",
    what: ({ items: [x] }) => <>{draftName(x.data!)}超出上限：{x.data!.word_count} 词 · {x.data!.char_count} 字符 <Basis basis={x.data!.basis ?? undefined} /></>,
    next: () => "请学生压缩后重新上传；不合格的版本记不了定稿" },
  checklist_unconfirmed: { name: "清单待确认", color: "orange", tab: LIST, action: "记录确认",
    what: ({ items: [x] }) => <>申请材料清单已发出，还有 {x.data!.waiting!.length} 项没确认：{x.data!.waiting!.join("、")}</>,
    next: () => "客户在微信回复后逐项记下，记齐就可以递交" },
  awaiting_final: { name: "待学生确认", color: "green", tab: DRAFT, action: "打开稿件",
    what: ({ items: [x] }) => <>第 {x.data!.version_no} 稿检查合格，{x.data!.reviewed ? "学生已核对，等学生说定稿" : "等学生核对"}</>,
    next: ({ items: [x] }) => x.data!.reviewed ? "学生在微信说定稿后，点“学生已定稿”" : "发给学生核对，核对后点“学生已核对”" },
  facts_draft: { name: "草稿待确认", color: "orange", tab: FACTS, action: "去确认",
    what: ({ items }) => <>提取出的背景事实还有 {items.reduce((n, x) => n + (x.data!.count ?? 0), 0)} 条没处理</>, next: () => "逐条确认、修改或丢弃后才保存" },
  requirement_changed: { name: "要求有变化", color: "orange", tab: REQUIREMENT, action: "查看项目",
    what: ({ items: [x] }) => x.data!.changes!.map((c) => <div key={`${c.item}${c.synced_at}`}><ItemName item={c.item} />：{c.old_value || "—"} → {c.new_value || "—"}</div>),
    next: () => "核对对稿件和清单有没有影响，看过后点“已知悉”" },
  requirement_conflict: { name: "要求有冲突", color: "orange", tab: REQUIREMENT, action: "去确认",
    what: (g) => <>官网与手动修正不一致：{names(g.items)}</>, next: () => "在网申系统核实后选定；确认前按手动修正" },
  fetch_failed: { name: "官网没取到", tab: REQUIREMENT, action: "查看", what: (g) => g.items.map((x) => x.note).join("；"),
    next: () => "原有的要求照常使用；以后同步成功即消失" },
  requirement_pending: { name: "要求待核对", tab: REQUIREMENT, action: "去核对",
    what: (g) => (["portal", "site"] as const).filter((w) => at(g, w).length).map((w) => (
      <div key={w}>{names(at(g, w))}
        <div><Typography.Text type="secondary">{[...new Set(at(g, w).map((x) => x.data!.reason))].join("；")}。
          {w === "portal" ? "没写不等于没有限制，在网申系统看到后补充" : "对照官网核对，确认或更正"}。{when(at(g, w))}
          {[...new Set(at(g, w).flatMap((x) => x.data!.page ?? []))].map((u, i) => <Typography.Link key={u} href={u} target="_blank" rel="noreferrer"> 来源页面{i > 0 && i + 1}</Typography.Link>)}</Typography.Text></div></div>)),
    next: () => null },
};
const ORDER = Object.keys(KINDS);
const URGENT = new Set<string | undefined>(["red", "orange"]);  // 要顾问动手的，入口用主按钮

function groups(items: Item[]): Group[] {
  const out = new Map<string, Group>();
  for (const x of items) {
    const k = `${x.category}|${x.link}|${x.title}`;
    const g = out.get(k) ?? { category: x.category, link: x.link, title: x.title, at: x.at, items: [] };
    g.items.push(x);
    out.set(k, g);
  }
  return [...out.values()].filter((g) => KINDS[g.category])
    .sort((a, b) => ORDER.indexOf(a.category) - ORDER.indexOf(b.category) || (b.at ?? "").localeCompare(a.at ?? ""));
}

/** 待处理有几行，和工作台列表的合并方式一致；侧边栏用。 */
export const countItems = (d: Data | null) => groups(d?.items ?? []).length;

export function Workbench({ onCount }: { onCount?: (n: number) => void }) {
  const [data, setData] = useState<Data | null>(null);
  const [tab, setTab] = useState("全部");
  const [rejected, setRejected] = useState<Rejected | null>(null);
  const [apps, setApps] = useState<Active[] | null>(null);
  useEffect(() => { get<{ applications: Active[] }>("/api/active-applications").then((x) => setApps(x?.applications ?? [])); }, []);
  const load = () => get<Data>("/api/workbench-items").then((x) => { setData(x ?? { items: [], missing_sources: ["工作台"] }); onCount?.(countItems(x)); });
  useEffect(() => { load(); }, []);
  // 记到页面上看到的最近一条：看的时候又同步出来的新变化不会被一并点掉（Q-260）
  const acknowledge = async (g: Group) => {
    const [ok, r] = await post<Rejected>(`/api/applications/${g.items[0].record}/acknowledge-requirement-changes`, { seen_until: g.at });
    setRejected(ok ? null : r);
    if (ok) load();
  };
  if (!data) return <PageLoading />;
  const all = groups(data.items);
  const shown = all.filter((g) => tab === "全部" || KINDS[g.category].tab === tab);
  return (
    <PageFrame title="工作台" subtitle={<>{new Date().toLocaleDateString("zh-CN", { month: "long", day: "numeric" })}
      {apps && ` · ${new Set(apps.map((a) => a.student_id)).size} 位学生 · ${apps.length} 个进行中的申请`}</>}>
      {data.missing_sources.length > 0 && (
        <Alert type="warning" showIcon message={`部分来源未取到：${data.missing_sources.join("、")}`} />
      )}
      <Card title={`待我处理 · ${all.length}`} extra={<Segmented value={tab} onChange={(v) => setTab(String(v))} options={["全部", DRAFT, LIST, REQUIREMENT, FACTS]} />}>
        <Table<Group> size="small" rowKey={(g) => `${g.category}|${g.link}|${g.title}`} dataSource={shown} pagination={{ pageSize: 10, hideOnSinglePage: true }}
          locale={{ emptyText: <Empty description="暂无待处理事项" /> }} columns={[
            { title: "类别", width: 120, render: (_, g) => <Tag color={KINDS[g.category].color}>{KINDS[g.category].name}</Tag> },
            { title: "事项", render: (_, g) => <>{KINDS[g.category].what(g)}<div><Typography.Text type="secondary">{KINDS[g.category].next(g)}</Typography.Text></div></> },
            { title: "学生 · 项目", width: 280, render: (_, g) => g.title },
            { title: "", width: 110, align: "right", render: (_, g) => <>
              <Link to={g.link} className={URGENT.has(KINDS[g.category].color) ? "row-action row-action-main" : "row-action"}>{KINDS[g.category].action}</Link>
              {g.category === "requirement_changed" && <Button size="small" type="link" onClick={() => acknowledge(g)}>已知悉</Button>}</> },
          ]} />
        <RejectionNote r={rejected} />
      </Card>
      <ActiveApplications apps={apps} />
    </PageFrame>
  );
}

export type Active = Application & { title: string; link: string; days_left: number | null; draft: { version_no: number; status: string; reviewed: boolean } | null;
  next_round: { round_name: string; closes_on: string } | null; next: Next };

/** 进行中的申请：还没递交的，后端已按目标批次的截止日期排好。 */
function ActiveApplications({ apps }: { apps: Active[] | null }) {
  return (
    <Card title="进行中的申请 · 按目标批次的截止日期"
      extra={<Typography.Text type="secondary">已放弃的不在这里，可在学生详情中恢复</Typography.Text>}>
      <Table<Active> size="small" rowKey="id" loading={!apps} dataSource={apps ?? []} pagination={{ pageSize: 20, hideOnSinglePage: true }}
        locale={{ emptyText: <Empty description="没有进行中的申请" /> }} columns={[
          { title: "学生 · 项目", render: (_, a) => <Link to={a.link}>{a.title}</Link> },
          { title: "申请状态", width: 110, render: (_, a) => <AppStatus status={a.status} ready={a.ready_to_submit} /> },
          { title: "PS 当前版本", width: 220, render: (_, a) => !a.draft ? <Tag>还没有稿件</Tag> : (
            <Tag color={STATUS_COLOR[a.draft.status]}>第 {a.draft.version_no} 稿 · <MemberValue object="obj.apply.ps_version" member="status" value={a.draft.status} />
              {a.draft.status === "check_passed" && a.draft.reviewed && " · 已核对"}</Tag>) },
          { title: "下一步（只是建议）", render: (_, a) => <Link to={STEPS[a.next.step][1](a)}>{STEPS[a.next.step][0](a.next.count)}</Link> },
          { title: "目标批次（学校当地日期）", width: 320, render: (_, a) => <>
            <RoundWindow round={a.target_round} window={a.round_window} />
            {a.round_window === "开放中" && a.days_left != null && <div><Typography.Text type="secondary">还剩 {a.days_left} 天</Typography.Text></div>}
            {a.next_round && <div><Typography.Text type="secondary">{a.next_round.round_name} · {a.next_round.closes_on} 截止 </Typography.Text><Link to={a.link}>改选</Link></div>}
          </> },
        ]} />
    </Card>
  );
}

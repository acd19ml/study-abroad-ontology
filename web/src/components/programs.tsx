// 项目列表的业务组件（前端架构第 3 节）：项目知识库、项目页的右栏和对话共用，只接收数据，不查询。
import { Link } from "react-router-dom";
import { Space, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { ElementName, MemberLabel } from "../model/labels";
import type { Availability } from "../model/actions";

export type ProgramRow = { id: string; program_name: string; program_name_en?: string | null; college?: string | null; season: string | null; next_deadline: string | null; all_closed: boolean; pending: number };
export type School = { school_name: string; programs: ProgramRow[] };
export type ListData = { groups: { region: string; schools: School[] }[]; actions: Record<string, Availability> };

const PROGRAM = "obj.apply.program";
const REQ = "obj.apply.program_requirement";
const ROUND = "obj.apply.application_round";

const NONE = "没写学院";
export const college = (p: ProgramRow) => p.college || NONE;
/** 按学院归组：名称按拼音排，没写学院的放最后；组内保持原来的顺序（待核对多的在前）。 */
export function byCollege(rows: ProgramRow[]): [string, ProgramRow[]][] {
  const m = new Map<string, ProgramRow[]>();
  for (const p of rows) m.set(college(p), [...(m.get(college(p)) ?? []), p]);
  return [...m].sort(([a], [b]) => Number(a === NONE) - Number(b === NONE) || a.localeCompare(b, "zh-Hans-CN"));
}
type Line = ProgramRow & { heading?: number };  // heading：学院标题行，值为项目数

/** brief：右栏里只列名称和待核对项数。 */
export function ProgramTable({ rows, brief = false }: { rows: ProgramRow[]; brief?: boolean }) {
  const groups = byCollege(rows);
  const plain = brief || (groups.length === 1 && groups[0][0] === NONE);
  const lines: Line[] = plain ? rows : groups.flatMap(([name, xs]) => [{ ...xs[0], id: `college/${name}`, program_name: name, heading: xs.length }, ...xs]);
  const rest = (p: Line) => ({ colSpan: p.heading ? 0 : 1 });
  return (
    <Table<Line> size="small" rowKey="id" pagination={false} dataSource={lines} rowClassName={(p) => (p.heading ? "college-row" : "")} columns={([
      { title: <MemberLabel object={PROGRAM} member="program_name" />, key: "name", onCell: (p) => ({ colSpan: p.heading && !brief ? 4 : 1 }),
        render: (_, p) => (p.heading ? <>{p.program_name} <Typography.Text type="secondary">{p.heading}</Typography.Text></>
          : <Link to={`/programs/${p.id}`}>{p.program_name}</Link>) },
      { title: <MemberLabel object={REQ} member="season" />, dataIndex: "season", width: 110, onCell: rest, render: (v) => v ?? "—" },
      { title: <MemberLabel object={ROUND} member="closes_on" />, key: "deadline", width: 140, onCell: rest,
        render: (_, p) => p.next_deadline ?? (p.all_closed ? <Tag>已全部截止</Tag> : "—") },
      { title: <ElementName id="obj.apply.pending_requirement_item" />, key: "pending", dataIndex: "pending", width: 100, onCell: rest,
        render: (n: number) => (n > 0 ? <Tag color="orange">{n}</Tag> : <span>{n}</span>) },
    ] as ColumnsType<Line>).filter((c) => !brief || c.key === "name" || c.key === "pending")} />
  );
}

export type Listed = { programs: (ProgramRow & { school_name: string; region: string })[]; total: number; filters: Record<string, unknown> };
/** 按同样的条件打开项目知识库；学校、学院换成页面左栏的写法。 */
export function listPath({ programs, filters }: Listed): string {
  const only = (k: "region" | "school_name" | "college") => (new Set(programs.map((p) => p[k])).size === 1 ? programs[0][k] : null);
  const to = { ...(filters.school || filters.college ? { region: only("region"), school: only("school_name") } : {}),
    ...(filters.college && only("school_name") ? { college: only("college") } : {}), name: filters.name, closed: filters.closed };
  return `/programs?${new URLSearchParams(Object.entries(to).flatMap(([k, v]) => (v == null || v === "" ? [] : [[k, String(v)]])))}`;
}

/** 对话中的“项目列表”：按学校分开，没有全部列出时说明共有多少。 */
export function ProgramListCard({ data }: { data: Listed }) {
  const schools = [...new Set(data.programs.map((p) => p.school_name))];
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      {schools.map((name) => { const rows = data.programs.filter((p) => p.school_name === name); return (
        <div key={name}><Typography.Text strong>{name}</Typography.Text> <Typography.Text type="secondary">{rows.length} 个项目</Typography.Text><ProgramTable rows={rows} /></div>); })}
      {data.total > data.programs.length && <Typography.Text type="secondary">共 {data.total} 个，这里列出前 {data.programs.length} 个</Typography.Text>}
    </Space>
  );
}

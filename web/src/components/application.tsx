// 申请的业务组件（前端架构第 3 节）：申请页、学生页、工作台和对话共用，只接收数据，不查询。
import { Link } from "react-router-dom";
import { Card, Descriptions, Space, Tag, Typography } from "antd";
import { ElementName, MemberLabel, MemberValue } from "../model/labels";

export const APP = "obj.apply.application";
const PROGRAM = "obj.apply.program";
const F = { ready: "fact.apply.ready_to_submit", eligibility: "fact.apply.eligibility" };

export type Round = { id: string; round_name: string; opens_on: string | null; closes_on: string | null; rolling: string | null; suits?: boolean };
/** 接下来建议做什么：文字和到哪里做都由后端给出。 */
export type Next = { text: string; object: string; id: string; part: string | null };
export type VersionBrief = { version_no: number; status: string; reviewed?: boolean; student_reviewed_on?: string | null };
export type Application = {
  id: string; student_id: string; student_name: string; program_id: string; program_name: string; school_name: string; season: string;
  selected_stream: string | null; status: string; other_materials_final: string | null; target_round: Round | null;
  round_window: string; ready_to_submit: string; materials_finalized?: string; eligibility?: string;
  title: string; link: string; draft: VersionBrief | null; next: Next | null; days_left: number | null; next_round: { round_name: string; closes_on: string } | null;
};
const WINDOW_COLOR: Record<string, string> = { 开放中: "green", 滚动录取: "blue", 未开放: "default", 已截止: "red", 本申请季已截止: "red" };

/** 目标批次与窗口：已截止标红并提示改选下一批（US-0504-AC6）。日期是学校当地日期。 */
export function RoundWindow({ round, window }: { round: Round | null; window: string }) {
  return (
    <Space wrap>
      {round ? <span>{round.round_name}{round.closes_on ? ` · ${round.closes_on} 截止` : ""}</span>
        : <span className="value-empty">还没有批次信息</span>}
      <Tag color={WINDOW_COLOR[window] ?? "default"}>{window}</Tag>
      {round?.suits === false && <Tag>不适用于该学生的身份</Tag>}
      {window === "已截止" && <Typography.Text type="danger">目标批次已截止，请改选下一批</Typography.Text>}
    </Space>
  );
}

/** 状态：准备中而“待递交 = 是”的显示为待递交（Q-180）。 */
export function AppStatus({ status, ready }: { status: string; ready: string }) {
  return status === "preparing" && ready === "是" ? <Tag color="green"><ElementName id={F.ready} /></Tag>
    : <MemberValue object={APP} member="status" value={status} tag />;
}


export const nextPath = (n: Next) => (n.object === PROGRAM ? `/programs/${n.id}` : `/applications/${n.id}${n.part ? `/${n.part}` : ""}`);
export const NextStep = ({ next }: { next: Next | null }) => (next ? <Link to={nextPath(next)}>{next.text}</Link> : <>—</>);

/** 稿件状态的标签，各处颜色一致。 */
export const DraftStatus = ({ status }: { status: string }) => (
  <Tag color={STATUS_COLOR[status]}><MemberValue object="obj.apply.ps_version" member="status" value={status} /></Tag>);
const STATUS_COLOR: Record<string, string> = { check_failed: "red", check_passed: "green", student_final_confirmed: "green" };
/** 当前稿件：第几稿、检查和确认到哪一步。 */
export function DraftTag({ v }: { v?: VersionBrief | null }) {
  if (!v) return <Tag>还没有稿件</Tag>;
  return <Tag color={STATUS_COLOR[v.status]}>第 {v.version_no} 稿 · <MemberValue object="obj.apply.ps_version" member="status" value={v.status} />
    {v.status === "check_passed" && (v.reviewed || v.student_reviewed_on) && " · 已核对"}</Tag>;
}

/** 目标批次、窗口、剩余天数和可以改选的下一批。 */
export function TargetRound({ a }: { a: Application }) {
  const note = (x: React.ReactNode) => <div><Typography.Text type="secondary">{x}</Typography.Text></div>;
  return <>
    <RoundWindow round={a.target_round} window={a.round_window} />
    {a.round_window === "开放中" && a.days_left != null && note(`还剩 ${a.days_left} 天`)}
    {a.next_round && note(<>{a.next_round.round_name} · {a.next_round.closes_on} 截止 <Link to={a.link}>改选</Link></>)}
  </>;
}

/** 对话中的“申请”。 */
export function ApplicationCard({ data: a }: { data: Application }) {
  return (
    <Card size="small" title={<Link to={a.link}>{a.title}</Link>} extra={<AppStatus status={a.status} ready={a.ready_to_submit} />}>
      <Descriptions size="small" column={1} items={[
        { key: "season", label: <MemberLabel object="obj.apply.program_requirement" member="season" />, children: <>{a.season}{a.selected_stream && ` · ${a.selected_stream}`}</> },
        { key: "round", label: <ElementName id="rel.apply.application_targets_round" />, children: <div><TargetRound a={a} /></div> },
        ...(a.eligibility ? [{ key: "e", label: <ElementName id={F.eligibility} />, children: a.eligibility }] : []),
        { key: "draft", label: "PS 当前版本", children: <DraftTag v={a.draft} /> },
        ...(a.next ? [{ key: "next", label: "下一步（只是建议）", children: <NextStep next={a.next} /> }] : []),
      ]} />
    </Card>
  );
}

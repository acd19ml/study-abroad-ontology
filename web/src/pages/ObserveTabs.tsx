// 观测台各页共用：标签和需要模型负责人处理的通知（observe.md 3.8）。
import { Link } from "react-router-dom";
import { Alert, Tabs, Tooltip } from "antd";
import { useGet } from "../data";
import { useLabels } from "../model/labels";
import { yuan } from "./observe-labels";

export type Notice = { kind: string; cost?: number; alert?: number; at?: string; runs?: string[] };
export const NOTICES = "/api/notices";
const SAID: Record<string, string> = { quota: "大模型服务余额不足或额度用完，问 AI 和后台 AI 暂时不能用", key: "大模型服务的密钥失效，问 AI 和后台 AI 暂时不能用" };

export function Notices() {
  const items = useGet<{ items: Notice[] }>(NOTICES)?.items ?? [];
  return <>{items.map((x) => (
    <Alert key={x.kind} type={x.kind === "quota" || x.kind === "key" ? "error" : "warning"} showIcon
      message={x.kind === "cost" ? `本月大模型费用 ${yuan(x.cost)}，已到告警线 ${yuan(x.alert)}` : SAID[x.kind] ?? "有提问因内容过长而没能回答"}
      description={x.kind === "cost" ? "AI 没有停用。告警线在部署配置中修改。" : x.kind === "too_long" ? <>按系统缺陷处理：{x.runs?.map((id, k) => <Link key={id} to={`/observe/runs/${id}`} style={{ marginRight: 8 }}>第 {k + 1} 次</Link>)}</> : "处理后有一次请求成功，这条通知就会消失。"} />))}</>;
}

export function ObserveTabs({ at }: { at: string }) {
  const waiting = useGet<{ counts?: Record<string, number> }>("/api/attributions")?.counts?.open;
  return <Tabs className="page-tabs" activeKey={at} items={[["runs", "运行", "/observe"], ["questions", "问题分析", "/observe/questions"], ["spot", "抽查", "/observe/spot"], ["attributions", waiting ? `归因 ${waiting}` : "归因", "/observe/attributions"]]
    .map(([key, name, to]) => ({ key, label: <Link to={to}>{name}</Link> }))} />;
}

export const Tip = ({ t, children }: { t: string; children: React.ReactNode }) => <Tooltip title={t}><span className="tip">{children}</span></Tooltip>;

/** 问题类型：业务能力的名称。 */
export const useTopic = () => {
  const { elements } = useLabels();
  return (id?: string | null) => (id ? elements[id]?.name ?? id : "归不了类");
};

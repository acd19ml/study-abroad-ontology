// 同步官网的进度（program_knowledge.md 第 3 节）：由后端记录得出，离开页面、换一个窗口再打开都一样。
import { useState } from "react";
import { Alert, Button, Card, Progress, Typography } from "antd";
import { post } from "../api";
import { useGet } from "../data";
import { Only } from "../me";

export type Sync = {
  started_at: string; finished_at: string | null; running: boolean; seconds: number;
  schools: { school_name: string; listing: boolean; total: number; done: number; failed: number; retrying: number }[];
  failures: { task: string; school_name: string; program_name: string | null; reason: string | null }[];
};

export const useSync = () => useGet<Sync>("/api/programs/sync", { until: (s) => !s.running });

const spent = (s: number) => (s < 60 ? "不到 1 分钟" : `${Math.round(s / 60)} 分钟`);
export const syncedAt = (s: Sync | null | undefined) =>
  s?.finished_at ? ` · 上次同步 ${new Date(s.finished_at).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })}` : "";

export function SyncStatus({ s }: { s: Sync | null | undefined }) {
  const [busy, setBusy] = useState(false);
  if (!s) return null;
  const retry = async () => {
    setBusy(true);
    await Promise.all(s.failures.map((f) => post(`/api/tasks/${f.task}/retry`)));
    setBusy(false);
  };
  if (s.running) return (
    <Card size="small" title="正在同步官网" extra={<Typography.Text type="secondary">已用 {spent(s.seconds)}</Typography.Text>}
      style={{ marginBottom: 16 }} data-testid="sync-running">
      <Typography.Paragraph type="secondary">在后台进行，第一次取全部项目可能要几十分钟，可以离开本页先做别的；取到的项目随时出现在下面，马上就能用。</Typography.Paragraph>
      {s.schools.length === 0 && <Typography.Text>正在准备…</Typography.Text>}
      {s.schools.map((x) => (
        <div key={x.school_name} className="sync-row">
          <span>{x.school_name}</span>
          {x.total === 0 ? <Typography.Text type="secondary">{x.retrying ? "项目列表没读到，几分钟后自动再试" : x.listing ? "正在读取项目列表…" : x.failed ? "没有读到项目列表" : "没有新项目"}</Typography.Text> : <>
            <Progress percent={Math.floor(((x.done + x.failed) / x.total) * 100)} size="small" showInfo={false} />
            <Typography.Text type="secondary">{x.done} / {x.total} 个项目{x.retrying > 0 && `，${x.retrying} 个稍后自动再试`}{x.failed > 0 && `，${x.failed} 个没取到`}</Typography.Text></>}
        </div>))}
    </Card>);
  if (s.failures.length === 0) return null;
  return (
    <Alert type="warning" showIcon style={{ marginBottom: 16 }} data-testid="sync-failed" message={`上次同步有 ${s.failures.length} 项没有取到，其余已更新`}
      action={<Only permission="task:retry" activity="act.apply.request_resync"><Button size="small" loading={busy} onClick={retry}>重试这些</Button></Only>}
      description={<div className="sync-failures">{s.failures.map((f) => (
        <div key={f.task}>{f.school_name} · {f.program_name ?? "项目列表"}：{f.reason ?? "没有说明"}</div>))}</div>} />);
}

// 后台任务进度（tasks.md 第 5 节）：任务结束时收到变化通知，重新查询。
import { Button, Tag } from "antd";
import { post } from "../api";
import { useGet } from "../data";
import { Only } from "../me";

export type Task = { id: string; status: string; attempts: number; error: string | null; run_id?: string | null; subtasks?: { total: number; done: number; failed: number } };
const NAME: Record<string, [string, string]> = {
  pending: ["等待执行", "default"], running: ["执行中", "processing"], done: ["已完成", "success"],
  failed: ["失败", "error"], blocked: ["被规则拦下", "warning"], waiting_input: ["等待输入", "warning"],
};
export const settled = (t: { status: string }) => !["pending", "running"].includes(t.status);

export function TaskProgress({ id }: { id: string }) {
  const t = useGet<Task>(`/api/tasks/${id}`, { until: settled });
  if (!t) return null;
  const [name, color] = NAME[t.status] ?? [t.status, "default"];
  return (
    <div>后台任务 <Tag color={color}>{name}</Tag>{t.subtasks && <span>{t.subtasks.done}/{t.subtasks.total}{t.subtasks.failed > 0 && `，失败 ${t.subtasks.failed}`}</span>}{t.error && <span>{t.error}</span>}
      {t.status === "failed" && !t.subtasks && <Only permission="task:retry"><Button size="small" type="link" onClick={() => post(`/api/tasks/${id}/retry`)}>重试</Button></Only>}</div>
  );
}

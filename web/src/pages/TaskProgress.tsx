// 后台任务进度：轮询 GET /api/tasks/{id}（tasks.md 第 5 节），结束后通知页面刷新。
import { useEffect, useState } from "react";
import { Button, Tag } from "antd";
import { Link } from "react-router-dom";
import { api } from "../api";
import { isOwner, useMe } from "../me";

type Task = { id: string; status: string; attempts: number; error: string | null; run_id?: string | null; subtasks?: { total: number; done: number; failed: number } };
const NAME: Record<string, [string, string]> = {
  pending: ["等待执行", "default"], running: ["执行中", "processing"], done: ["已完成", "success"],
  failed: ["失败", "error"], blocked: ["被规则拦下", "warning"], waiting_input: ["等待输入", "warning"],
};

export function TaskProgress({ id, onDone }: { id: string; onDone?: () => void }) {
  const [t, setT] = useState<Task | null>(null);
  const me = useMe();
  const [round, setRound] = useState(0);
  const retry = async () => {
    const { response } = await api.POST("/api/tasks/{task_id}/retry", { params: { path: { task_id: id } } });
    if (response.ok) setRound(round + 1);
  };
  useEffect(() => {
    let stop = false;
    const tick = async () => {
      const { data } = await api.GET("/api/tasks/{task_id}", { params: { path: { task_id: id } } });
      if (stop || !data) return;
      const task = data as unknown as Task;
      setT(task);
      if (["pending", "running"].includes(task.status)) setTimeout(tick, 2000);
      else onDone?.();
    };
    tick();
    return () => { stop = true; };
  }, [id, round]);
  if (!t) return null;
  const [name, color] = NAME[t.status] ?? [t.status, "default"];
  return (
    <div>后台任务 <Tag color={color}>{name}</Tag>{t.subtasks && <span>{t.subtasks.done}/{t.subtasks.total}{t.subtasks.failed > 0 && `，失败 ${t.subtasks.failed}`}</span>}{t.error && <span>{t.error}</span>}
      {t.status === "failed" && !t.subtasks && <Button size="small" type="link" onClick={retry}>重试</Button>}
      {isOwner(me) && t.run_id && <Link to={`/observe/runs/${t.run_id}`}> 查看运行</Link>}</div>
  );
}

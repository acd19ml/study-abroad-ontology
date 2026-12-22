// 页面外壳：左侧边栏（工作或运营导航、进行中的学生、当前账号）与路由（画板“R1”各页；发布 1 只放已做的页面）。
import { useEffect, useState } from "react";
import { Link, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Button, Menu, Typography } from "antd";
import { get } from "../api";
import { countItems, Workbench, type Data } from "./Workbench";
import { Avatar, NavIcon } from "./icons";
import { ProgramList } from "./ProgramList";
import { ProgramDetail } from "./ProgramDetail";
import { StudentList } from "./StudentList";
import { StudentDetail } from "./StudentDetail";
import { ApplicationDetail } from "./ApplicationDetail";
import { PsDocument } from "./PsDocument";
import { Ask } from "./Ask";
import { Observe } from "./Observe";
import { Open } from "./Open";
import { RunDetail } from "./RunDetail";
import { isOwner, type Me } from "../me";

export type { Me };

const WORK = [["/", "工作台"], ["/students", "学生"], ["/programs", "项目知识库"], ["/ask", "问 AI"]];
const items = (rows: string[][], counts: Record<string, number> = {}) => rows.map(([to, name]) => ({ key: to, label: (
  <Link to={to}><NavIcon to={to} />{name}{counts[to] > 0 && <span className="nav-count">{counts[to]}</span>}</Link>) }));

/** 进行中的学生：有还没递交的申请的，按最近的截止日期排（接口已排好）。换页时重取，新建、放弃申请后跟着变。 */
function ActiveStudents({ path }: { path: string }) {
  const [rows, setRows] = useState<{ student_id: string; student_name: string }[]>([]);
  useEffect(() => {
    let live = true;
    get<{ applications: typeof rows }>("/api/active-applications").then((x) => { if (live) setRows(x?.applications ?? []); });
    return () => { live = false; };
  }, [path]);
  const students = [...new Map(rows.map((r) => [r.student_id, r.student_name]))];
  if (!students.length) return null;
  return <>
    <div className="shell-group">进行中的学生</div>
    <Menu mode="inline" selectedKeys={[path.split("/").slice(0, 3).join("/")]} items={students.map(([id, name]) => ({ key: `/students/${id}`, label: <Link to={`/students/${id}`}><Avatar name={name} />{name}</Link> }))} />
  </>;
}

export function Shell({ me, logout }: { me: Me; logout: () => void }) {
  const path = useLocation().pathname;
  const at = path.startsWith("/applications") ? "/students" : WORK.slice(1).find(([to]) => path.startsWith(to))?.[0] ?? "/";
  // 工作台的待处理数：在工作台上由页面告诉（点掉一条就变），在别的页面换页时重取
  const [todo, setTodo] = useState(0);
  useEffect(() => {
    if (isOwner(me) || path === "/") return;
    let live = true;
    get<Data>("/api/workbench-items").then((x) => { if (live) setTodo(countItems(x)); });
    return () => { live = false; };
  }, [path, me]);
  return (
    <div className="shell">
      <aside className="shell-side">
        {/* 运营组只对模型负责人显示，模型负责人看不到工作组（US-1906-AC1、Q-256） */}
        {isOwner(me) ? <>
          <div className="shell-group">运营</div>
          <Menu mode="inline" selectedKeys={["/observe"]} items={items([["/observe", "观测台"]])} />
        </> : <>
          <Menu mode="inline" selectedKeys={[at]} items={items(WORK, { "/": todo })} />
          <ActiveStudents path={path} />
        </>}
        <div className="shell-me">
          <Typography.Text type="secondary" title={me.login}>{me.login}</Typography.Text>
          <Button size="small" onClick={logout}>退出</Button>
        </div>
      </aside>
      <main className="shell-main">
        {isOwner(me) ? <Routes>
          <Route path="/observe" element={<Observe />} />
          <Route path="/observe/runs/:id" element={<RunDetail />} />
          <Route path="*" element={<Navigate to="/observe" />} />
        </Routes> : <Routes>
          <Route path="/" element={<Workbench onCount={setTodo} />} />
          <Route path="/students" element={<StudentList />} />
          <Route path="/students/:id/:tab?" element={<StudentDetail />} />
          <Route path="/applications/:id" element={<ApplicationDetail />} />
          <Route path="/applications/:id/ps" element={<PsDocument />} />
          <Route path="/programs" element={<ProgramList />} />
          <Route path="/programs/:id" element={<ProgramDetail />} />
          <Route path="/open" element={<Open />} />
          <Route path="/ask" element={<Ask />} />
          <Route path="/ask/:cid" element={<Ask />} />
          <Route path="*" element={<Navigate to="/" />} />
        </Routes>}
      </main>
    </div>
  );
}

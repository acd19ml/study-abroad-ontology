// 页面外壳：导航与路由（docs/ux/page-map.md 第 2 节；发布 1 只放已做的页面）。
import { Link, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Button, Layout, Menu } from "antd";
import { Workbench } from "./Workbench";
import { ProgramList } from "./ProgramList";
import { ProgramDetail } from "./ProgramDetail";
import { StudentList } from "./StudentList";
import { StudentDetail } from "./StudentDetail";
import { ApplicationDetail } from "./ApplicationDetail";
import { PsDocument } from "./PsDocument";
import { Ask } from "./Ask";

export type Me = { user_id: string; login: string; role: string };

export function Shell({ me, logout }: { me: Me; logout: () => void }) {
  const path = useLocation().pathname;
  const at = path.startsWith("/ask") ? "ask" : path.startsWith("/programs") ? "programs" : path.startsWith("/students") || path.startsWith("/applications") ? "students" : "workbench";
  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Layout.Header style={{ display: "flex", alignItems: "center", gap: 16 }}>
        <Menu theme="dark" mode="horizontal" selectedKeys={[at]} style={{ flex: 1 }} items={[
          { key: "workbench", label: <Link to="/">工作台</Link> },
          { key: "students", label: <Link to="/students">学生</Link> },
          { key: "programs", label: <Link to="/programs">项目知识库</Link> },
          { key: "ask", label: <Link to="/ask">问 AI</Link> },
        ]} />
        <span style={{ color: "#fff" }}>{me.login}</span>
        <Button size="small" onClick={logout}>退出</Button>
      </Layout.Header>
      <Layout.Content style={{ padding: 24 }}>
        <Routes>
          <Route path="/" element={<Workbench />} />
          <Route path="/students" element={<StudentList />} />
          <Route path="/students/:id" element={<StudentDetail />} />
          <Route path="/applications/:id" element={<ApplicationDetail />} />
          <Route path="/applications/:id/ps" element={<PsDocument />} />
          <Route path="/programs" element={<ProgramList />} />
          <Route path="/programs/:id" element={<ProgramDetail />} />
          <Route path="/ask" element={<Ask />} />
          <Route path="/ask/:cid" element={<Ask />} />
          <Route path="*" element={<Navigate to="/" />} />
        </Routes>
      </Layout.Content>
    </Layout>
  );
}


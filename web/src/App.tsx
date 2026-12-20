import { useEffect, useState } from "react";
import { Button, Layout, Menu, Spin } from "antd";
import { api } from "./api";
import { LabelsProvider } from "./model/labels";
import { Login } from "./pages/Login";
import { Workbench } from "./pages/Workbench";

type Me = { user_id: string; login: string; role: string };

export function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const load = () => api.GET("/api/me").then(({ data, response }) => setMe(response.ok ? (data as Me) : null));
  useEffect(() => { load(); }, []);
  if (me === undefined) return <Spin fullscreen />;
  if (me === null) return <Login onLoggedIn={load} />;
  const logout = async () => { await api.DELETE("/api/session"); setMe(null); };
  return (
    <LabelsProvider>
      <Layout style={{ minHeight: "100vh" }}>
        <Layout.Header style={{ display: "flex", alignItems: "center", gap: 16 }}>
          <Menu theme="dark" mode="horizontal" selectedKeys={["workbench"]} items={[{ key: "workbench", label: "工作台" }]} style={{ flex: 1 }} />
          <span style={{ color: "#fff" }}>{me.login}</span>
          <Button size="small" onClick={logout}>退出</Button>
        </Layout.Header>
        <Layout.Content style={{ padding: 24 }}><Workbench /></Layout.Content>
      </Layout>
    </LabelsProvider>
  );
}

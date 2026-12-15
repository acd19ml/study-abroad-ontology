// 外壳与导航（A 类：导航项是业务内容）
import { useEffect, useState } from "react";
import { Layout, Menu } from "antd";
import App from "../App";
import { Label } from "../components/model";
import { Students, StudentPage } from "./Students";
import { ApplicationPage } from "./Application";
import { PsDocumentPage } from "./PsDocument";

function useHash() {
  const [h, setH] = useState(location.hash.slice(1) || "/");
  useEffect(() => {
    const f = () => setH(location.hash.slice(1) || "/");
    addEventListener("hashchange", f);
    return () => removeEventListener("hashchange", f);
  }, []);
  return h;
}

export function Shell() {
  const h = useHash();
  const [, a, id] = h.split("/");
  let page;
  if (a === "ask") page = <App />;
  else if (a === "students" && id) page = <StudentPage id={id} />;
  else if (a === "applications" && id) page = <ApplicationPage id={id} />;
  else if (a === "ps" && id) page = <PsDocumentPage id={id} />;
  else page = <Students />;
  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Layout.Sider width={180} theme="light">
        <Menu mode="inline" selectedKeys={[a === "ask" ? "ask" : "students"]}
          items={[{ key: "students", label: <a href="#/"><Label k="obj.apply.student" /></a> }, { key: "ask", label: <a href="#/ask">问 AI</a> }]} />
      </Layout.Sider>
      <Layout.Content style={{ padding: 24 }}>{page}</Layout.Content>
    </Layout>
  );
}


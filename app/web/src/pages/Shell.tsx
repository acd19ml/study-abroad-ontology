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

// 对象到页面的对应（A 类）；问 AI 中的“在页面中打开”用
const pages: Record<string, string> = { "obj.apply.student": "students", "obj.apply.application": "applications", "obj.apply.ps_document": "ps" };
const pageLink = (f: { object: string; id: string }) => (pages[f.object] ? `#/${pages[f.object]}/${f.id}` : undefined);

export function Shell() {
  const h = useHash();
  const [path, query = ""] = h.split("?");
  const [, a, id] = path.split("/");
  let page;
  if (a === "ask") {
    const f = new URLSearchParams(query).get("focus");
    const [object, fid] = f ? f.split(":") : [];
    page = <App initialFocus={object && fid ? { object, id: fid } : null} pageLink={pageLink} />;
  }
  else if (a === "students" && id) page = <StudentPage id={id} />;
  else if (a === "applications" && id) page = <ApplicationPage id={id} />;
  else if (a === "ps" && id) page = <PsDocumentPage id={id} />;
  else if (a === "students") page = <Students />;
  else page = <App pageLink={pageLink} />;  // 默认进提问页：学生等页面要 PS 链后端（8766）
  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Layout.Sider width={180} theme="light">
        <Menu mode="inline" selectedKeys={[a === "students" ? "students" : "ask"]}
          items={[{ key: "students", label: <a href="#/students"><Label k="obj.apply.student" /></a> }, { key: "ask", label: <a href="#/ask">问 AI</a> }]} />
      </Layout.Sider>
      <Layout.Content style={{ padding: 24 }}>{page}</Layout.Content>
    </Layout>
  );
}


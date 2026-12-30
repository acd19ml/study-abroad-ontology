// 页面外壳：左侧边栏（工作或运营导航、进行中的学生、当前账号）与路由（画板“R1”各页；发布 1 只放已做的页面）。
import type { ComponentType } from "react";
import { Link, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Button, Menu, Result, Typography } from "antd";
import { useChanges, useGet } from "../data";
import type { Application } from "../components/application";
import { countItems, Workbench, type Data } from "./Workbench";
import { Avatar, NavIcon } from "./icons";
import LIST from "./pages.json";
import { ProgramList } from "./ProgramList";
import { ProgramDetail } from "./ProgramDetail";
import { StudentList } from "./StudentList";
import { StudentDetail } from "./StudentDetail";
import { ApplicationDetail } from "./ApplicationDetail";
import { PsDocument } from "./PsDocument";
import { Ask } from "./Ask";
import { Attributions } from "./Attributions";
import { MyFeedback } from "./MyFeedback";
import { Observe } from "./Observe";
import { NOTICES, type Notice } from "./ObserveTabs";
import { Open } from "./Open";
import { Questions } from "./Questions";
import { RunDetail } from "./RunDetail";
import { SiteIssues } from "./SiteIssues";
import { Spot } from "./Spot";
import { Thread } from "./Thread";
import { PermissionsProvider, type Me } from "../me";

export type { Me };

/** 一个页面：地址、名称、入口权限（auth.md 3.5）。menu 是导航上的名称，没有的只能从别的页面进入；also 是打开同一页面的其他地址；
 *  files 是页面的代码文件，第一个是页面组件，据此得出页面提供哪些业务活动（semantic.md 第 2 节）；
 *  只能办其中一部分的共用组件不列，如稿件页只能补英文姓名。 */
type Page = { path: string; name: string; needs: string; menu?: string; group?: string; also?: string[]; files: string[] };
/** 菜单、路由和语义模型中的页面共用这一份清单。 */
const PAGES: Page[] = LIST;
const COMPONENTS: Record<string, ComponentType> = {
  Workbench, StudentList, StudentDetail, ApplicationDetail, PsDocument, ProgramList, ProgramDetail, Open, Ask,
  MyFeedback, Observe, SiteIssues, Questions, Spot, Attributions, RunDetail, Thread,
};
const ROUTES = PAGES.flatMap((x) => [x.path, ...(x.also ?? [])].map((path) => ({ path, needs: x.needs, Page: COMPONENTS[x.files[0]] })));
const NoPermission = () => <Result status="403" title="没有权限" subTitle="这个账号不能使用这个页面" />;

const items = (rows: string[][], counts: Record<string, number> = {}) => rows.map(([to, name]) => ({ key: to, label: (
  <Link to={to}><NavIcon to={to} />{name}{counts[to] > 0 && <span className="nav-count">{counts[to]}</span>}</Link>) }));

/** 进行中的学生：有还没递交的申请的，按最近的截止日期排（接口已排好） */
function ActiveStudents({ path }: { path: string }) {
  const rows = useGet<{ applications: Application[] }>("/api/applications?unsubmitted=true&mine=true&order=closing")?.applications ?? [];
  const students = [...new Map(rows.map((r) => [r.student_id, r.student_name]))];
  if (!students.length) return null;
  return <>
    <div className="shell-group">进行中的学生</div>
    <Menu mode="inline" selectedKeys={[path.split("/").slice(0, 3).join("/")]} items={students.map(([id, name]) => ({ key: `/students/${id}`, label: <Link to={`/students/${id}`}><Avatar name={name} />{name}</Link> }))} />
  </>;
}

/** 工作组的导航，带工作台的待处理数。 */
function WorkMenu({ at, rows }: { at: string; rows: string[][] }) {
  const todo = countItems(useGet<Data>(rows.some(([to]) => to === "/") ? "/api/workbench-items" : null) ?? null);
  return <Menu mode="inline" selectedKeys={[at]} items={items(rows, { "/": todo })} />;
}

/** 运营组的导航，观测台带需要处理的通知数。 */
function ModelMenu({ at, rows }: { at: string; rows: string[][] }) {
  const notices = useGet<{ items: Notice[] }>(NOTICES)?.items?.length ?? 0;
  return <Menu mode="inline" selectedKeys={[at]} items={items(rows, { "/observe": notices })} />;
}

/** 接收变化通知。 */
function Changes() {
  useChanges();
  return null;
}

export function Shell({ me, logout }: { me: Me; logout: () => void }) {
  const path = useLocation().pathname;
  const may = (permission: string) => me.permissions.includes(permission);
  const mine = PAGES.filter((x) => x.menu && may(x.needs));
  const menu = (group?: string) => mine.filter((x) => x.group === group).map((x) => [x.path, x.menu!]);
  const at = path.startsWith("/applications") ? "/students" : PAGES.find((x) => x.menu && x.path !== "/" && path.startsWith(x.path))?.path ?? "/";
  const first = mine[0]?.path;
  return (
    <PermissionsProvider value={me.permissions}>
    <div className="shell">
      {may("workspace:read") && <Changes />}
      <aside className="shell-side">
        {me.environment === "test" && <div className="shell-env">测试环境 · 学生均为虚构</div>}
        {/* 两组各按权限显示，兼任的两组都有（US-1906-AC1、Q-297） */}
        {menu().length > 0 && <WorkMenu at={at} rows={menu()} />}
        {menu("运营").length > 0 && <>
          <div className="shell-group">运营</div>
          <ModelMenu at={at} rows={menu("运营")} />
        </>}
        {may("application:read") && may("student:read") && <ActiveStudents path={path} />}
        <div className="shell-me">
          <Typography.Text type="secondary" title={me.login}>{me.login}</Typography.Text>
          <Button size="small" onClick={logout}>退出</Button>
        </div>
      </aside>
      <main className="shell-main">
        <Routes>
          {ROUTES.filter((x) => x.path !== "/" || may(x.needs)).map((x) => <Route key={x.path} path={x.path} element={may(x.needs) ? <x.Page /> : <NoPermission />} />)}
          <Route path="*" element={first ? <Navigate to={first} replace /> : <NoPermission />} />
        </Routes>
      </main>
    </div>
    </PermissionsProvider>
  );
}

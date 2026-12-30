// 页面模板（画板各页共用的骨架，docs/ux/conventions.md 第 3 节）：顶栏左边标题和副标题、右边操作，下面可有一排标签，再下面是内容。
// 两栏内容用 Columns：左宽右窄，窗口窄时右栏换到下面。
import type { ReactNode } from "react";
import { Card, Empty, Result, Skeleton, Typography } from "antd";
import { useClosed } from "../data";

export function PageFrame({ title, subtitle, actions, tabs, children }: {
  title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; tabs?: ReactNode; children: ReactNode;
}) {
  return (
    <div className="page">
      <header className="page-head">
        <div className="page-title">
          <Typography.Title level={5} style={{ margin: 0 }}>{title}</Typography.Title>
          {subtitle && <Typography.Text type="secondary" className="page-subtitle">{subtitle}</Typography.Text>}
        </div>
        {actions && <div className="page-actions">{actions}</div>}
      </header>
      {tabs}
      <div className="page-body">{children}</div>
    </div>
  );
}

export function Columns({ left, right }: { left: ReactNode; right: ReactNode }) {
  return <div className="cols"><div className="col-main">{left}</div><div className="col-side">{right}</div></div>;
}

/** 取不到这一页的对象：已经停用的写明，其余的说没有。path：取它的地址。 */
export function Missing({ path, text }: { path: string; text: string }) {
  const why = useClosed(path);
  return why ? <Result status="info" title={why.name} subTitle={why.detail} /> : <Empty description={text} />;
}

/** 页面数据还没到时的占位，骨架和正式页面一致，到了以后不跳动。 */
export function PageLoading() {
  return (
    <div className="page" aria-busy aria-label="加载中">
      <header className="page-head"><Skeleton active title={{ width: 180 }} paragraph={false} style={{ width: 180 }} /></header>
      <div className="page-body">{[6, 3].map((rows) => <Card key={rows}><Skeleton active paragraph={{ rows }} /></Card>)}</div>
    </div>
  );
}

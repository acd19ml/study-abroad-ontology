// 页面模板（画板各页共用的骨架，docs/ux/conventions.md 第 3 节）：顶栏左边标题和副标题、右边操作，下面可有一排标签，再下面是内容。
// 两栏内容用 Columns：左宽右窄，窗口窄时右栏换到下面。
import type { ReactNode } from "react";
import { Typography } from "antd";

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

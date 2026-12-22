// 学生各页的标签（画板“R1 学生背景与资料”“R1 申请详情”）：每个标签一个地址；申请详情属于“申请”。
import { Tabs } from "antd";
import { useNavigate } from "react-router-dom";

export const STUDENT_TABS = [
  { key: "", label: "概览" }, { key: "background", label: "背景与资料" }, { key: "applications", label: "申请" }, { key: "documents", label: "文书" },
];
export const studentPath = (id: string, tab = "") => `/students/${id}${tab && `/${tab}`}`;

export function StudentTabs({ studentId, active }: { studentId: string; active: string }) {
  const nav = useNavigate();
  return <Tabs className="page-tabs" activeKey={active} onTabClick={(k) => nav(studentPath(studentId, k))} items={STUDENT_TABS} />;
}

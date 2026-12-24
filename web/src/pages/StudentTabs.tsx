// 学生各页的标签（画板“R1 学生背景与资料”“R1 申请详情”）：每个标签一个地址；申请详情属于“申请”。
import { Tabs } from "antd";
import { useNavigate } from "react-router-dom";
import { useCan } from "../me";

const STUDENT_TABS: { key: string; label: string; needs: string[] }[] = [
  { key: "", label: "概览", needs: [] }, { key: "background", label: "背景与资料", needs: [] },
  { key: "applications", label: "申请", needs: ["application:read"] }, { key: "documents", label: "文书", needs: ["application:read", "ps:read"] },
];
/** 能看的标签：除学生本身外，各要其内容的查看权限。 */
export const useStudentTabs = () => {
  const can = useCan();
  return STUDENT_TABS.filter((x) => x.needs.every(can)).map(({ key, label }) => ({ key, label }));
};
export const studentPath = (id: string, tab = "") => `/students/${id}${tab && `/${tab}`}`;

export function StudentTabs({ studentId, active }: { studentId: string; active: string }) {
  const nav = useNavigate();
  const tabs = useStudentTabs();
  return <Tabs className="page-tabs" activeKey={active} onTabClick={(k) => nav(studentPath(studentId, k))} items={tabs} />;
}

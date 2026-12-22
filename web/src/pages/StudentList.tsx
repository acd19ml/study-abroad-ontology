// P1 学生列表（page-map 第 3 节；工单 07）：新建的在前，显示申请数；建立学生（Q-199）。
// 名称、取值名称从模型标签取。
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Card, Form, Input, Modal, Select, Space, Table } from "antd";
import { PageFrame } from "./PageFrame";
import { api, post } from "../api";
import { ElementName, MemberLabel, MemberValue, useLabels } from "../model/labels";
import { ActivityButton, RejectionNote, type Rejected } from "../model/actions";

export const STUDENT = "obj.apply.student";
const CREATE = "act.apply.create_student";

type Row = { id: string; name: string; created_on: string; study_status: string; responsible_consultant: string; applications: number };

export function StudentList() {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [open, setOpen] = useState(false);
  const [rejected, setRejected] = useState<Rejected | null>(null);
  const [form] = Form.useForm();
  const statuses = useLabels().members[`${STUDENT}/study_status`]?.values ?? {};
  const load = () => api.GET("/api/students").then(({ data }) => setRows((data as unknown as { students: Row[] })?.students ?? []));
  useEffect(() => { load(); }, []);

  const create = async () => {
    const v = await form.validateFields();
    setRejected(null);
    const [ok, data] = await post<Rejected>("/api/students", { name: v.name, study_status: v.study_status });
    if (!ok) return setRejected(data);
    setOpen(false);
    form.resetFields();
    load();
  };

  return (
    <PageFrame title="学生" subtitle={rows && `${rows.length} 位学生`} actions={<ActivityButton id={CREATE} type="primary" onClick={() => setOpen(true)} />}>
      <Card><Table<Row> size="small" rowKey="id" loading={rows === null} pagination={false} dataSource={rows ?? []} columns={[
        { title: <MemberLabel object={STUDENT} member="name" />, key: "name", render: (_, r) => <Link to={`/students/${r.id}`}>{r.name}</Link> },
        { title: <MemberLabel object={STUDENT} member="created_on" />, dataIndex: "created_on", width: 120 },
        { title: <MemberLabel object={STUDENT} member="study_status" />, key: "status", width: 140,
          render: (_, r) => <MemberValue object={STUDENT} member="study_status" value={r.study_status} /> },
        { title: <MemberLabel object={STUDENT} member="responsible_consultant" />, dataIndex: "responsible_consultant", width: 140 },
        { title: "申请数", dataIndex: "applications", width: 90 },
      ]} /></Card>
      <Modal open={open} title={<ElementName id={CREATE} />} okText="确定" cancelText="取消"
        onOk={create} onCancel={() => { setOpen(false); setRejected(null); }} destroyOnHidden>
        <Form form={form} layout="vertical">
          <Form.Item name="name" label={<MemberLabel object={STUDENT} member="name" />} rules={[{ required: true, whitespace: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="study_status" label={<MemberLabel object={STUDENT} member="study_status" />} rules={[{ required: true }]}>
            <Select options={Object.entries(statuses).map(([value, label]) => ({ value, label }))} />
          </Form.Item>
        </Form>
        <Space direction="vertical"><RejectionNote r={rejected} /></Space>
      </Modal>
    </PageFrame>
  );
}

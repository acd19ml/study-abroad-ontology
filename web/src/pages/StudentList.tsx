// P1 学生列表（工单 07）：新建的在前，显示申请数；建立学生（Q-199）；名下已有同名学生时先列出来，不是同一个人才填区分说明继续建（Q-294）。
// 名称、取值名称从模型标签取。
import { useState } from "react";
import { Link } from "react-router-dom";
import { Alert, Card, Form, Input, Modal, Select, Space, Table } from "antd";
import { PageFrame } from "./PageFrame";
import { post } from "../api";
import { useGet } from "../data";
import { ElementName, MemberLabel, MemberValue, useLabels } from "../model/labels";
import { useCan } from "../me";
import { ApplicantTypeField, EnglishNameFields } from "../components/student";
import { ActivityButton, RejectionNote, type Rejected } from "../model/actions";

export const STUDENT = "obj.apply.student";
const CREATE = "act.apply.create_student";

type Row = { id: string; name: string; shown_name: string; created_on: string; study_status: string; responsible_consultant: string; applications: number | null; editable?: boolean };

export function StudentList() {
  const data = useGet<{ students: Row[] }>("/api/students");
  const rows = data === undefined ? null : data?.students ?? [];
  const [open, setOpen] = useState(false);
  const counted = useCan()("application:read");
  const [rejected, setRejected] = useState<Rejected | null>(null);
  const [form] = Form.useForm();
  const named = Form.useWatch<string | undefined>("name", form)?.trim();
  const same = named ? (rows ?? []).filter((r) => r.name === named && r.editable !== false) : [];
  const statuses = useLabels().members[`${STUDENT}/study_status`]?.values ?? {};

  const create = async () => {
    const v = await form.validateFields().catch(() => null); // 没填完的，表单自己标出
    if (!v) return;
    setRejected(null);
    const [ok, data] = await post<Rejected>("/api/students", { name: v.name, study_status: v.study_status, distinction: v.distinction ?? null,
      applicant_type: v.applicant_type, surname_en: v.surname_en || null, given_name_en: v.given_name_en || null });
    if (!ok) return setRejected(data);
    setOpen(false);
    form.resetFields();
  };

  return (
    <PageFrame title="学生" subtitle={rows && `${rows.length} 位学生`} actions={<ActivityButton id={CREATE} type="primary" onClick={() => setOpen(true)} />}>
      <Card><Table<Row> size="small" rowKey="id" loading={rows === null} pagination={false} dataSource={rows ?? []} columns={[
        { title: <MemberLabel object={STUDENT} member="name" />, key: "name", render: (_, r) => <Link to={`/students/${r.id}`}>{r.shown_name}</Link> },
        { title: <MemberLabel object={STUDENT} member="created_on" />, dataIndex: "created_on", width: 120 },
        { title: <MemberLabel object={STUDENT} member="study_status" />, key: "status", width: 140,
          render: (_, r) => <MemberValue object={STUDENT} member="study_status" value={r.study_status} /> },
        { title: <MemberLabel object="obj.apply.student" member="responsible_consultant" />, dataIndex: "responsible_consultant", width: 140 },
        ...(counted ? [{ title: "申请数", dataIndex: "applications", width: 90 }] : []),
      ]} /></Card>
      <Modal open={open} title={<ElementName id={CREATE} />} okText="确定" cancelText="取消"
        onOk={create} onCancel={() => { setOpen(false); setRejected(null); }} destroyOnHidden>
        <Form form={form} layout="vertical" initialValues={{ applicant_type: "non_local" }}>
          <Form.Item name="name" label={<MemberLabel object={STUDENT} member="name" />} rules={[{ required: true, whitespace: true }]}>
            <Input />
          </Form.Item>
          {same.length > 0 && <>
            <Alert type="warning" showIcon style={{ marginBottom: 16 }} message="你名下已有同名学生" description={<>
              {same.map((r) => <div key={r.id}><Link to={`/students/${r.id}`}>打开{r.shown_name}</Link> · {r.created_on} 建档 · <MemberValue
                object={STUDENT} member="study_status" value={r.study_status} />{counted && ` · ${r.applications} 个申请`}</div>)}
              <div>不是同一个人时，填写下面一项再继续。</div></>} />
            <Form.Item name="distinction" label={<MemberLabel object={STUDENT} member="distinction" />} rules={[{ required: true, whitespace: true }]}
              extra="如“浙大新闻”，不要写证件号">
              <Input />
            </Form.Item>
          </>}
          <Form.Item name="study_status" label={<MemberLabel object={STUDENT} member="study_status" />} rules={[{ required: true }]}>
            <Select options={Object.entries(statuses).map(([value, label]) => ({ value, label }))} />
          </Form.Item>
          <ApplicantTypeField />
          <EnglishNameFields />
        </Form>
        <Space direction="vertical"><RejectionNote r={rejected} /></Space>
      </Modal>
    </PageFrame>
  );
}

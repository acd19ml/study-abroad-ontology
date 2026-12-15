// 学生列表与学生详情（A 类：按模型和设计稿写，第一步只查看，Q-157）
import { useEffect, useState } from "react";
import { Card, List, Table, Typography } from "antd";
import { AskAbout, client, Label, Val } from "../components/model";
import type { components } from "../gen/api";

type Student = components["schemas"]["Student"];

export function Students() {
  const [rows, setRows] = useState<components["schemas"]["StudentSummary"][]>([]);
  useEffect(() => { client.GET("/students").then(({ data }) => data && setRows(data)); }, []);
  return (
    <Card title={<Label k="obj.apply.student" />}>
      <List dataSource={rows} renderItem={(s) => (
        <List.Item><a href={`#/students/${s.id}`}>{s.name}</a> <Val k="student.study_status" v={s.study_status} /></List.Item>
      )} />
    </Card>
  );
}

export function StudentPage({ id }: { id: string }) {
  const [s, setS] = useState<Student>();
  useEffect(() => { client.GET("/students/{id}", { params: { path: { id } } }).then(({ data }) => setS(data)); }, [id]);
  if (!s) return null;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <Typography.Title level={3}>{s.name}<AskAbout object="obj.apply.student" id={id} /></Typography.Title>
      <Card title={<Label k="obj.apply.application" />}>
        <Table rowKey="id" pagination={false} dataSource={s.applications} columns={[
          { title: "项目", render: (_, a) => <a href={`#/applications/${a.id}`}>{a.school} · {a.program_name}</a> },
          { title: "申请季", dataIndex: "season" },
          { title: <Label k="application.status" />, render: (_, a) => <Val k="application.status" v={a.status} tag /> },
          { title: <Label k="obj.apply.ps_document" />, render: (_, a) => a.ps_document_id ? <a href={`#/ps/${a.ps_document_id}`}>打开</a> : "—" },
        ]} />
      </Card>
      <Card title={<Label k="obj.apply.background_fact" />} extra="第一步只查看；录入随后续待办">
        <Table rowKey="id" pagination={false} dataSource={s.background_facts} columns={[
          { title: "编号", dataIndex: "fact_no", width: 70 },
          { title: <Label k="background_fact.category" />, width: 100, render: (_, f) => <Val k="background_fact.category" v={f.category} /> },
          { title: <Label k="background_fact.content" />, dataIndex: "content" },
          { title: <Label k="background_fact.source" />, width: 140, render: (_, f) => <Val k="background_fact.source" v={f.source} /> },
        ]} />
      </Card>
    </div>
  );
}

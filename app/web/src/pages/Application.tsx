// 申请详情（A 类）：项目要求中的 PS 写作要求 + PS 一行摘要；没有稿件时让 AI 起草
import { useEffect, useState } from "react";
import { Button, Card, Descriptions, Space, Typography, message } from "antd";
import { AskAbout, client, Label, Val, Violation, type ViolationT } from "../components/model";
import type { components } from "../gen/api";

export function limits(r: components["schemas"]["ProgramRequirement"]) {
  const parts = [];
  if (r.ps_word_limit != null) parts.push(`${r.ps_word_limit} 词`);
  if (r.ps_char_limit != null) parts.push(`${r.ps_char_limit} 字符`);
  if (r.ps_point_word_limit != null) parts.push(`每个回答 ${r.ps_point_word_limit} 词`);
  return parts.join(" / ") || "—";
}

export function ApplicationPage({ id }: { id: string }) {
  const [a, setA] = useState<components["schemas"]["Application"]>();
  const [v, setV] = useState<ViolationT>();
  const [busy, setBusy] = useState(false);
  const load = () => client.GET("/applications/{id}", { params: { path: { id } } }).then(({ data }) => setA(data));
  useEffect(() => { load(); }, [id]);
  if (!a) return null;
  const r = a.program_requirement;
  const draft = async () => {
    setBusy(true);
    const { data, error } = await client.POST("/activities/draft_ps", {
      params: { header: { "Idempotency-Key": crypto.randomUUID() } }, body: { application_id: a.id } });
    setBusy(false);
    if (error) return setV(error as ViolationT);
    message.success("已起草，检查单已交你确认");
    location.hash = `#/ps/${(await client.GET("/applications/{id}", { params: { path: { id } } })).data?.ps_document_id ?? ""}`;
    void data;
  };
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div>
        <Typography.Title level={3} style={{ marginBottom: 0 }}>{a.school} · {a.program_name}<AskAbout object="obj.apply.application" id={id} /></Typography.Title>
        <Typography.Text type="secondary"><a href={`#/students/${a.student_id}`}>{a.student_name}</a> · {a.season} · <Val k="application.status" v={a.status} /></Typography.Text>
      </div>
      {v && <Violation v={v} onClose={() => setV(undefined)} />}
      <Card title={<Label k="obj.apply.ps_document" />}>
        {a.ps_document_id
          ? <a href={`#/ps/${a.ps_document_id}`}>打开稿件</a>
          : <Space><Button type="primary" loading={busy} onClick={draft} style={{ background: "#5e3cce" }}>✦ 让 AI 起草</Button>
              <Typography.Text type="secondary">AI 为假实现（第一步），不调用大模型</Typography.Text></Space>}
      </Card>
      <Card title={<Label k="obj.apply.program_requirement" />}>
        <Descriptions column={1} bordered size="small">
          <Descriptions.Item label={<Label k="program_requirement.ps_points" />}>
            <ol style={{ margin: 0, paddingLeft: 18 }}>{(r.ps_points ?? []).map((p, i) => <li key={i}>{p}</li>)}</ol>
          </Descriptions.Item>
          <Descriptions.Item label={<Label k="program_requirement.ps_answer_mode" />}><Val k="program_requirement.ps_answer_mode" v={r.ps_answer_mode} /></Descriptions.Item>
          <Descriptions.Item label="长度上限">{limits(r)}（<Label k="program_requirement.ps_limit_certainty" />：<Val k="program_requirement.ps_limit_certainty" v={r.ps_limit_certainty} />；<Label k="ps_limit_usable" />：{r.facts.ps_limit_usable}）</Descriptions.Item>
          <Descriptions.Item label={<Label k="program_requirement.ps_submission" />}><Val k="program_requirement.ps_submission" v={r.ps_submission} /></Descriptions.Item>
          <Descriptions.Item label={<Label k="program_requirement.ps_extra" />}>{r.ps_extra ?? "—"}</Descriptions.Item>
          <Descriptions.Item label={<Label k="program_requirement.curriculum" />}>{r.curriculum ?? "—"}</Descriptions.Item>
          <Descriptions.Item label={<Label k="program_requirement.source_page" />}>{r.source_page ?? "—"}</Descriptions.Item>
        </Descriptions>
      </Card>
    </div>
  );
}

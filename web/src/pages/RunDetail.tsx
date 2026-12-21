// 观测台：运行详情（US-1901-AC1；Q-246、Q-247）。只读当时记下的快照：推理图（默认显示没用上的节点）、时间轴（耗时与费用并列）、
// 按步回放；回答原文、前文、同一会话各问、反馈、模型调用。查看身份要写原因，留痕。
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Button, Card, Col, Collapse, Descriptions, Empty, Input, List, Modal, Row, Space, Table, Tag, Typography } from "antd";
import { get, post } from "../api";
import { Graph, type Selection } from "../ask/Graph";
import { stepsOf, type GraphData, type SavedStep } from "../ask/Inspector";
import { Answer, type Part } from "../ask/Answer";
import { KIND, STATUS, when, yuan } from "./observe-labels";

type Detail = {
  id: string; kind: string; activity_id: string | null; actor: string | null; via: string | null; outcome: string; status?: string;
  model_version: string; started_at: string; duration_ms: number | null; cost: number; unsupported?: number; hidden: boolean; hidden_at: string | null;
  question?: string; history?: { question: string; answer: string }[]; parts?: Part[]; graph?: GraphData; steps: SavedStep[];
  failed_step?: string | null; request?: unknown; transition?: unknown;
  llm_calls: { task: string; model: string; tokens_in: number; tokens_out: number; duration_ms: number; cost: number; outcome: string; at: string }[];
  feedback: { verdict: string; note: string | null; created_at: string }[];
  conversation: { question: string; status: string; run_id: string | null; created_at: string }[];
};

export function RunDetail() {
  const { id } = useParams();
  const [d, setD] = useState<Detail | null | undefined>(undefined);
  const [sel, setSel] = useState<Selection>({});
  const [showUnused, setShowUnused] = useState(true);
  const [upTo, setUpTo] = useState<number | undefined>();
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  const [who, setWho] = useState<{ actor: string | null; feedback_by: string[] } | null>(null);
  useEffect(() => { setD(undefined); setUpTo(undefined); setWho(null); get<Detail>(`/api/runs/${id}`).then(setD); }, [id]);
  if (d === undefined) return <Card loading />;
  if (d === null) return <Empty description="没有这个运行" />;
  const steps = stepsOf(d.steps);
  const [sn, sc] = STATUS[d.status ?? d.outcome] ?? [d.status ?? d.outcome, "default"];
  const reveal = async () => {
    const [ok, body] = await post<{ actor: string | null; feedback_by: string[] }>(`/api/runs/${id}/reveal-advisor`, { reason: reason.trim() });
    if (ok) { setWho(body); setAsking(false); setReason(""); }
  };
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Card size="small" title={<Space><Link to="/observe">观测台</Link><span>/</span><span>{d.question ?? d.activity_id ?? d.id}</span></Space>}
        extra={<Button size="small" onClick={() => setAsking(true)}>查看身份</Button>}>
        <Descriptions size="small" column={4} items={[
          { key: "k", label: "类别", children: KIND[d.kind] ?? d.kind },
          { key: "s", label: "状态", children: <Tag color={sc}>{sn}</Tag> },
          { key: "t", label: "时间", children: when(d.started_at) },
          { key: "ms", label: "耗时", children: d.duration_ms == null ? "—" : `${d.duration_ms} ms` },
          { key: "c", label: "费用", children: yuan(d.cost) },
          { key: "v", label: "模型版本", children: d.model_version },
          { key: "a", label: "执行者", children: `${d.actor ?? "未记录"}${d.via ? ` · ${d.via}` : ""}` },
          { key: "u", label: "越界", children: d.unsupported ? <Tag color="red">无依据 {d.unsupported} 处</Tag> : "无" },
          ...(d.hidden ? [{ key: "h", label: "会话", children: <Tag>已删除{d.hidden_at ? `（${when(d.hidden_at)}）` : ""}</Tag> }] : []),
          ...(d.failed_step ? [{ key: "f", label: "失败于", children: d.failed_step }] : []),
          ...(who ? [{ key: "w", label: "身份", children: `提问人：${who.actor ?? "未记录"}；反馈人：${who.feedback_by.join("、") || "无"}` }] : []),
        ]} />
      </Card>
      <Row gutter={12}>
        <Col span={14}>
          <Card size="small" title="推理与时间轴">
            {steps.length > 0 && (
              <Space wrap size={4} style={{ marginBottom: 8 }}>
                <span>回放：</span>
                {steps.map((s) => (
                  <Button key={s.step} size="small" type={upTo === s.step ? "primary" : "default"} aria-label={`回放到第 ${s.step} 步`}
                    onClick={() => setUpTo(s.step)}>{s.step}</Button>
                ))}
                <Button size="small" type={upTo === undefined ? "primary" : "default"} onClick={() => setUpTo(undefined)}>全部</Button>
              </Space>
            )}
            {d.graph || steps.length ? (
              <Graph nodes={d.graph?.nodes ?? []} edges={d.graph?.edges ?? []} steps={steps} selection={sel} onSelect={setSel}
                showUnused={showUnused} onShowUnused={setShowUnused} upTo={upTo} height={420} />
            ) : <Empty description="这次运行没有记录步骤" />}
          </Card>
        </Col>
        <Col span={10}>
          <Space direction="vertical" style={{ width: "100%" }}>
            {d.question !== undefined && (
              <Card size="small" title={`问：${d.question}`}>
                <Answer parts={d.parts ?? []} status={d.status ?? "completed"} names={{}} />
              </Card>
            )}
            {d.feedback.length > 0 && (
              <Card size="small" title="反馈">
                <List size="small" dataSource={d.feedback} renderItem={(f) => (
                  <List.Item><Space><Tag color="orange">答错了</Tag><span>{f.note ?? "（没写说明）"}</span>
                    <Typography.Text type="secondary">{when(f.created_at)}</Typography.Text></Space></List.Item>)} />
              </Card>
            )}
            <Collapse size="small" defaultActiveKey={["history"]} items={[
              ...(d.history ? [{ key: "history", label: `模型看到的前文（${d.history.length} 问）`, children: d.history.length ? (
                <List size="small" dataSource={d.history} renderItem={(h) => (
                  <List.Item><Space direction="vertical" size={0}><strong>{h.question}</strong><span>{h.answer}</span></Space></List.Item>)} />
              ) : "没有前文" }] : []),
              ...(d.conversation.length ? [{ key: "conv", label: `同一会话（${d.conversation.length} 问）`, children: (
                <List size="small" dataSource={d.conversation} renderItem={(m) => (
                  <List.Item>{m.run_id && m.run_id !== d.id ? <Link to={`/observe/runs/${m.run_id}`}>{m.question}</Link> : <strong>{m.question}</strong>}
                    <Tag>{(STATUS[m.status] ?? [m.status])[0]}</Tag></List.Item>)} />) }] : []),
              { key: "calls", label: `模型调用（${d.llm_calls.length}）`, children: (
                <Table size="small" rowKey={(r) => r.at} pagination={false} dataSource={d.llm_calls} columns={[
                  { title: "时间", dataIndex: "at", render: when }, { title: "任务", dataIndex: "task" }, { title: "模型", dataIndex: "model" },
                  { title: "token", render: (_, r) => `${r.tokens_in} / ${r.tokens_out}` },
                  { title: "耗时", dataIndex: "duration_ms", render: (v) => `${v} ms` }, { title: "费用", dataIndex: "cost", render: yuan },
                ]} />) },
              ...(d.kind !== "ask" ? [{ key: "req", label: "输入与结果", children: <pre className="run-json">{JSON.stringify({ request: d.request, transition: d.transition }, null, 2)}</pre> }] : []),
            ]} />
          </Space>
        </Col>
      </Row>
      <Modal title="查看是谁提问、谁反馈的" open={asking} okText="确定" cancelText="取消" okButtonProps={{ disabled: !reason.trim() }}
        onOk={reveal} onCancel={() => setAsking(false)}>
        <Typography.Paragraph type="secondary">每次查看都会记下查看人、时间和原因。</Typography.Paragraph>
        <Input.TextArea aria-label="查看原因" value={reason} onChange={(e) => setReason(e.target.value)} rows={2} placeholder="例如：联系核实答错的情况" />
      </Modal>
    </Space>
  );
}

// 观测台：运行详情（US-1901-AC1；Q-246、Q-247）。只读当时记下的快照：推理图（默认显示没用上的节点）、时间轴（耗时与费用并列）、
// 按步回放；回答原文、前文、同一会话各问、反馈、模型调用。默认隐去姓名和身份；查看原文和身份要写原因，留痕，离开这一页后恢复隐去。
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Button, Card, Collapse, Descriptions, Empty, Input, List, Modal, Space, Tag, Typography } from "antd";
import { post } from "../api";
import { useGet } from "../data";
import { Only } from "../me";
import { Columns, PageFrame } from "./PageFrame";
import { Graph, type Selection } from "../ask/Graph";
import { stepsOf, type GraphData } from "../ask/Inspector";
import { Answer, type Part } from "../ask/Answer";
import { COMPONENTS } from "../components";
import { useLabels } from "../model/labels";
import { Attribution, type Case } from "./Attribution";
import { Tip, useTopic } from "./ObserveTabs";
import { Replay, type Kept } from "./Replay";
import { RepeatCard } from "./Repeat";
import { Judge } from "./Spot";
import { HIT, share } from "./Thread";
import { Input as RunInput, LlmCalls, Result, type LlmCall, type Outcome, type Request } from "./RunIO";
import { byWhom, KIND, STATUS, took, when, yuan } from "./observe-labels";

type Detail = Outcome & {
  id: string; kind: string; activity_id: string | null; actor: string | null; via: string | null; outcome: string; status?: string;
  model_version: string; started_at: string; expired_at?: string | null; duration_ms: number | null; cost: number; unsupported?: number; hidden: boolean; hidden_at: string | null;
  topic?: string | null; first_ms?: number | null; unanswered?: string | null; checks?: { criterion: string; note: string | null }[]; recheck_of?: string | null;
  case?: Case | null; choices?: Parameters<typeof Attribution>[0]["choices"] | null; system?: string | null;
  question?: string; history?: { question: string; answer: string }[]; parts?: Part[]; graph?: GraphData; steps: Kept[];
  failed_step?: string | null; request?: Request; file_name?: string | null; returns?: Record<string, unknown>;
  llm_calls: LlmCall[];
  feedback: { source: string; passed: boolean; note: string | null; created_at: string }[];
  conversation: { question: string | null; status: string; run_id: string | null; created_at: string }[];
};

export function RunDetail() {
  const { id } = useParams();
  const { elements } = useLabels(), topic = useTopic();
  const masked = useGet<Detail>(`/api/runs/${id}`);
  const [sel, setSel] = useState<Selection>({});
  const [showUnused, setShowUnused] = useState(true);
  const [upTo, setUpTo] = useState<number | undefined>();
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  const [who, setWho] = useState<{ actor: string | null; feedback_by: string[]; original: Detail } | null>(null);
  const d = who?.original ?? masked;
  useEffect(() => { setUpTo(undefined); setWho(null); }, [id]);
  if (d === undefined) return <Card loading />;
  if (d === null) return <Empty description="没有这个运行" />;
  const steps = stepsOf(d.steps), known = d.llm_calls.filter((c) => c.tokens_cached != null), sum = (f: (c: LlmCall) => number, calls = d.llm_calls) => calls.reduce((n, c) => n + f(c), 0);
  const [sn, sc] = STATUS[d.status ?? d.outcome ?? "generating"] ?? [d.status ?? d.outcome, "default"];
  const reveal = async () => {
    const [ok, body] = await post<{ actor: string | null; feedback_by: string[]; original: Detail }>(`/api/runs/${id}/reveal-advisor`, { reason: reason.trim() });
    if (ok) { setWho(body); setAsking(false); setReason(""); }
  };
  return (
    <PageFrame title={d.question ?? (d.activity_id ? elements[d.activity_id]?.name ?? d.activity_id : d.file_name ?? (d.expired_at ? KIND[d.kind] ?? d.kind : d.id))} subtitle={<><Link to="/observe">观测台</Link> › {KIND[d.kind] ?? d.kind} · {when(d.started_at)}</>}
      actions={<><Tag color={sc}>{sn}</Tag>{!d.expired_at && <Only permission="run:reveal_run_actor"><Button size="small" onClick={() => setAsking(true)}>查看原文和身份</Button></Only>}</>}>
      <Card size="small">
        {d.expired_at && <Typography.Paragraph type="secondary">原文已于 {when(d.expired_at)} 到期删除，只保留指标。</Typography.Paragraph>}
        <Descriptions size="small" column={4} items={[
          { key: "ms", label: "耗时", children: took(d.duration_ms) },
          ...(d.kind === "ask" ? [{ key: "f1", label: <Tip t="从开始执行到看到第一段回答，包括 AI 思考和查询的时间">等待首段</Tip>, children: took(d.first_ms) }, { key: "ty", label: "问题类型", children: topic(d.topic) }] : []),
          ...(d.llm_calls.length ? [{ key: "hit", label: <Tip t={HIT}>缓存命中率</Tip>, children: share(sum((c) => c.tokens_cached!, known), sum((c) => c.tokens_in, known)) },
            { key: "tk", label: "输入 / 输出", children: `${sum((c) => c.tokens_in).toLocaleString()} / ${sum((c) => c.tokens_out).toLocaleString()} token` }] : []),
          { key: "c", label: "费用", children: yuan(d.cost) },
          { key: "v", label: "模型版本", children: d.model_version },
          { key: "a", label: "执行者", children: byWhom(d.actor, d.via) },
          ...(d.kind === "ask" ? [{ key: "u", label: "越界", children: d.unsupported ? <Tag color="red">无依据 {d.unsupported} 处</Tag> : "无" }] : []),
          ...(d.checks?.length ? [{ key: "ck", label: "系统查出", children: d.checks.map((c) => <Tag key={c.criterion} color="orange">{c.criterion}{c.note && `（${c.note}）`}</Tag>) }] : []),
          ...(d.unanswered ? [{ key: "un", label: "AI 答不了", children: d.unanswered }] : []),
          ...(d.recheck_of ? [{ key: "re", label: "核对改正", children: <Link to={`/observe/runs/${d.recheck_of}`}>原来的运行</Link> }] : []),
          ...(d.hidden ? [{ key: "h", label: "会话", children: <Tag>已删除{d.hidden_at ? `（${when(d.hidden_at)}）` : ""}</Tag> }] : []),
          ...(d.failed_step ? [{ key: "f", label: "失败于", children: d.failed_step }] : []),
          ...(who ? [{ key: "w", label: "身份", children: `提问人：${who.actor ?? "未记录"}；反馈人：${who.feedback_by.join("、") || "无"}` }] : []),
        ]} />
      </Card>
      <Columns left={<>
            {d.question !== undefined && (
              <Card size="small" title={`问：${d.question}`}>
                <Answer components={COMPONENTS} parts={d.parts ?? []} steps={steps} nodes={d.graph?.nodes} status={d.status ?? "completed"} names={{}} />
              </Card>
            )}
          {d.kind !== "ask" && <>
            <Card size="small" title="输入">{d.kind === "file_parse" ? d.file_name ?? "文件已删除" : <RunInput request={d.request ?? null} />}</Card>
            <Card size="small" title="结果"><Result d={d} /></Card>
          </>}
          {(d.kind === "ask" || steps.length > 0) && <Card size="small" title="推理与时间轴">
            {steps.length > 0 && (
              <Replay steps={steps} kept={d.steps} upTo={upTo} onChange={(n) => { setUpTo(n); setSel(n === undefined ? {} : { step: n }); }} returns={d.returns} before={d.history?.length ?? 0} />
            )}
            {d.graph || steps.length ? (
              <Graph nodes={d.graph?.nodes ?? []} edges={d.graph?.edges ?? []} steps={steps} selection={sel} onSelect={setSel}
                showUnused={showUnused} onShowUnused={setShowUnused} upTo={upTo} detailed returns={d.returns} />
            ) : <Empty description="这次运行没有记录步骤" />}
          </Card>}
      </>} right={<>
            <Judge run={d.id} />
            <RepeatCard run={d.id} />
            {d.case && d.choices && <Attribution key={`${d.id} ${d.case.same_as ?? ""} ${!!d.case.draft}`} run={d.id} question={d.question ?? null} topic={d.topic ?? null} choices={d.choices} expired={!!d.expired_at} x={d.case} />}
            {d.feedback.length > 0 && (
              <Card size="small" title="反馈">
                <List size="small" dataSource={d.feedback} renderItem={(f) => (
                  <List.Item><Space><Tag color={f.passed ? "green" : "orange"}>{f.source === "spot" ? "抽查：" : ""}{f.passed ? "答对" : "答错了"}</Tag><span>{f.note ?? (f.passed ? "" : "（没写说明）")}</span>
                    <Typography.Text type="secondary">{when(f.created_at)}</Typography.Text></Space></List.Item>)} />
              </Card>
            )}
            <Collapse size="small" defaultActiveKey={d.kind === "ask" ? ["history"] : ["calls"]} items={[
              ...(d.history ? [{ key: "history", label: `模型看到的前文（${d.history.length} 问）`, children: d.history.length ? (
                <List size="small" dataSource={d.history} renderItem={(h) => (
                  <List.Item><Space direction="vertical" size={0}><strong>{h.question}</strong><span>{h.answer}</span></Space></List.Item>)} />
              ) : "没有前文" }] : []),
              ...(d.conversation.length ? [{ key: "conv", label: `同一会话（${d.conversation.length} 问）`, extra: <Link to={`/observe/runs/${d.id}/thread`}>看整段对话</Link>, children: (
                <List size="small" dataSource={d.conversation} renderItem={(m, i) => (
                  <List.Item style={m.run_id === d.id ? { background: "var(--accent-soft, #f0f6ff)" } : undefined}><span style={{ flex: 1 }}>{i + 1}. {m.run_id && m.run_id !== d.id ? <Link to={`/observe/runs/${m.run_id}`}>{m.question ?? "（原文已到期删除）"}</Link> : <strong>{m.question ?? "（原文已到期删除）"}</strong>}</span>
                    <Tag>{(STATUS[m.status] ?? [m.status])[0]}</Tag></List.Item>)} />) }] : []),
              { key: "calls", label: `模型调用（${d.llm_calls.length}）`, children: <LlmCalls calls={d.llm_calls} /> },
              ...(d.system ? [{ key: "system", label: "系统提示", children: <pre className="run-json">{d.system}</pre> }] : []),
            ]} />
      </>} />
      <Modal title="查看原文，以及是谁提问、谁反馈的" open={asking} okText="确定" cancelText="取消" okButtonProps={{ disabled: !reason.trim() }}
        onOk={reveal} onCancel={() => setAsking(false)}>
        <Typography.Paragraph type="secondary">每次查看都会记下查看人、时间和原因。</Typography.Paragraph>
        <Input.TextArea aria-label="查看原因" value={reason} onChange={(e) => setReason(e.target.value)} rows={2} placeholder="例如：联系核实答错的情况" />
      </Modal>
    </PageFrame>
  );
}

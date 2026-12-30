// 观测台：抽查没有反馈的回答（US-1901-AC15；observe.md 3.2）。同一时段每次取到同一批；判错的进入归因。
// 列表只显示结果，判断在运行详情中做：看过回答和依据才能判断（Q-334）。
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Button, Card, Empty, Input, Radio, Space, Tag, Typography } from "antd";
import { post } from "../api";
import { useGet } from "../data";
import { Only } from "../me";
import { useUrl } from "../url";
import { ObserveTabs, useTopic } from "./ObserveTabs";
import { PageFrame } from "./PageFrame";
import { usePeriod } from "./Questions";

type Row = { id: string; question: string | null; topic: string | null; spot: { passed: boolean; note: string | null } | null };
type Batch = { since: string; until: string; batch: number };

const useBatch = (b: Batch | null) => useGet<{ runs: Row[] }>(b && `/api/runs?view=spot&since=${b.since}&until=${b.until}&batch=${b.batch}`, { keep: true })?.runs;
const runOf = (id: string, b: Batch) => `/observe/runs/${id}?spot=${b.batch}&since=${b.since}&until=${b.until}`;
const Verdict = ({ v }: { v: Row["spot"] }) => (v ? <Tag color={v.passed ? "green" : "orange"}>{v.passed ? "答对" : "答错"}</Tag> : <Tag>未判断</Tag>);
const Why = ({ v }: { v: Row["spot"] }) => (v?.passed === false ? <div>错在：{v.note}　<Typography.Text type="secondary">已加入归因</Typography.Text></div> : null);

export function Spot() {
  const { since, until, picker } = usePeriod(7), [url, setUrl] = useUrl(), topic = useTopic();
  const batch = Number(url.batch) || 1, rows = useBatch({ since, until, batch }), left = rows?.filter((r) => !r.spot).length ?? 0;
  return (
    <PageFrame title="观测台" subtitle="从没有反馈的回答中抽取，点进去判断对错。只用于改进 AI，不显示是谁问的" tabs={<ObserveTabs at="spot" />} actions={picker}>
      <Card loading={!rows} title={!rows?.length ? "没有可以抽查的回答" : left ? `这一批还有 ${left} 条` : "这一批已判断完"}
        extra={<Space>{batch > 1 && <Button size="small" onClick={() => setUrl({ batch: `${batch - 1}` })}>上一批</Button>}<Button size="small" disabled={(rows?.length ?? 0) < 10} onClick={() => setUrl({ batch: `${batch + 1}` })}>下一批</Button></Space>}>
        {rows?.length ? rows.map((r) => (
          <div key={r.id} className="spot" data-testid="spot">
            <div className="spot-main"><Link to={runOf(r.id, { since, until, batch })}>{r.question ?? "（内容已到期删除）"}</Link>
              <div><Typography.Text type="secondary">{topic(r.topic)}</Typography.Text></div><Why v={r.spot} /></div>
            <Verdict v={r.spot} />
          </div>)) : <Empty description="这个时段没有" />}
      </Card>
    </PageFrame>
  );
}

/** 运行详情中的判断：只在从抽查点进来时显示，可以接着看下一条。 */
export function Judge({ run }: { run: string }) {
  const [url] = useSearchParams(), since = url.get("since"), until = url.get("until"), n = Number(url.get("spot"));
  const from = n && since && until ? { since, until, batch: n } : null, rows = useBatch(from);
  if (!from || !rows) return null;
  const k = rows.findIndex((r) => r.id === run), next = rows[k + 1];
  return (
    <Card size="small" title="抽查" data-testid="judge" extra={k >= 0 && <Typography.Text type="secondary">{`第 ${k + 1} / ${rows.length} 条`}</Typography.Text>}>
      {k < 0 ? <Typography.Paragraph type="secondary">提问人已经反馈，或这一问不在这一批中，不用判断。</Typography.Paragraph>
        : <Only permission="run:improve"><One key={run} r={rows[k]} /></Only>}
      <Space size="middle" style={{ marginTop: 8 }}>{next && <Link to={runOf(next.id, from)}>下一条</Link>}<Link to={`/observe/spot?since=${since}&until=${until}&batch=${n}`}>回到这一批</Link></Space>
    </Card>
  );
}

function One({ r }: { r: Row }) {
  const [picked, setPicked] = useState<boolean | null>(null), [why, setWhy] = useState(r.spot?.note ?? ""), [error, setError] = useState("");
  const send = async (passed: boolean, note?: string) => {
    const [ok, body] = await post<{ detail?: string }>(`/api/runs/${r.id}/evaluation`, { passed, note: note ?? null });
    setError(ok ? "" : body.detail ?? "没有保存");
    if (ok) setPicked(null);
  };
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Typography.Text>这个回答对不对？按当时查到的内容判断。</Typography.Text>
      <Radio.Group optionType="button" value={picked ?? r.spot?.passed} options={[{ value: true, label: "答对" }, { value: false, label: "答错" }]}
        onChange={(e) => (e.target.value ? void send(true) : setPicked(false))} />
      {picked === false ? <Space.Compact block><Input aria-label="错在哪里" placeholder="错在哪里（必填）" value={why} onChange={(e) => setWhy(e.target.value)} />
        <Button disabled={!why.trim()} onClick={() => send(false, why.trim())}>确定</Button></Space.Compact> : <Why v={r.spot} />}
      {error && <Typography.Text type="danger">{error}</Typography.Text>}
    </Space>
  );
}

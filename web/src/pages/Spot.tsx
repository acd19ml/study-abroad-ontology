// 观测台：抽查没有反馈的回答（US-1901-AC15；observe.md 3.2）。同一时段每次取到同一批；判错的进入归因。
import { useState } from "react";
import { Button, Card, Empty, Input, Radio, Space, Typography } from "antd";
import { post } from "../api";
import { useGet } from "../data";
import { ObserveTabs, useTopic } from "./ObserveTabs";
import { PageFrame } from "./PageFrame";
import { Asking, usePeriod } from "./Questions";

type Row = { id: string; question: string | null; topic: string | null; spot: { passed: boolean; note: string | null } | null };

function One({ r }: { r: Row }) {
  const topic = useTopic();
  const [picked, setPicked] = useState<boolean | null>(null), [why, setWhy] = useState(r.spot?.note ?? ""), [error, setError] = useState("");
  const send = async (passed: boolean, note?: string) => {
    const [ok, body] = await post<{ detail?: string }>(`/api/runs/${r.id}/evaluation`, { passed, note: note ?? null });
    setError(ok ? "" : body.detail ?? "没有保存");
    if (ok) setPicked(null);
  };
  const asking = picked === false;
  return (
    <div className="spot" data-testid="spot">
      <div className="spot-main"><Asking a={{ run_id: r.id, question: r.question }} />
        <div><Typography.Text type="secondary">{topic(r.topic)}</Typography.Text></div>
        {asking && <Space.Compact block style={{ marginTop: 6 }}><Input aria-label="错在哪里" placeholder="错在哪里（必填）" value={why} onChange={(e) => setWhy(e.target.value)} />
          <Button disabled={!why.trim()} onClick={() => send(false, why.trim())}>确定</Button></Space.Compact>}
        {!asking && r.spot?.passed === false && <div>错在：{r.spot.note}　<Typography.Text type="secondary">已加入归因</Typography.Text></div>}
        {error && <Typography.Text type="danger">{error}</Typography.Text>}
      </div>
      <Radio.Group size="small" optionType="button" value={picked ?? r.spot?.passed} options={[{ value: true, label: "答对" }, { value: false, label: "答错" }]}
        onChange={(e) => (e.target.value ? void send(true) : setPicked(false))} />
    </div>
  );
}

export function Spot() {
  const { since, until, picker } = usePeriod(7), [batch, setBatch] = useState(1);
  const rows = useGet<{ runs: Row[] }>(`/api/runs?view=spot&since=${since}&until=${until}&batch=${batch}`, { keep: true })?.runs;
  const left = rows?.filter((r) => !r.spot).length ?? 0;
  return (
    <PageFrame title="观测台" subtitle="从没有反馈的回答中抽取，判断对错。只用于改进 AI，不显示是谁问的" tabs={<ObserveTabs at="spot" />} actions={picker}>
      <Card loading={!rows} title={!rows?.length ? "没有可以抽查的回答" : left ? `这一批还有 ${left} 条` : "这一批已判断完"}
        extra={<Space>{batch > 1 && <Button size="small" onClick={() => setBatch(batch - 1)}>上一批</Button>}<Button size="small" disabled={(rows?.length ?? 0) < 10} onClick={() => setBatch(batch + 1)}>下一批</Button></Space>}>
        {rows?.length ? rows.map((r) => <One key={r.id} r={r} />) : <Empty description="这个时段没有" />}
      </Card>
    </PageFrame>
  );
}

// 我的反馈（US-1905）：自己标过“答错了”的回答，后来怎样了。只有状态和结论。
import { Link } from "react-router-dom";
import { Card, Empty, Table, Tag, Typography } from "antd";
import { useGet } from "../data";
import { PageFrame } from "./PageFrame";
import { when } from "./observe-labels";

type Item = { at: string; note: string | null; question: string | null; conversation: string | null; state: string; said: string | null };
const STATE: Record<string, [string, string]> = { open: ["待处理", "default"], settled: ["正在改", "blue"], fixed: ["已改正", "green"], invalid: ["反馈不成立", "default"] };

export function MyFeedback() {
  const items = useGet<{ items: Item[] }>("/api/my-feedback")?.items;
  return (
    <PageFrame title="我的反馈" subtitle="你标过“答错了”的回答，后来怎样了">
      <Card><Table<Item> size="small" rowKey="at" loading={!items} pagination={{ pageSize: 20, hideOnSinglePage: true }} dataSource={items ?? []} locale={{ emptyText: <Empty description="还没有反馈过" /> }} columns={[
        { title: "提问", render: (_, x) => <>{x.conversation ? <Link to={`/ask/${x.conversation}`}>{x.question}</Link> : x.question}{x.note && <div><Typography.Text type="secondary">你写的：{x.note}</Typography.Text></div>}</> },
        { title: "反馈时间", width: 170, render: (_, x) => when(x.at) },
        { title: "状态", width: 110, render: (_, x) => <Tag color={STATE[x.state][1]}>{STATE[x.state][0]}</Tag> },
        { title: "结论", width: 330, render: (_, x) => x.said ?? "—" },
      ]} /></Card>
    </PageFrame>
  );
}

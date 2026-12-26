// 官网问题（US-0402-AC8）：没能从官网取得、又不归顾问处理的要求。按处理的人分组，同一学校、同一原因一行；只供查看，处理在学校配置、解析规则或模型中进行。
import { Card, Empty, Popover, Table, Typography } from "antd";
import { HANDLER, ItemName } from "../components/requirement";
import { useGet } from "../data";
import { localDay as day } from "../model/time";
import { PageFrame } from "./PageFrame";

type Program = { id: string; program_name: string; page: string | null };
type Cause = { school_name: string; cause: string; reason: string; items: string[]; programs: Program[]; page: string | null; found_at: string };
const GROUPS: [string, string][] = [["unreadable", "页面取不到或读不出"], ["not_modeled", "官网写了，但系统记不下"]];

const Page = ({ url, children }: { url: string; children: string }) => <Typography.Link href={url} target="_blank" rel="noreferrer">{children}</Typography.Link>;

function Programs({ rows }: { rows: Program[] }) {
  return <Popover trigger="click" content={<div className="issue-programs">{rows.map((x) => <div key={x.id}>{x.page ? <Page url={x.page}>{x.program_name}</Page> : x.program_name}</div>)}</div>}>
    <Typography.Link>{rows.length} 个项目</Typography.Link></Popover>;
}

export function SiteIssues() {
  const found = useGet<{ causes: Cause[] }>("/api/pending-causes")?.causes;
  return (
    <PageFrame title="官网问题" subtitle="没能从官网取得的要求。同一学校、同一原因只列一行；要顾问核对的在工作台，不在这里">
      {GROUPS.map(([cause, title]) => {
        const rows = found?.filter((x) => x.cause === cause) ?? [];
        return (
          <Card key={cause} title={title} extra={<Typography.Text type="secondary">{HANDLER[cause]}</Typography.Text>} style={{ marginBottom: 16 }}>
            <Table<Cause> size="small" rowKey={(x) => x.school_name + x.reason} loading={!found} dataSource={rows} pagination={{ pageSize: 20, hideOnSinglePage: true }} locale={{ emptyText: <Empty description="没有" /> }} columns={[
              { title: "学校", dataIndex: "school_name", width: 140 },
              { title: "原因", render: (_, x) => <>{x.reason}{x.page && <> · <Page url={x.page}>来源页面</Page></>}</> },
              { title: "要求", width: 260, render: (_, x) => x.items.map((i, k) => <span key={i}>{k > 0 && "、"}<ItemName item={i} /></span>) },
              { title: "涉及", width: 110, render: (_, x) => <Programs rows={x.programs} /> },
              { title: "最早发现", width: 120, render: (_, x) => day(x.found_at) },
            ]} />
          </Card>);
      })}
    </PageFrame>
  );
}

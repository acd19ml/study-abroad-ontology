import { useEffect, useState } from "react";
import { Alert, Empty, List, Spin } from "antd";
import { api } from "../api";

type Data = { items: unknown[]; missing_sources: string[] };

// 工作台：汇总各模块的事项（web.md 第 3 节）。发布 1 的事项提供方随各功能接入（工单 06 起）。
export function Workbench() {
  const [data, setData] = useState<Data | null>(null);
  useEffect(() => {
    api.GET("/api/workbench-items").then(({ data }) => setData((data as Data) ?? { items: [], missing_sources: [] }));
  }, []);
  if (!data) return <Spin />;
  return (
    <>
      {data.missing_sources.length > 0 && (
        <Alert type="warning" showIcon message={`部分来源未取到：${data.missing_sources.join("、")}`} style={{ marginBottom: 16 }} />
      )}
      {data.items.length === 0 ? <Empty description="暂无待处理事项" /> : <List dataSource={data.items} renderItem={(x) => <List.Item>{JSON.stringify(x)}</List.Item>} />}
    </>
  );
}

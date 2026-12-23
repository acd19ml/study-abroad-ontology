// 稿件的业务组件（前端架构第 3 节）：稿件页和工作台共用，只接收数据，不查询。
import { Typography } from "antd";

/** 长度检查的依据，一行写完。 */
export function Basis({ basis }: { basis?: Record<string, unknown> }) {
  if (!basis || !Object.keys(basis).length) return null;
  return <Typography.Text type="secondary">依据：{Object.entries(basis).map(([k, v]) => `${k}：${v}`).join("；")}</Typography.Text>;
}

// 对话中能改筛选的“项目列表”：先显示回答当时的数据；改了条件，用页面的同一个接口重新取。
import { useState } from "react";
import { Checkbox, Input, Select, Space } from "antd";
import { useGet } from "../data";
import { ProgramListCard, type ListData, type Listed } from "./programs";

type Filters = { school?: string; college?: string; name?: string; closed?: boolean };
const SHOWN = 20;  // 与回答中一次列出的条数相同
const rowsOf = (d: ListData) => d.groups.flatMap((g) => g.schools.flatMap((s) => s.programs.map((p) => ({ ...p, school_name: s.school_name, region: g.region }))));
const options = (xs: (string | null | undefined)[]) => [...new Set(xs.filter(Boolean) as string[])].map((value) => ({ value, label: value }));

export function FilteredPrograms({ data, onChange }: { data: Listed; onChange: (f: Filters) => void }) {
  const [f, setF] = useState<Filters | null>(null);  // 空：没有改过
  const now = f ?? (data.filters as Filters);
  const every = rowsOf(useGet<ListData>("/api/programs") ?? { groups: [], actions: {} });
  const query = new URLSearchParams(Object.entries(now).flatMap(([k, v]) => (v == null || v === "" ? [] : [[k, String(v)]])));
  const got = useGet<ListData>(f ? `/api/programs?${query}` : null);
  const rows = got && rowsOf(got);
  const to = (patch: Filters) => { const next = { ...now, ...patch }; setF(next); onChange(next); };
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Space wrap>
        <Select allowClear size="small" aria-label="学校" placeholder="全部学校" style={{ width: 160 }} value={now.school} options={options(every.map((p) => p.school_name))}
          onChange={(school) => to({ school, college: undefined })} />
        <Select allowClear size="small" aria-label="学院" placeholder="全部学院" style={{ width: 200 }} value={now.college} onChange={(college) => to({ college })}
          options={options(every.filter((p) => !now.school || p.school_name === now.school).map((p) => p.college))} />
        <Input allowClear size="small" aria-label="名称" placeholder="项目名称" style={{ width: 140 }} defaultValue={now.name}
          onBlur={(e) => { if (e.target.value.trim() !== (now.name ?? "")) to({ name: e.target.value.trim() || undefined }); }} onPressEnter={(e) => e.currentTarget.blur()} />
        <Checkbox checked={now.closed === false} onChange={(e) => to({ closed: e.target.checked ? false : undefined })}>只看未截止</Checkbox>
      </Space>
      {rows?.length === 0 ? <span className="ask-empty">没有符合条件的项目</span>
        : <ProgramListCard data={rows ? { programs: rows.slice(0, SHOWN), total: rows.length, filters: now } : data} />}
    </Space>
  );
}

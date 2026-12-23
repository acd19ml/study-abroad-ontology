// P5 项目知识库列表（设计稿“R1 · 项目知识库列表”；列与排序 Q-229）：按国家或地区、学校分组，按待核对项数排在前。
import { useEffect, useMemo, useRef, useState } from "react";
import { Alert, Card, Empty, Input, Select, Space, Typography } from "antd";
import { post } from "../api";
import { useGet } from "../data";
import { useUrl } from "../url";
import { ActivityButton, RejectionNote, type Rejected } from "../model/actions";
import { TaskProgress } from "./TaskProgress";
import { PageFrame, PageLoading } from "./PageFrame";
import { byCollege, college, ProgramTable, type ListData, type School } from "../components/programs";

const RESYNC = "act.apply.request_resync";

export function ProgramList() {
  const data = useGet<ListData>("/api/programs");
  const [url, setUrl] = useUrl();
  const { name = "", closed = "", region = "", school = "", college: unit = "" } = url;
  const at = { region, school, college: unit };  // 左栏选中的国家或地区、学校、学院；空为全部
  const [tasks, setTasks] = useState<string[]>([]);
  const [rejected, setRejected] = useState<Rejected | null>(null);

  // 搜索由后端按与问 AI 相同的规则执行；左栏的数量总是全部项目
  const asked = new URLSearchParams({ ...(name && { name }), ...(closed && { closed }) }).toString();
  const matched = useGet<ListData>(asked ? `/api/programs?${asked}` : "/api/programs", { keep: true });
  const typing = useRef<ReturnType<typeof setTimeout>>(undefined);
  const search = (v: string) => { clearTimeout(typing.current); typing.current = setTimeout(() => setUrl({ name: v }), 250); };
  useEffect(() => () => clearTimeout(typing.current), []);

  const groups = useMemo(() => (matched?.groups ?? []).filter((g) => !at.region || g.region === at.region).map((g) => ({
    ...g,
    schools: g.schools.filter((s) => !at.school || s.school_name === at.school)
      .map((s) => ({ ...s, programs: s.programs.filter((p) => !at.college || college(p) === at.college) })).filter((s) => s.programs.length > 0),
  })).filter((g) => g.schools.length > 0), [matched, region, school, unit]);

  const resync = async () => {
    setRejected(null);
    const [ok, r] = await post<Rejected & { tasks?: string[] }>("/api/programs/resync");
    if (!ok) setRejected(r);
    else setTasks(r.tasks ?? []);
  };

  if (!data) return <PageLoading />;
  const count = data.groups.reduce((n, g) => n + g.schools.reduce((m, s) => m + s.programs.length, 0), 0);
  const schools = data.groups.flatMap((g) => g.schools);
  const size = (xs: School[]) => xs.reduce((n, x) => n + x.programs.length, 0);
  const row = (to: Partial<typeof at>, name: string, n: number) => {
    const next = { region: "", school: "", college: "", ...to };
    const on = at.region === next.region && at.school === next.school && at.college === next.college;
    return (
      <button type="button" key={Object.values(next).join("/")} aria-pressed={on} onClick={() => setUrl(next)}
        className={`nav-row${next.college ? " nav-sub2" : next.school ? " nav-sub" : ""}${on ? " nav-on" : ""}`}>
        <span>{name}</span><Typography.Text type="secondary">{n}</Typography.Text></button>);
  };
  return (
    <PageFrame title="项目知识库" subtitle={`${count} 个项目 · ${data.groups.length} 个国家或地区 · ${schools.length} 所学校 · 每月自动同步`}
      actions={<><Input.Search allowClear placeholder="搜索学校或项目" defaultValue={name} onChange={(e) => search(e.target.value)} style={{ width: 220 }} />
        <Select allowClear aria-label="批次" placeholder="全部批次" value={closed || undefined} onChange={(v) => setUrl({ closed: v ?? null })} style={{ width: 130 }}
          options={[{ value: "false", label: "还没截止" }, { value: "true", label: "已全部截止" }]} />
        <ActivityButton id={RESYNC} actions={data.actions} onClick={resync} /></>}>
      {(rejected || tasks.length > 0) && (
        <div data-testid="sync-progress" style={{ marginBottom: 16 }}>
          <RejectionNote r={rejected} />
          {tasks.map((t) => <TaskProgress key={t} id={t} />)}
          {tasks.length > 0 && <Alert type="info" showIcon message="同步在后台按学校、按项目分批执行，可能要几分钟；完成后本页自动更新。" />}
        </div>)}
      <div className="programs">
        <nav className="programs-nav" aria-label="按国家或地区、学校">
          <Card size="small" title="国家或地区">
            {row({}, "全部", count)}
            {data.groups.map((g) => [row({ region: g.region }, g.region, size(g.schools)), ...g.schools.flatMap((x) => {
              const to = { region: g.region, school: x.school_name };
              return [row(to, x.school_name, x.programs.length),  // 选中学校后展开它的学院
                ...(at.school === x.school_name ? byCollege(x.programs).map(([name, xs]) => row({ ...to, college: name }, name, xs.length)) : [])];
            })])}
          </Card>
        </nav>
        <div className="programs-list" data-testid="programs">
          {groups.length === 0 ? <Card><Empty description={count === 0 ? "还没有项目" : "没有匹配的项目"} /></Card> : (
            <Space direction="vertical" size="middle" style={{ width: "100%" }}>{groups.map((g) => (
              <Card key={g.region} title={`${g.region} · ${size(g.schools)} 个项目`}>
                {g.schools.map((x) => (
                  <div key={x.school_name} style={{ marginBottom: 16 }}>
                    <Typography.Text strong>{x.school_name}</Typography.Text>{" "}
                    <Typography.Text type="secondary">{x.programs.length} 个项目</Typography.Text>
                    <ProgramTable rows={x.programs} />
                  </div>
                ))}
              </Card>))}</Space>)}
        </div>
      </div>
    </PageFrame>
  );
}

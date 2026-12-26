// 对话中可以显示的业务组件：后端给组件的编号和当时的数据，这里对应到页面用的同一个组件，并给出看最新内容的页面。
import { ApplicationCard, type Application } from "./application";
import { FilteredPrograms } from "./filtered";
import { listPath, ProgramListCard } from "./programs";
import { RequirementCard } from "./requirement";
import type { ReactNode } from "react";

/** filters：能在对话中改的条件及其名称；edit：可以改条件的样子，改了就告诉页面。 */
type Shown = { view: (data: any) => ReactNode; path: (data: any) => string; filters?: Record<string, string>;
  edit?: (data: any, onChange: (values: Record<string, unknown>) => void) => ReactNode };
export const COMPONENTS: Record<string, Shown> = {
  application: { view: (d: Application) => <ApplicationCard data={d} />, path: (d: Application) => d.link },
  requirement: { view: (d) => <RequirementCard data={d} />, path: (d) => `/programs/${d.id}` },
  programs: { view: (d) => <ProgramListCard data={d} />, path: listPath,
    filters: { school: "学校", college: "学院", name: "名称", closed: "批次已截止" }, edit: (d, onChange) => <FilteredPrograms data={d} onChange={onChange} /> },
};

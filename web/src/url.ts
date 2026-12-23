// 网址参数：页面的筛选条件和选中项放在网址里，刷新、返回或打开链接后保持（前端架构第 5 节）。
import { useSearchParams } from "react-router-dom";

/** [现在的值, 修改]：修改只动给出的几项，空值从网址中去掉；不留历史记录。 */
export function useUrl(): [Record<string, string | undefined>, (patch: Record<string, string | null | undefined>) => void] {
  const [params, set] = useSearchParams();
  return [Object.fromEntries(params), (patch) => set((old) => {
    const next = new URLSearchParams(old);
    for (const [k, v] of Object.entries(patch)) if (v) next.set(k, v); else next.delete(k);
    return next;
  }, { replace: true })];
}
